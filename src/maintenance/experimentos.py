"""Experimentos de recuperação da fase 2 (docs/ml.md).

Cada experimento constrói índices próprios em `data/experimentos/` (fora do Git e
do índice de produção), mede a recuperação com o conjunto de avaliação e grava
JSON e Markdown em `docs/resultados/experimentos/`. Os scripts ficam em
`scripts/experimentos/`; aqui ficam as partes testáveis.
"""

from __future__ import annotations

import json
import shutil
import time
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

from maintenance.avaliacao import (
    Buscador,
    Caso,
    ResultadoRecuperacao,
    recuperar_caso,
    resumir_recuperacao,
)
from maintenance.relatorio_avaliacao import PROJECT_ROOT, metadados

PASTA_INDICES = PROJECT_ROOT / "data" / "experimentos"
SAIDA = PROJECT_ROOT / "docs" / "resultados" / "experimentos"
DOCUMENTOS = PROJECT_ROOT / "data" / "documents"
CANDIDATOS = 20

ContadorTokens = Callable[[str], int]


# ------------------------------------------------------------------ infraestrutura


def construir_indice(
    nome: str,
    *,
    modelo_embedding: str | None = None,
    max_chars: int = 1000,
    overlap_chars: int = 100,
    documentos: Path = DOCUMENTOS,
):
    """Indexa `documentos` (respeitando o `.nexusignore`) numa coleção nova."""
    from processing.store.embeddings import EmbeddingService
    from processing.store.indexing import arquivos_indexaveis, category_from_path, index_document
    from processing.store.vector_store import VectorStore

    destino = PASTA_INDICES / nome
    shutil.rmtree(destino, ignore_errors=True)
    store = VectorStore(
        persist_directory=destino,
        collection_name="experimento",
        embedding_service=EmbeddingService(modelo_embedding),
    )
    inicio = time.perf_counter()
    trechos = 0
    for path in arquivos_indexaveis(documentos):
        trechos += index_document(
            path,
            vector_store=store,
            category=category_from_path(path, documentos),
            enable_ocr=False,
            max_chars=max_chars,
            overlap_chars=overlap_chars,
        )
    info = {
        "modelo_embedding": store.embedding_service.model_name,
        "max_chars": max_chars,
        "overlap_chars": overlap_chars,
        "trechos": trechos,
        "segundos_indexacao": round(time.perf_counter() - inicio, 1),
    }
    return store, info


def buscador(retriever, *, cache: bool = True) -> Buscador:
    """Buscador sobre um `Retriever`, com os 20 candidatos já reranqueados.

    Cada candidato leva também `texto` e `metadata`, para medir o contexto que
    iria ao LLM. Com `cache`, a mesma consulta não é recalculada (as variações
    de top-k e de reranker reaproveitam a mesma busca e os mesmos tempos).
    """
    from agents.agent import resumo_trecho

    memoria: dict[str, tuple[list[dict[str, Any]], dict[str, float]]] = {}

    def buscar(consulta: str) -> tuple[list[dict[str, Any]], dict[str, float]]:
        if cache and consulta in memoria:
            return memoria[consulta]
        rec = retriever.retrieve_detalhado(consulta, limit=CANDIDATOS, candidate_limit=CANDIDATOS)
        resultado = (
            [{**resumo_trecho(p), "texto": p.text, "metadata": p.metadata} for p in rec.candidatos],
            dict(rec.tempos_ms),
        )
        if cache:
            memoria[consulta] = resultado
        return resultado

    return buscar


def contador_de_tokens() -> tuple[ContadorTokens, str]:
    """Tokenizer do gpt-oss (o200k_harmony, via tiktoken do extra `avaliacao`).

    Sem o tiktoken, cai numa estimativa de 4 caracteres por token, registrada no relatório.
    """
    try:
        import tiktoken

        codificador = tiktoken.get_encoding("o200k_harmony")
    except Exception:
        return (lambda texto: round(len(texto) / 4)), "estimativa (4 caracteres por token)"
    return (lambda texto: len(codificador.encode(texto))), "tiktoken o200k_harmony"


def contexto(candidatos: list[dict[str, Any]]) -> str:
    """O mesmo bloco `[Documento N]` que o agente envia ao LLM."""
    from processing.retrieval import RetrievedPassage, montar_contexto_vetorial

    return montar_contexto_vetorial(
        [
            RetrievedPassage(text=c["texto"], metadata=c["metadata"], vector_distance=None)
            for c in candidatos
        ]
    )


def selecionar(
    candidatos: list[dict[str, Any]], k: int, *, reranker: bool, limiar: float
) -> list[dict[str, Any]]:
    """Trechos que iriam ao LLM.

    Com reranker: os k primeiros que passam no limiar (o comportamento do agente).
    Sem reranker: os k primeiros da busca vetorial, todos, porque o limiar é um
    score do reranker e não existe sem ele.
    """
    if reranker:
        return [c for c in candidatos[:k] if c.get("score") is not None and c["score"] >= limiar]
    return sorted(candidatos, key=lambda c: c.get("posicao_vetorial") or 0)[:k]


