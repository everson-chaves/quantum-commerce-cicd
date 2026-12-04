"""Configuração central do Quantum Commerce.

Tudo o que muda o comportamento do sistema fica aqui e pode ser sobrescrito
por variáveis de ambiente (arquivo .env). Nenhuma chave de API é gravada em
código, trace ou banco.
"""

from __future__ import annotations

import os
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
RUNTIME_DIR = ROOT / "runtime"
TRACE_DIR = RUNTIME_DIR / "traces"
DB_PATH = RUNTIME_DIR / "chamados.sqlite3"


def _load_env() -> None:
    try:
        from dotenv import load_dotenv
    except ImportError:  # python-dotenv é opcional
        return
    load_dotenv(ROOT / ".env", override=False)


_load_env()


def _env(name: str, default: str) -> str:
    value = os.getenv(name, "").strip()
    return value or default


# Modelo -------------------------------------------------------------------
MODEL = _env("OPENAI_MODEL", "gpt-4.1-mini")
EMBEDDING_MODEL = _env("OPENAI_EMBEDDING_MODEL", "text-embedding-3-small")
MODEL_TIMEOUT_S = float(_env("MODEL_TIMEOUT_S", "60"))

# Base de conhecimento ------------------------------------------------------
# Central de documentos da disciplina de Knowledge Management (44 .md + manifest).
DOCS_DIR = Path(_env("DOCS_DIR", str(DATA_DIR / "central-documentos")))
# Chamados (CSV da entrega de Knowledge Management): fonte dos chamados reais.
TICKETS_CSV = Path(_env("TICKETS_CSV", str(DATA_DIR / "chamados-200.csv")))
MAX_CHUNK_CHARS = int(_env("MAX_CHUNK_CHARS", "1200"))
TOP_K = int(_env("TOP_K", "5"))
MIN_SCORE = float(_env("MIN_SCORE", "0.02"))
CHAR_WEIGHT = float(_env("CHAR_WEIGHT", "0.5"))
# Documentos para vendedor não respondem chamados de cliente (Config. 2 do grupo).
EXCLUDED_AUDIENCES = frozenset({"vendedor"})
# "tfidf" (sem custo, padrão) ou "hibrido" (TF-IDF + embeddings da OpenAI).
RAG_MODE = _env("RAG_MODE", "tfidf")

# Agentes -------------------------------------------------------------------
# Abaixo deste valor a classificação é tratada como incerta e o orquestrador
# recebe essa informação explicitamente (pode pedir esclarecimento).
CONFIDENCE_THRESHOLD = float(_env("CONFIDENCE_THRESHOLD", "0.6"))
MAX_SPECIALIST_STEPS = int(_env("MAX_SPECIALIST_STEPS", "4"))
MAX_SEARCHES_PER_AGENT = int(_env("MAX_SEARCHES_PER_AGENT", "2"))
MAX_TICKET_CHARS = int(_env("MAX_TICKET_CHARS", "4000"))

# Data de referência quando o chamado não traz data_abertura (padrão: hoje).
DEFAULT_REF_DATE = _env("DEFAULT_REF_DATE", date.today().isoformat())

# Áreas de negócio (rotas válidas) -------------------------------------------
AREAS = (
    "artigo_proibido",
    "devolucao_ressarcimento",
    "divergente",
    "defeito",
    "entrega",
)

# Triagem geral: caminho de exceção, explícito, para o que não cabe nas 5 áreas.
FALLBACK_AREA = "triagem_geral"

# Classes produzidas pelo classificador do dataset (coluna `classe`).
SOURCE_CLASSES = ("entrega", "divergente_defeito", "fraude_vendedor", "falsificado",
                  "artigo_proibido", "devolucao_ressarcimento", "outros")

AREA_LABELS = {
    "triagem_geral": "Triagem geral",
    "artigo_proibido": "Artigos proibidos",
    "devolucao_ressarcimento": "Devolução e ressarcimento",
    "divergente": "Produto divergente",
    "defeito": "Produto com defeito",
    "entrega": "Entrega",
}

# Status possíveis de um chamado (o mesmo vocabulário em todo o fluxo).
STATUSES = (
    "resolvido",            # solução final entregue ao cliente
    "aguardando_cliente",   # falta dado/evidência que muda a decisão
    "impossivel",           # política impede continuar; a razão é explicada
    "revisao_humana",       # caso precisa de decisão de pessoa (fila HITL)
)

STATUS_LABELS = {
    "resolvido": "Resolvido",
    "aguardando_cliente": "Aguardando informações do cliente",
    "impossivel": "Não é possível seguir",
    "revisao_humana": "Em análise por um atendente",
    "encerrado_humano": "Encerrado por atendente",
    "erro_tecnico": "Falha técnica temporária",
}


def api_key_configured() -> bool:
    return bool(os.getenv("OPENAI_API_KEY", "").strip())
