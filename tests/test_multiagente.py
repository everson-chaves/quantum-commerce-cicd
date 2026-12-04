"""Testes offline da mecânica do sistema (rodar: python -m pytest -q).

Usam a central de documentos real e um cliente de modelo simulado
(tests/fake_llm.py) — só para verificar roteamento, ferramentas, RAG,
validações, trace, memória e HITL, sem chamar a API.
"""

import json

import pytest

from qc import config
from qc.kb import KnowledgeBase, read_tickets_csv, structural_sections, vigente_em
from qc.llm import LLM
from qc.pipeline import QuantumCommerce
from qc.store import Store
from tests.fake_llm import FakeClient

KB = KnowledgeBase()
TICKETS = {t["id_reclamacao"]: t for t in read_tickets_csv(config.TICKETS_CSV)}
T_ENTREGA = next(t for t in TICKETS.values() if t["classe"] == "entrega")


def system(fake, store=None):
    return QuantumCommerce(llm=LLM(client=fake, model="fake"), kb=KB,
                           store=store or Store(":memory:"), persist_trace=False)


def run(fake, ticket=T_ENTREGA, **kw):
    events = []
    res = system(fake, kw.pop("store", None)).handle(ticket["texto_reclamacao"], dados=ticket,
                                                     listener=events.append, **kw)
    return res, events


# -- RAG --------------------------------------------------------------------
def test_vigencia_pela_data_do_chamado():
    antes = KB.search("teto de reembolso do plano padrão", ref_date="2026-03-10", k=10)
    depois = KB.search("teto de reembolso do plano padrão", ref_date="2026-09-04", k=10)
    docs_antes = {t["doc_id"] for t in antes["trechos"]}
    docs_depois = {t["doc_id"] for t in depois["trechos"]}
    assert "pol-dev-03" not in docs_antes          # v3 só vigora a partir de 2026-07-01
    assert "rev-dev-v2" not in docs_depois         # v2 revogada em 2026-06-30
    assert "pol-dev-03" in docs_depois


def test_documentos_de_vendedor_nunca_sao_recuperados():
    r = KB.search("guia do vendedor trocas repasse comissão penalidades", ref_date="2026-09-04", k=20)
    assert r["trechos"] and all(t["publico"] != "vendedor" for t in r["trechos"])


def test_busca_devolve_texto_integral_e_metadados():
    r = KB.search("produto falsificado réplica autenticidade", ref_date="2026-09-04")
    assert r["status"] == "ok"
    for t in r["trechos"]:
        assert len(t["texto"]) > 80 and t["titulo"] and "vigencia" in t


def test_cabecalho_sem_conteudo_nao_vira_trecho():
    body = "O prazo de decisão é de 10 dias úteis contados da resposta do vendedor."
    secs = structural_sections(f"## 5. Análise e Decisão\n\n### 5.1 Prazo\n{body}\n")
    assert secs == [("5. Análise e Decisão > 5.1 Prazo", body)]
    assert min(len(c.texto) for c in KB.chunks) > 30


def test_vigencia_regra_do_notebook():
    assert vigente_em("", "2026-01-01")
    assert vigente_em("2026-07-01/", "2026-07-01")
    assert not vigente_em("2026-01-01/2026-06-30", "2026-07-01")


def test_perguntas_de_referencia_nao_entram_na_base():
    assert all("perguntas" not in c.doc_id for c in KB.chunks)
    assert {c.doc_id for c in KB.chunks} <= set(KB.manifest)


# -- Fluxo ------------------------------------------------------------------
@pytest.mark.parametrize("area", list(config.AREAS))
def test_cada_area_executa_function_calling_e_rag(area):
    fake = FakeClient(area=area)
    res, events = run(fake)
    assert res["area"] == area and res["status"] == "resolvido"
    routing = [e for e in events if e["kind"] == "routing"]
    assert routing and routing[0]["funcao"] == f"encaminhar_{area}"
    assert any(e["kind"] == "rag_search" and e["agent"] == f"especialista_{area}" for e in events)
    assert res["fontes"]
    spec = [c for c in fake.calls if str(c["messages"][0]["content"]).startswith("Você é o especialista")]
    assert spec[0]["tool_choice"]["function"]["name"] == "buscar_politicas"
    orch = [c for c in fake.calls if str(c["messages"][0]["content"]).startswith("Você é o orquestrador")]
    assert orch[0]["tool_choice"] == "required"