def _media(valores: Iterable[float]) -> float | None:
    lista = list(valores)
    return round(sum(lista) / len(lista), 1) if lista else None


# ------------------------------------------------------------------------ ablação


def ablacao(
    casos: list[Caso],
    buscadores: dict[int, Buscador],
    *,
    ks: Iterable[int] = (3, 5, 8),
    limiar: float,
    contar: ContadorTokens,
    preco_entrada_usd_mtok: float | None,
) -> list[dict[str, Any]]:
    """Uma linha por (tamanho de chunk, top-k, com/sem reranker).

    `buscadores` mapeia o tamanho do chunk para o buscador do índice correspondente.
    """
    linhas = []
    for chunk, buscar in buscadores.items():
        for k in ks:
            resultados = [recuperar_caso(caso, buscar, limiar, limite=k) for caso in casos]
            resumo = resumir_recuperacao(resultados)
            for reranker in (True, False):
                tokens = []
                for r in resultados:
                    if r.erro is not None:
                        continue
                    selecionados = selecionar(
                        buscar(r.consulta)[0], k, reranker=reranker, limiar=limiar
                    )
                    tokens.append(contar(contexto(selecionados)) if selecionados else 0)
                tokens_medio = _media(tokens)
                lat = resumo["latencia_ms"]
                linhas.append(
                    {
                        "chunk": chunk,
                        "k": k,
                        "reranker": reranker,
                        "recall@k": resumo["recall@5" if reranker else "recall@5_vetorial"],
                        "ndcg@k": resumo["ndcg@5" if reranker else "ndcg@5_vetorial"],
                        "recall@20": resumo["recall@20"],
                        "tokens_contexto": tokens_medio,
                        "custo_contexto_usd_1000": (
                            round(tokens_medio * preco_entrada_usd_mtok / 1000, 4)
                            if tokens_medio is not None and preco_entrada_usd_mtok is not None
                            else None
                        ),
                        "chamam_llm": (
                            sum(r.passou_limiar for r in resultados)
                            if reranker
                            else sum(r.erro is None for r in resultados)
                        ),
                        "latencia_rerank_p95_ms": (
                            (lat.get("rerank") or {}).get("p95") if reranker else 0.0
                        ),
                        "latencia_total_p95_ms": (
                            (lat.get("total") or {}).get("p95")
                            if reranker
                            else _p95_sem_rerank(resultados)
                        ),
                    }
                )
    return linhas


def _p95_sem_rerank(resultados: list[ResultadoRecuperacao]) -> float | None:
    from maintenance.avaliacao import _percentil

    return _percentil(
        [
            sum(v for e, v in r.tempos_ms.items() if e != "rerank")
            for r in resultados
            if r.tempos_ms
        ],
        0.95,
    )


# ------------------------------------------------------------------- relatórios


def salvar_experimento(
    nome: str,
    dados: dict[str, Any],
    markdown: str,
    *,
    configuracao: dict[str, Any],
    dataset: str | Path,
    casos: int,
    pasta: Path = SAIDA,
    commit: str | None = None,
    script: str | None = None,
) -> list[Path]:
    meta = metadados(
        modo=f"experimento:{nome}",
        modelo=None,
        configuracao=configuracao,
        dataset=dataset,
        casos=casos,
        commit=commit,
    )
    pasta.mkdir(parents=True, exist_ok=True)
    base = pasta / f"{nome}_{meta['data']}_{meta['commit']}"
    json_path = base.with_suffix(".json")
    json_path.write_text(
        json.dumps({"metadados": meta, **dados}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    cabecalho = (
        f"Gerado por `scripts/experimentos/{script or nome}.py` em {meta['gerado_em']}, commit "
        f"`{meta['commit']}`, conjunto `{meta['dataset']['arquivo']}` ({casos} casos, sha256 "
        f"`{meta['dataset']['sha256']}`). Dados completos no JSON de mesmo nome.\n\n"
    )
    md_path = base.with_suffix(".md")
    titulo, _, corpo = markdown.partition("\n")
    md_path.write_text(f"{titulo}\n\n{cabecalho}{corpo.lstrip()}\n", encoding="utf-8")
    return [json_path, md_path]


def recalibrar_limiar(
    resultados: list[ResultadoRecuperacao], recall_minimo: float
) -> dict[str, Any] | None:
    """Limiar com a maior precisão entre os que mantêm o recall do gate >= `recall_minimo`.

    Os candidatos são os próprios scores observados (o recall só muda neles). Usado
    quando o reranker muda e a escala dos logits deixa de ser a mesma (docs/adr/0004).
    """
    from maintenance.avaliacao import curva_limiar

    scores = sorted({r.score_decisao for r in resultados if r.score_decisao is not None})
    validos = [
        p
        for p in curva_limiar(resultados, scores)
        if p["recall"] is not None and p["recall"] >= recall_minimo and p["precisao"] is not None
    ]
    if not validos:
        return None
    return max(validos, key=lambda p: (p["precisao"], p["recall"], p["limiar"]))
