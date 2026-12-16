"""Busca híbrida (vetorial + BM25 com Reciprocal Rank Fusion) contra a busca vetorial.

Indexa data/documents como em produção (MiniLM, chunks de 1000) e roda os casos com
as duas variantes no mesmo processo, mesmo índice e mesmo reranker, alternando qual
vai primeiro em cada caso. Regra de decisão (fase 2): a híbrida só vira padrão se
melhorar o recall@5 sem piorar a latência p95 da recuperação em mais de 20%.
Não chama a Groq.

    uv run --extra avaliacao python scripts/experimentos/busca_hibrida.py
"""

import argparse
import sys
from dataclasses import asdict

from maintenance.avaliacao import (
    DEFAULT_DATASET,
    carregar_casos,
    recuperar_caso,
    resumir_recuperacao,
)
from maintenance.experimentos import buscador, construir_indice, salvar_experimento
from maintenance.relatorio_avaliacao import _num, _pct, _tabela
from nexus_ai.config import get_min_relevance
from processing.retrieval import Retriever
from processing.store.reranker import Reranker

TOLERANCIA_P95 = 0.20


def decidir(vetorial: dict, hibrida: dict) -> dict:
    p95_v = vetorial["latencia_ms"]["total"]["p95"]
    p95_h = hibrida["latencia_ms"]["total"]["p95"]
    melhora_recall = hibrida["recall@5"] > vetorial["recall@5"]
    variacao = (p95_h - p95_v) / p95_v
    return {
        "melhora_recall@5": melhora_recall,
        "variacao_p95": round(variacao, 4),
        "dentro_da_tolerancia": variacao <= TOLERANCIA_P95,
        "vira_padrao": melhora_recall and variacao <= TOLERANCIA_P95,
    }


def markdown(resumos, decisao, mudancas, limiar) -> str:
    def linha(nome, r):
        lat = r["latencia_ms"]
        return [
            nome,
            _pct(r["recall@5"]),
            _pct(r["recall@20"]),
            _num(r["mrr"]),
            _num(r["ndcg@5"]),
            _num(lat["total"]["p50"], 0),
            _num(lat["total"]["p95"], 0),
            _num((lat.get("lexical") or {}).get("p95"), 1),
        ]

    veredito = "vira o padrão" if decisao["vira_padrao"] else "fica desligada (atrás da flag)"
    return "\n".join(
        [
            "# Busca híbrida: vetorial + BM25 com Reciprocal Rank Fusion",
            "",
            f"Mesmo índice, mesmo reranker, limiar {_num(limiar, 1)}. Latência = recuperação inteira "
            "por consulta (embedding, busca, BM25 + fusão e reranqueamento).",
            "",
            *_tabela(
                [
                    "Busca",
                    "recall@5",
                    "recall@20",
                    "MRR",
                    "nDCG@5",
                    "p50 (ms)",
                    "p95 (ms)",
                    "BM25 + RRF p95 (ms)",
                ],
                [linha("Vetorial", resumos["vetorial"]), linha("Híbrida", resumos["hibrida"])],
            ),
            "",
            f"**Decisão:** recall@5 {'melhorou' if decisao['melhora_recall@5'] else 'não melhorou'}; "
            f"p95 variou {_pct(decisao['variacao_p95'])} (tolerância {_pct(TOLERANCIA_P95)}). "
            f"A busca híbrida {veredito}.",
            "",
            "## Casos em que a fonte esperada entrou ou saiu do top 5",
            "",
            *(mudancas or ["Nenhum."]),
        ]
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dataset", default=str(DEFAULT_DATASET))
    args = parser.parse_args()

    casos = carregar_casos(args.dataset)
    limiar = get_min_relevance()
    reranker = Reranker()
    print("Indexando (MiniLM, chunks de 1000)...", flush=True)
    store, info = construir_indice("hibrida")
    variantes = {
        "vetorial": buscador(Retriever(vector_store=store, reranker=reranker), cache=False),
        "hibrida": buscador(
            Retriever(vector_store=store, reranker=reranker, busca_hibrida=True), cache=False
        ),
    }
    # Aquecimento: carrega os modelos e o BM25 antes de medir.
    for buscar in variantes.values():
        buscar("aquecimento do modelo")

    resultados = {nome: [] for nome in variantes}
    for n, caso in enumerate(casos):
        ordem = list(variantes) if n % 2 == 0 else list(reversed(variantes))
        for nome in ordem:
            resultados[nome].append(recuperar_caso(caso, variantes[nome], limiar))

    resumos = {nome: resumir_recuperacao(r) for nome, r in resultados.items()}
    decisao = decidir(resumos["vetorial"], resumos["hibrida"])
    mudancas = [
        f"- `{v.id}` {v.pergunta} — {'entrou' if h.acerto_5 else 'saiu'} com a híbrida"
        for v, h in zip(resultados["vetorial"], resultados["hibrida"], strict=True)
        if v.tem_fontes_esperadas and v.acerto_5 != h.acerto_5
    ]
    for nome, r in resumos.items():
        print(
            f"  {nome}: recall@5 {_pct(r['recall@5'])}  p95 {r['latencia_ms']['total']['p95']} ms"
        )
    print(f"  decisão: {decisao}")

    arquivos = salvar_experimento(
        "busca_hibrida",
        {
            "indice": info,
            "resumos": resumos,
            "decisao": decisao,
            "casos": {nome: [asdict(x) for x in r] for nome, r in resultados.items()},
        },
        markdown(resumos, decisao, mudancas, limiar),
        configuracao={
            "NEXUS_MIN_RELEVANCE": limiar,
            "NEXUS_RERANKER_MODEL": reranker.model_name,
            "NEXUS_EMBEDDING_MODEL": info["modelo_embedding"],
            "max_chars": 1000,
            "rrf_k": 60,
        },
        dataset=args.dataset,
        casos=len(casos),
    )
    for arquivo in arquivos:
        print(f"Gravado: {arquivo}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
