"""Camada de recuperação (RAG): busca semântica, filtragem, reranqueamento e contexto."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

from processing.lexical import BM25, rrf
from processing.store.reranker import Reranker
from processing.store.vector_store import VectorSearchResult, VectorStore

# Seções de Markdown/DOCX já são identificadas pelo título; por isso não entram aqui.
LOCATION_LABELS = {
    "page": "página",
    "slide": "slide",
    "sheet": "planilha",
    "rows": "linhas",
}


@dataclass(slots=True)
class RetrievedPassage:
    """Trecho recuperado, com as pontuações de cada etapa da recuperação."""

    text: str
    metadata: dict[str, Any]
    vector_distance: float | None
    rerank_score: float | None = None
    # Posição (1 = primeiro) na primeira etapa, antes do reranqueamento: a busca
    # vetorial ou, com a busca híbrida, a fusão RRF da vetorial com o BM25.
    vector_rank: int | None = None

    @property
    def source(self) -> str:
        return str(
            self.metadata.get("source_file") or self.metadata.get("source_path") or "desconhecido"
        )

    @property
    def section(self) -> str:
        return str(self.metadata.get("section_title") or "Geral")

    @property
    def category(self) -> str:
        return str(self.metadata.get("category") or "geral")

    @property
    def location(self) -> str | None:
        """Localização legível dentro do arquivo (página, slide, linhas...)."""
        value = self.metadata.get("location")
        if value in (None, ""):
            return None
        label = LOCATION_LABELS.get(str(self.metadata.get("location_type")))
        return f"{label} {value}" if label else None

    @property
    def updated_at(self) -> str | None:
        """Data (AAAA-MM-DD) da última modificação do arquivo, quando disponível."""
        value = self.metadata.get("file_modified_at")
        return str(value)[:10] if value else None


class Retriever:
    """Recupera e reordena os trechos mais relevantes para uma pergunta.

    1. A pergunta é transformada em embedding pelo mesmo modelo usado na
       indexação (feito dentro do `VectorStore`/`EmbeddingService`).
    2. O banco vetorial devolve os `candidate_limit` trechos mais próximos
       semanticamente, já aplicando o filtro de metadados recebido em `where`.
    3. Os candidatos passam por um cross-encoder (`Reranker`), que avalia a
       pergunta completa junto de cada trecho e produz uma pontuação de
       relevância mais precisa que a distância vetorial isolada.
    4. Os `limit` trechos mais bem pontuados são devolvidos, já prontos para
       virar o contexto do prompt enviado ao LLM.

    Com `busca_hibrida`, o passo 2 também roda o BM25 sobre os trechos da coleção
    e funde os dois rankings com o Reciprocal Rank Fusion; os `candidate_limit`
    primeiros da fusão seguem para o reranker (o custo do reranqueamento não muda).
    """

    def __init__(
        self,
        vector_store: VectorStore | None = None,
        reranker: Reranker | None = None,
        busca_hibrida: bool = False,
    ) -> None:
        self.vector_store = vector_store or VectorStore()
        self.reranker = reranker or Reranker()
        self.busca_hibrida = busca_hibrida
        # (ids e filtro usados, BM25, documentos, metadados); refeito quando a coleção muda.
        self._lexical: tuple[Any, BM25, list[str], list[dict[str, Any]]] | None = None

    def _indice_lexical(
        self, where: dict[str, Any] | None
    ) -> tuple[list[str], BM25, list[str], list[dict[str, Any]]]:
        """BM25 sobre os trechos da coleção, refeito só quando os IDs mudam.

        Os IDs são o hash do conteúdo, então qualquer reindexação muda a chave.
        """
        colecao = self.vector_store.collection
        ids = list(colecao.get(where=where, include=[])["ids"])
        chave = (tuple(ids), repr(sorted(where.items())) if where else None)
        if self._lexical is None or self._lexical[0] != chave:
            dados = colecao.get(ids=ids, include=["documents", "metadatas"]) if ids else {}
            ordem = {item_id: n for n, item_id in enumerate(dados.get("ids") or [])}
            documentos = [dados["documents"][ordem[i]] for i in ids] if ids else []
            metadados = [dados["metadatas"][ordem[i]] or {} for i in ids] if ids else []
            self._lexical = (chave, BM25(documentos), documentos, metadados)
        _, bm25, documentos, metadados = self._lexical
        return ids, bm25, documentos, metadados

    def _fundir_com_lexical(
        self,
        query: str,
        candidates: list[VectorSearchResult],
        candidate_limit: int,
        where: dict[str, Any] | None,
    ) -> list[VectorSearchResult]:
        ids, bm25, documentos, metadados = self._indice_lexical(where)
        lexicos = bm25.ranking(query, candidate_limit)
        por_id = {candidate.id: candidate for candidate in candidates}
        for indice in lexicos:
            por_id.setdefault(
                ids[indice],
                VectorSearchResult(
                    id=ids[indice], text=documentos[indice], metadata=metadados[indice]
                ),
            )
        fusao = rrf([[c.id for c in candidates], [ids[i] for i in lexicos]])
        return [por_id[item_id] for item_id, _ in fusao[:candidate_limit]]

    def retrieve(
        self,
        query: str,
        *,
        limit: int = 5,
        candidate_limit: int = 20,
        where: dict[str, Any] | None = None,
    ) -> list[RetrievedPassage]:
        """Busca semântica com filtragem por metadados e reranqueamento."""
        return self.retrieve_detalhado(
            query, limit=limit, candidate_limit=candidate_limit, where=where
        ).passages

    def retrieve_detalhado(
        self,
        query: str,
        *,
        limit: int = 5,
        candidate_limit: int = 20,
        where: dict[str, Any] | None = None,
    ) -> Recuperacao:
        """Como `retrieve`, mas devolve também todos os candidatos e o tempo de cada etapa.

        Usado pelo agente para registrar a telemetria e pela avaliação para medir
        a recuperação antes e depois do reranqueamento.
        """
        if candidate_limit < limit:
            raise ValueError("'candidate_limit' deve ser maior ou igual a 'limit'.")

        tempos: dict[str, float] = {}
        inicio = time.perf_counter()
        query_vector = self.vector_store.embedding_service.encode_query(query)
        tempos["embedding"] = _ms_desde(inicio)

        inicio = time.perf_counter()
        candidates = self.vector_store.search_by_vector(
            query_vector,
            limit=candidate_limit,
            where=where,
        )
        tempos["busca"] = _ms_desde(inicio)
        if self.busca_hibrida:
            inicio = time.perf_counter()
            candidates = self._fundir_com_lexical(query, candidates, candidate_limit, where)
            tempos["lexical"] = _ms_desde(inicio)
        if not candidates:
            tempos["rerank"] = 0.0
            return Recuperacao(consulta=query, candidatos=[], limit=limit, tempos_ms=tempos)

        inicio = time.perf_counter()
        scores = self.reranker.score(
            query,
            [candidate.text for candidate in candidates],
        )
        tempos["rerank"] = _ms_desde(inicio)

        passages = [
            RetrievedPassage(
                text=candidate.text,
                metadata=candidate.metadata,
                vector_distance=candidate.distance,
                rerank_score=score,
                vector_rank=position,
            )
            for position, (candidate, score) in enumerate(
                zip(candidates, scores, strict=True), start=1
            )
        ]

        passages.sort(key=lambda passage: passage.rerank_score, reverse=True)
        return Recuperacao(consulta=query, candidatos=passages, limit=limit, tempos_ms=tempos)


def _ms_desde(inicio: float) -> float:
    return round((time.perf_counter() - inicio) * 1000, 2)


@dataclass(slots=True)
class Recuperacao:
    """Resultado completo de uma recuperação.

    `candidatos` traz todos os trechos devolvidos pela busca vetorial, já
    ordenados pelo reranker (cada um guarda a posição vetorial original em
    `vector_rank`). `passages` são os `limit` primeiros.
    """

    consulta: str
    candidatos: list[RetrievedPassage]
    limit: int
    tempos_ms: dict[str, float] = field(default_factory=dict)

    @property
    def passages(self) -> list[RetrievedPassage]:
        return self.candidatos[: self.limit]


def montar_contexto_vetorial(passages: list[RetrievedPassage], inicio: int = 1) -> str:
    """Monta o bloco de contexto com as fontes, para o prompt enviado ao LLM.

    `inicio` é o número do primeiro trecho: o agente com ferramentas continua a
    numeração [Documento N] a cada busca nova.
    """
    if not passages:
        return "Nenhum trecho relevante foi encontrado na documentação indexada."

    blocks = []
    for index, passage in enumerate(passages, start=inicio):
        header = f"[Documento {index}]\nArquivo: {passage.source}\nSeção: {passage.section}"
        if passage.location:
            header += f"\nLocalização: {passage.location}"
        header += f"\nÁrea: {passage.category}"
        if passage.updated_at:
            header += f"\nAtualizado em: {passage.updated_at}"
        blocks.append(f"{header}\nConteúdo:\n{passage.text}")

    return "\n\n---\n\n".join(blocks)
