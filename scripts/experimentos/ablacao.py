"""Ablação da recuperação: tamanho do chunk x top-k x com/sem reranker.

Constrói um índice por tamanho de chunk (500, 1000, 1500 caracteres, sobreposição de
10%) em data/experimentos/, mede recall@k e nDCG@k com o conjunto de avaliação e
estima os tokens de contexto que iriam ao LLM (tokenizer do gpt-oss, extra `avaliacao`).
Não chama a Groq.

    uv run --extra avaliacao python scripts/experimentos/ablacao.py
"""

import argparse
import sys

from maintenance.avaliacao import DEFAULT_DATASET, carregar_casos
from maintenance.experimentos import (
    ablacao,
    buscador,
    construir_indice,
    contador_de_tokens,
    salvar_experimento,
)
from maintenance.relatorio_avaliacao import _num, _pct, _tabela
from nexus_ai.config import get_groq_model, get_min_relevance, get_precos_usd_mtok
from processing.retrieval import Retriever
from processing.store.reranker import Reranker


def markdown(linhas, indices, metodo_tokens, preco, limiar) -> str:
    tabela = [
        [
            str(linha["chunk"]),
            str(linha["k"]),
            "sim" if linha["reranker"] else "não",
            _pct(linha["recall@k"]),
            _num(linha["ndcg@k"]),
            _pct(linha["recall@20"]),
            str(linha["chamam_llm"]),
            _num(linha["tokens_contexto"], 0),
            "—"
            if linha["custo_contexto_usd_1000"] is None
            else f"US$ {_num(linha['custo_contexto_usd_1000'], 4)}",
            _num(linha["latencia_total_p95_ms"], 0),
        ]
        for linha in linhas
    ]
    idx = [
        [
            str(i["max_chars"]),
            str(i["overlap_chars"]),
            str(i["trechos"]),
            _num(i["segundos_indexacao"], 1),
        ]
        for i in indices
    ]
    return "\n".join(
        [
            "# Ablação: tamanho do chunk, top-k e reranker",
            "",
            f"Limiar de relevância {_num(limiar, 1)}. Tokens de contexto: {metodo_tokens}, média por "
            "consulta (0 quando nada passa no limiar). Custo do contexto por 1.000 consultas = tokens × "
            f"preço de entrada (US$ {_num(preco, 2)}/milhão). Sem reranker não há limiar: os k primeiros "
            "da busca vetorial sempre vão ao LLM. Latência = p95 da recuperação por consulta.",
            "",
            *_tabela(
                [
                    "Chunk",
                    "k",
                    "Reranker",
                    "recall@k",
                    "nDCG@k",
                    "recall@20",
                    "Chamam o LLM",
                    "Tokens de contexto",
                    "Custo/1.000 consultas",
                    "p95 (ms)",
                ],
                tabela,
            ),
            "",
            "## Índices",
            "",
            *_tabela(["Chunk (caracteres)", "Sobreposição", "Trechos", "Indexação (s)"], idx),
        ]
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--chunks", nargs="+", type=int, default=[500, 1000, 1500])
    parser.add_argument("--ks", nargs="+", type=int, default=[3, 5, 8])
    parser.add_argument("--dataset", default=str(DEFAULT_DATASET))
    args = parser.parse_args()

    casos = carregar_casos(args.dataset)
    limiar = get_min_relevance()
    contar, metodo = contador_de_tokens()
    precos = get_precos_usd_mtok(get_groq_model())
    preco = precos[0] if precos else None
    reranker = Reranker()

    buscadores, indices = {}, []
    for chunk in args.chunks:
        print(f"Indexando com chunks de {chunk} caracteres...", flush=True)
        store, info = construir_indice(f"chunk_{chunk}", max_chars=chunk, overlap_chars=chunk // 10)
        indices.append(info)
        buscadores[chunk] = buscador(Retriever(vector_store=store, reranker=reranker))

    print("Medindo...", flush=True)
    linhas = ablacao(
        casos, buscadores, ks=args.ks, limiar=limiar, contar=contar, preco_entrada_usd_mtok=preco
    )
    for linha in linhas:
        print(
            f"  chunk {linha['chunk']:>4} k={linha['k']} rerank={'s' if linha['reranker'] else 'n'}"
            f"  recall@k {_pct(linha['recall@k'])}  tokens {linha['tokens_contexto']}"
        )

    arquivos = salvar_experimento(
        "ablacao",
        {
            "indices": indices,
            "tokenizer": metodo,
            "preco_entrada_usd_mtok": preco,
            "linhas": linhas,
        },
        markdown(linhas, indices, metodo, preco, limiar),
        configuracao={
            "NEXUS_MIN_RELEVANCE": limiar,
            "modelo_llm_precos": get_groq_model(),
            "NEXUS_RERANKER_MODEL": reranker.model_name,
            "NEXUS_EMBEDDING_MODEL": indices[0]["modelo_embedding"],
        },
        dataset=args.dataset,
        casos=len(casos),
    )
    for arquivo in arquivos:
        print(f"Gravado: {arquivo}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
