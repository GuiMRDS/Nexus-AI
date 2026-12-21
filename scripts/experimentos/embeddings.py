"""Compara modelos de embeddings multilíngues que rodam em CPU.

Para cada modelo, indexa data/documents (chunks de 1000 caracteres por padrão, como em produção)
e mede a busca vetorial sozinha (recall@5/recall@20 antes do reranker) e o pipeline
completo (recall@5, MRR e nDCG@5 depois do reranker), além do custo: tempo de
indexação, latência do embedding da consulta, dimensão e quantos trechos passam do
limite de tokens do modelo (e são truncados). A última linha consulta o índice do
primeiro modelo com vetores do segundo, para mostrar por que os dois precisam ser o mesmo.
Baixa os modelos do Hugging Face na primeira execução. Não chama a Groq.

    uv run --extra avaliacao python scripts/experimentos/embeddings.py
"""

import argparse
import sys

from maintenance.avaliacao import DEFAULT_DATASET, avaliar_recuperacao, carregar_casos
from maintenance.experimentos import buscador, construir_indice, salvar_experimento
from maintenance.relatorio_avaliacao import _num, _pct, _tabela
from nexus_ai.config import get_min_relevance
from processing.retrieval import Retriever
from processing.store.embeddings import EmbeddingService
from processing.store.reranker import Reranker
from processing.store.vector_store import VectorStore

MODELOS = [
    "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2",
    "intfloat/multilingual-e5-small",
    "BAAI/bge-m3",
]


def _truncados(store) -> tuple[int, int | None, float]:
    """Dimensão, limite de tokens e fração dos trechos indexados acima do limite."""
    servico = store.embedding_service
    modelo = servico._get_model()
    textos = store.collection.get(include=["documents"])["documents"]
    limite = getattr(modelo, "max_seq_length", None)
    tokenizer = modelo.tokenizer
    acima = (
        sum(len(tokenizer(f"{servico.prefixo_documento}{t}")["input_ids"]) > limite for t in textos)
        if limite
        else 0
    )
    dimensao = len(servico.encode_query("teste"))
    return dimensao, limite, acima / len(textos) if textos else 0.0


def _linha(nome, rec, info, dimensao, limite, truncados):
    r = rec["resumo"]
    lat = r["latencia_ms"].get("embedding") or {}
    return {
        "modelo": nome,
        "dimensao": dimensao,
        "max_tokens": limite,
        "trechos_truncados": None if truncados is None else round(truncados, 4),
        "segundos_indexacao": info["segundos_indexacao"] if info else None,
        "embedding_consulta_p50_ms": lat.get("p50"),
        "embedding_consulta_p95_ms": lat.get("p95"),
        "recall@5_vetorial": r["recall@5_vetorial"],
        "recall@20": r["recall@20"],
        "ndcg@5_vetorial": r["ndcg@5_vetorial"],
        "recall@5": r["recall@5"],
        "mrr": r["mrr"],
        "ndcg@5": r["ndcg@5"],
    }


def markdown(linhas, limiar, chunk) -> str:
    tabela = [
        [
            f"`{linha['modelo']}`",
            str(linha["dimensao"]),
            str(linha["max_tokens"]),
            _pct(linha["trechos_truncados"]),
            _num(linha["segundos_indexacao"], 1),
            _num(linha["embedding_consulta_p50_ms"], 0),
            _pct(linha["recall@5_vetorial"]),
            _pct(linha["recall@20"]),
            _num(linha["ndcg@5_vetorial"]),
            _pct(linha["recall@5"]),
            _num(linha["mrr"]),
            _num(linha["ndcg@5"]),
        ]
        for linha in linhas
    ]
    return "\n".join(
        [
            "# Comparação de modelos de embeddings",
            "",
            f'Chunks de {chunk} caracteres; o reranker é o mesmo em todas as linhas. "Vetorial" = só a busca '
            "por embeddings, antes do reranker; recall@20 = alguma fonte esperada entre os 20 candidatos "
            "que vão para o reranker. Truncados = trechos com mais tokens que o limite do modelo, cujo "
            f"final o modelo não lê. Limiar {_num(limiar, 1)}. Latência do embedding = p50 por consulta, em CPU.",
            "",
            *_tabela(
                [
                    "Modelo",
                    "Dim.",
                    "Máx. tokens",
                    "Truncados",
                    "Indexação (s)",
                    "Embedding (ms)",
                    "recall@5 vetorial",
                    "recall@20",
                    "nDCG@5 vetorial",
                    "recall@5",
                    "MRR",
                    "nDCG@5",
                ],
                tabela,
            ),
        ]
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--modelos", nargs="+", default=MODELOS)
    parser.add_argument("--chunk", type=int, default=1000, help="Tamanho máximo do chunk.")
    parser.add_argument("--dataset", default=str(DEFAULT_DATASET))
    args = parser.parse_args()

    casos = carregar_casos(args.dataset)
    limiar = get_min_relevance()
    reranker = Reranker()
    linhas, stores = [], []
    for modelo in args.modelos:
        print(f"{modelo}: indexando...", flush=True)
        store, info = construir_indice(
            f"emb_{modelo.replace('/', '_')}_{args.chunk}",
            modelo_embedding=modelo,
            max_chars=args.chunk,
            overlap_chars=args.chunk // 10,
        )
        stores.append(store)
        rec = avaliar_recuperacao(
            casos, buscador(Retriever(vector_store=store, reranker=reranker)), limiar
        )
        linhas.append(_linha(modelo, rec, info, *_truncados(store)))
        print(
            f"  recall@5 vetorial {_pct(linhas[-1]['recall@5_vetorial'])}  recall@5 {_pct(linhas[-1]['recall@5'])}"
        )

    if len(stores) >= 2:
        # Consulta com o 2º modelo num índice do 1º: mesma dimensão (384), nenhum erro.
        indice, consulta = stores[0], EmbeddingService(args.modelos[1])
        misturado = VectorStore(collection=indice.collection, embedding_service=consulta)
        nome = f"consulta {args.modelos[1]} × índice {args.modelos[0]}"
        print(f"{nome}...", flush=True)
        if len(consulta.encode_query("teste")) == len(
            indice.embedding_service.encode_query("teste")
        ):
            rec = avaliar_recuperacao(
                casos, buscador(Retriever(vector_store=misturado, reranker=reranker)), limiar
            )
            dimensao, limite, _ = _truncados(misturado)
            linhas.append(_linha(nome, rec, None, dimensao, limite, None))

    arquivos = salvar_experimento(
        "embeddings" if args.chunk == 1000 else f"embeddings_chunk{args.chunk}",
        {"linhas": linhas},
        markdown(linhas, limiar, args.chunk),
        configuracao={
            "NEXUS_MIN_RELEVANCE": limiar,
            "NEXUS_RERANKER_MODEL": reranker.model_name,
            "max_chars": args.chunk,
        },
        dataset=args.dataset,
        casos=len(casos),
        script="embeddings",
    )
    for arquivo in arquivos:
        print(f"Gravado: {arquivo}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