def test_busca_usa_data_de_abertura_e_cadastro_chega_ao_especialista():
    fake = FakeClient(area="entrega")
    res, events = run(fake)
    search = next(e for e in events if e["kind"] == "rag_search")
    assert search["filtros"]["vigente_em"] == T_ENTREGA["data_abertura"]
    assert res["data_referencia"] == T_ENTREGA["data_abertura"]
    assert fake.last_cadastro["tipo_vendedor"] == T_ENTREGA["tipo_vendedor"]
    assert "texto_reclamacao" not in fake.last_cadastro and "tags_sistema" not in fake.last_cadastro


def test_triagem_geral_como_caminho_explicito():
    outros = next(t for t in TICKETS.values() if t["classe"] == "outros")
    res, events = run(FakeClient(area="triagem_geral"), ticket=outros)
    assert res["area"] == "triagem_geral"
    assert any(e["kind"] == "class_adaptation" for e in events)


def test_citacao_inexistente_vira_revisao_humana_e_fica_registrada():
    res, events = run(FakeClient(area="entrega", cite="fake"))
    assert res["status"] == "revisao_humana"
    adj = [e for e in events if e["kind"] == "validation_adjustment"]
    assert adj and "XXX-C9" in json.dumps(adj, ensure_ascii=False)
    assert res["revisao_humana"]["version"] == 1


def test_esclarecimento_quando_ambiguo():
    dd = next(t for t in TICKETS.values() if t["classe"] == "divergente_defeito")
    res, _ = run(FakeClient(area="defeito", confidence=0.4, clarify=True), ticket=dd)
    assert res["status"] == "aguardando_cliente" and res["area"] is None and res["dados_faltantes"]


def test_rota_diferente_da_classe_fica_no_trace():
    _, events = run(FakeClient(area="entrega", route="defeito"))
    tipos = {e["tipo"] for e in events if e["kind"] == "divergence"}
    assert "rota_diferente_da_classe_do_classificador" in tipos


def test_reencaminhamento_quando_fora_do_escopo():
    res, _ = run(FakeClient(area="entrega", out_of_scope_once=True))
    assert [r["area"] for r in res["rotas"]] == ["entrega", "defeito"] and res["area"] == "defeito"


def test_memoria_por_chamado_correcao_de_dados_e_sem_vazamento():
    store = Store(":memory:")
    s = system(FakeClient(area="entrega"), store=store)
    a = s.handle("Meu pedido atrasou", dados={"tipo_cliente": "padrao", "data_abertura": "2026-08-10"})
    b = s.handle("Outro cliente, outro caso", dados={"tipo_cliente": "premium"})
    events = []
    s.handle("Corrigindo: sou premium", ticket_id=a["ticket_id"], dados={"tipo_cliente": "premium"},
             listener=events.append)
    fix = next(e for e in events if e["kind"] == "dados_corrigidos")
    assert fix["correcoes"]["tipo_cliente"] == {"antes": "padrao", "depois": "premium"}
    ta, tb = store.get_ticket(a["ticket_id"]), store.get_ticket(b["ticket_id"])
    assert len([m for m in ta["mensagens"] if m["role"] == "cliente"]) == 2
    assert "atrasou" not in json.dumps(tb, ensure_ascii=False)


def test_hitl_versao_obsoleta_e_recibo_unico():
    store = Store(":memory:")
    res, _ = run(FakeClient(area="entrega", cite="none"), store=store)
    pid = res["revisao_humana"]["proposal_id"]
    assert store.decide(pid, 1, "editar", "ana", new_message="Nova versão")["versao"] == 2
    assert store.decide(pid, 1, "aprovar", "ana")["erro"] == "versao_obsoleta"
    first = store.decide(pid, 2, "aprovar", "ana")
    again = store.decide(pid, 2, "aprovar", "ana")
    assert first["recibo"] and again["erro"] == "ja_decidida" and again["recibo"] == first["recibo"]


def test_erro_de_modelo_nao_e_silenciado():
    class Boom(FakeClient):
        def create(self, **kw):
            raise RuntimeError("429 rate limit")
    res = system(Boom()).handle("qualquer coisa")
    assert res["status"] == "erro_tecnico" and "429" in res["erro"]
