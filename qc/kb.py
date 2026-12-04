"""Base de conhecimento (RAG) — central de documentos da Quantum Commerce.

Reaproveita a configuração vencedora do grupo na disciplina de Knowledge
Management and Prompt Engineering (Configuração 3 do notebook), com uma
correção da causa de erro que o grupo investigou lá:

1. Fonte: data/central-documentos/ (44 documentos .md + manifest.json com
   título, público, estrutura e vigência de cada documento).
2. Filtro de VIGÊNCIA na data do chamado (data_abertura): a política aplicada
   é a que estava vigente quando o chamado foi aberto (inclui versões hoje
   revogadas, se eram as vigentes naquela data).
3. Filtro de PÚBLICO: documentos destinados ao vendedor não respondem chamados
   de cliente.
4. Chunking ESTRUTURAL por cabeçalho markdown (## / ###), com o título do
   documento e o caminho de seções prefixados ao texto indexado. Correção:
   cabeçalhos sem conteúdo próprio (ex.: "## 5. Análise e Decisão" seguido
   direto de "### 5.1") são unidos à seção seguinte — eram os fragmentos de
   60–85 caracteres que tomavam o lugar do trecho certo no top-k (q17, q54).
5. Busca TF-IDF (palavras 1–2 e n-gramas de caracteres) — opcionalmente
   híbrida com embeddings (RAG_MODE=hibrido).

A busca devolve SEMPRE o texto integral do trecho, com documento, seção,
público, vigência e score. O conjunto de perguntas de referência (com
resposta anotada) NUNCA é carregado aqui: ele só é usado no script de
avaliação da recuperação.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import numpy as np
from scipy.sparse import hstack
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from . import config

HEADER_RE = re.compile(r"^(#{2,4})\s+(.*)$")
MIN_SECTION_CHARS = 60


@dataclass
class Chunk:
    chunk_id: str
    doc_id: str
    titulo: str
    secao: str
    texto: str
    publico: str
    estrutura: str
    vigencia: str


# ---------------------------------------------------------------------------
# Vigência
# ---------------------------------------------------------------------------

def parse_vigencia(value: str) -> tuple[date | None, date | None] | None:
    if not value:
        return None
    start, _, end = value.partition("/")
    return (date.fromisoformat(start) if start else None,
            date.fromisoformat(end) if end else None)


def vigente_em(value: str, ref: str | date) -> bool:
    """Documento sem vigência definida conta como sempre vigente (mesma regra
    do notebook do grupo). Fim de vigência é inclusivo."""
    period = parse_vigencia(value)
    if period is None:
        return True
    start, end = period
    d = date.fromisoformat(ref) if isinstance(ref, str) else ref
    if start and d < start:
        return False
    if end and d > end:
        return False
    return True


# ---------------------------------------------------------------------------
# Chunking estrutural
# ---------------------------------------------------------------------------

def structural_sections(text: str) -> list[tuple[str, str]]:
    """Divide o markdown em (caminho_de_secao, corpo). Cabeçalhos sem corpo
    são acumulados no caminho da próxima seção em vez de virar chunk."""
    sections: list[tuple[str, str]] = []
    path: dict[int, str] = {}
    pending_body: list[str] = []
    current_path = ""

    def flush():
        body = "\n".join(pending_body).strip()
        if body and not re.fullmatch(r"[-*_\s]+", body):
            sections.append((current_path, body))

    for line in text.splitlines():
        match = HEADER_RE.match(line)
        if match:
            flush()
            pending_body = []
            level = len(match.group(1))
            path = {k: v for k, v in path.items() if k < level}
            path[level] = match.group(2).strip()
            current_path = " > ".join(path[k] for k in sorted(path))
        elif line.startswith("# "):
            continue  # título do documento já vem do manifesto
        else:
            pending_body.append(line)
    flush()
    # Corpos muito curtos (ex.: "Publicado em 2026-04-05.") são unidos à seção
    # seguinte do mesmo documento, em vez de virarem trechos isolados.
    merged: list[tuple[str, str]] = []
    carry = ""
    for section, body in sections:
        body = re.sub(r"\n[-*_]{3,}\s*$", "", body).strip()
        if carry:
            body = f"{carry}\n\n{body}"
            carry = ""
        if len(body) < MIN_SECTION_CHARS:
            carry = body
            continue
        merged.append((section, body))
    if carry:
        if merged:
            merged[-1] = (merged[-1][0], f"{merged[-1][1]}\n\n{carry}")
        else:
            merged.append(("", carry))
    return merged


def split_long(body: str, size: int) -> list[str]:
    if len(body) <= size:
        return [body]
    parts, buf = [], ""
    for para in re.split(r"\n\s*\n", body):
        para = para.strip()
        if not para or re.fullmatch(r"[-*_\s]+", para):
            continue
        if buf and len(buf) + len(para) + 2 > size:
            parts.append(buf)
            buf = para
        else:
            buf = f"{buf}\n\n{para}".strip()
    if buf:
        parts.append(buf)
    return parts


# ---------------------------------------------------------------------------
# Base
# ---------------------------------------------------------------------------

class KnowledgeBase:
    def __init__(self, docs_dir: Path | None = None, embedder=None) -> None:
        self.docs_dir = Path(docs_dir or config.DOCS_DIR)
        manifest_path = self.docs_dir / "manifest.json"
        if not manifest_path.exists():
            raise FileNotFoundError(f"manifest.json não encontrado em {self.docs_dir}")
        self.manifest: dict = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.chunks: list[Chunk] = []
        missing = []
        for doc_id, meta in self.manifest.items():
            path = self.docs_dir / f"{doc_id}.md"
            if not path.exists():
                missing.append(doc_id)
                continue
            text = path.read_text(encoding="utf-8")
            n = 0
            for section, body in structural_sections(text):
                for piece in split_long(body, config.MAX_CHUNK_CHARS):
                    n += 1
                    self.chunks.append(Chunk(
                        chunk_id=f"{doc_id}#{n}", doc_id=doc_id, titulo=meta.get("titulo", doc_id),
                        secao=section, texto=piece, publico=meta.get("publico", ""),
                        estrutura=meta.get("estrutura", ""), vigencia=meta.get("vigencia", "")))
        self.missing_docs = missing
        if not self.chunks:
            raise ValueError("Nenhum trecho foi gerado a partir da central de documentos.")
        corpus = [f"{c.titulo}. {c.secao}. {c.texto}" for c in self.chunks]
        self.word_vec = TfidfVectorizer(strip_accents="unicode", lowercase=True,
                                        ngram_range=(1, 2), sublinear_tf=True)
        self.char_vec = TfidfVectorizer(strip_accents="unicode", lowercase=True,
                                        analyzer="char_wb", ngram_range=(3, 5), sublinear_tf=True)
        self.matrix = hstack([self.word_vec.fit_transform(corpus),
                              self.char_vec.fit_transform(corpus) * config.CHAR_WEIGHT]).tocsr()
        self.embedder = embedder
        self.emb_matrix = (np.array(embedder(corpus))
                           if config.RAG_MODE == "hibrido" and embedder else None)

    # -- elegibilidade -------------------------------------------------------
    def eligible(self, chunk: Chunk, ref_date: str) -> bool:
        return chunk.publico not in config.EXCLUDED_AUDIENCES and vigente_em(chunk.vigencia, ref_date)

    # -- busca ---------------------------------------------------------------
    def search(self, query: str, ref_date: str, k: int | None = None) -> dict:
        k = k or config.TOP_K
        base = {"consulta": query, "data_referencia": ref_date,
                "filtros": {"vigente_em": ref_date,
                            "publicos_excluidos": sorted(config.EXCLUDED_AUDIENCES)}}
        if not query or not query.strip():
            return {**base, "status": "consulta_invalida", "trechos": []}
        q = hstack([self.word_vec.transform([query]),
                    self.char_vec.transform([query]) * config.CHAR_WEIGHT])
        scores = cosine_similarity(q, self.matrix).ravel()
        if self.emb_matrix is not None:
            dense = cosine_similarity(np.array(self.embedder([query])), self.emb_matrix).ravel()
            scores = 0.5 * scores + 0.5 * dense
        hits = []
        for i in np.argsort(-scores):
            score = float(scores[i])
            if score < config.MIN_SCORE:
                break
            chunk = self.chunks[i]
            if self.eligible(chunk, ref_date):
                hits.append(self._hit(score, chunk))
                if len(hits) >= k:
                    break
        return {**base, "status": "ok" if hits else "sem_resultado", "trechos": hits}

    @staticmethod
    def _hit(score: float, c: Chunk) -> dict:
        return {"chunk_id": c.chunk_id, "doc_id": c.doc_id, "titulo": c.titulo, "secao": c.secao,
                "publico": c.publico, "vigencia": c.vigencia or "sem vigência definida",
                "score": round(score, 4), "texto": c.texto}

    def summary(self) -> dict:
        by_audience: dict[str, int] = {}
        for meta in self.manifest.values():
            by_audience[meta.get("publico", "?")] = by_audience.get(meta.get("publico", "?"), 0) + 1
        sizes = [len(c.texto) for c in self.chunks]
        return {"fonte": str(self.docs_dir.name), "documentos": len(self.manifest),
                "documentos_por_publico": by_audience, "trechos": len(self.chunks),
                "tamanho_medio_trecho": int(sum(sizes) / len(sizes)),
                "menor_trecho": min(sizes), "publicos_excluidos": sorted(config.EXCLUDED_AUDIENCES),
                "documentos_ausentes": self.missing_docs, "rag_mode": config.RAG_MODE,
                "top_k": config.TOP_K}


def read_tickets_csv(path: Path) -> list[dict]:
    """Lê o CSV de chamados (separador ';', UTF-8), como no dataset da disciplina."""
    import csv
    raw = Path(path).read_bytes().decode("utf-8-sig")
    delimiter = ";" if raw.splitlines()[0].count(";") >= raw.splitlines()[0].count(",") else ","
    return list(csv.DictReader(raw.splitlines(), delimiter=delimiter))
