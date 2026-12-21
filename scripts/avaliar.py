"""Avalia o agente no conjunto de `data/avaliacao/perguntas.jsonl` e publica o relatório.

Modos:
- `--sem-llm`: só a recuperação (recall, MRR, nDCG, curva do limiar). Usa os
  modelos de embeddings e reranqueamento e o índice local; não chama a Groq.
- padrão: recuperação + geração com o agente completo. Requer GROQ_API_KEY.
- `--juiz`: soma a checagem de fidelidade com LLM-juiz (prompt versionado).

Saída em `docs/resultados/AAAA-MM-DD_<commit>[_recuperacao].{json,md}` e o PNG da
curva do limiar (com o extra `avaliacao`: `uv sync --extra avaliacao`).
Requer o índice vetorial já criado (`scripts/index_documents.py` ou `sync_documents.py`).
"""

import argparse
import json
import os
import sys
from collections import Counter
from pathlib import Path

from maintenance.avaliacao import (
    CATEGORIAS,
    DEFAULT_DATASET,
    avaliar_modelo,
    avaliar_recuperacao,
    buscar_no_indice,
    carregar_casos,
)
from maintenance.relatorio_avaliacao import (
    DEFAULT_SAIDA,
    commit_atual,
    hash_arquivo,
    metadados,
    salvar,
)
from nexus_ai.config import get_groq_model, get_min_relevance


def _pct(value):
    return "—" if value is None else f"{value:.1%}"


def _indice() -> dict:
    from agents.agent import get_retriever

    colecao = get_retriever().vector_store.collection
    metas = colecao.get(include=["metadatas"])["metadatas"]
    arquivos = Counter(str(m.get("source_file")) for m in metas)
    return {"trechos": len(metas), "arquivos": sorted(arquivos)}


def _casos_anteriores(caminho: str, modelo: str, dataset: str) -> dict:
    """Casos de um relatório anterior, se forem do mesmo modelo e do mesmo conjunto."""
    anterior = json.loads(Path(caminho).read_text(encoding="utf-8"))
    meta = anterior["metadados"]
    if meta["modelo"] != modelo or meta["dataset"]["sha256"] != hash_arquivo(dataset):
        raise SystemExit("--retomar exige o mesmo modelo e o mesmo conjunto de avaliação.")
    # Outro commit pode ter outro agente: misturar os casos invalidaria o relatório.
    if meta["commit"] != commit_atual():
        raise SystemExit(
            f"--retomar exige o mesmo commit (relatório: {meta['commit']}, atual: {commit_atual()})."
        )
    return {caso["id"]: caso for caso in anterior["geracao"]["casos"]}


def _configuracao(limiar: float) -> dict:
    from agents.agent import LIMITE_CANDIDATOS, LIMITE_TRECHOS, get_retriever
    from nexus_ai.config import (
        get_agente_ferramentas,
        get_agente_max_passos,
        get_agente_orcamento_tokens,
        get_agente_timeout_s,
        get_busca_hibrida,
        get_calculadora_cadeia,
    )

    retriever = get_retriever()
    agente = (
        {
            "NEXUS_AGENTE_MAX_PASSOS": get_agente_max_passos(),
            "NEXUS_AGENTE_TIMEOUT_S": get_agente_timeout_s(),
            "NEXUS_AGENTE_ORCAMENTO_TOKENS": get_agente_orcamento_tokens(),
        }
        if get_agente_ferramentas()
        else {}
    )
    return {
        "NEXUS_AGENTE_FERRAMENTAS": get_agente_ferramentas(),
        "NEXUS_BUSCA_HIBRIDA": get_busca_hibrida(),
        "NEXUS_CALCULADORA_CADEIA": get_calculadora_cadeia(),
        **agente,
        "NEXUS_MIN_RELEVANCE": limiar,
        "NEXUS_EMBEDDING_MODEL": retriever.vector_store.embedding_service.model_name,
        "NEXUS_RERANKER_MODEL": retriever.reranker.model_name,
        "NEXUS_VECTOR_COLLECTION": retriever.vector_store.collection_name,
        "trechos": LIMITE_TRECHOS,
        "candidatos": LIMITE_CANDIDATOS,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Avalia o agente e grava o relatório.")
    parser.add_argument("--sem-llm", action="store_true", help="Avalia só a recuperação.")
    parser.add_argument("--juiz", action="store_true", help="Checa a fidelidade com um LLM-juiz.")
    parser.add_argument("--modelo", default=None, help="Modelo da Groq (padrão: GROQ_MODEL).")
    parser.add_argument("--modelo-juiz", default=None, help="Modelo do juiz (padrão: --modelo).")
    parser.add_argument("--limiar", type=float, default=None, help="Substitui NEXUS_MIN_RELEVANCE.")
    parser.add_argument(
        "--limiar-escolhido",
        type=float,
        default=None,
        help="Marca um limiar candidato no gráfico da curva.",
    )
    parser.add_argument("--rotulo", default=None, help="Rótulo do relatório (ex.: v0.2).")
    parser.add_argument("--categorias", nargs="+", choices=CATEGORIAS, default=None)
    parser.add_argument(
        "--retomar",
        default=None,
        help="JSON de uma execução anterior: reaproveita os casos sem erro e roda só os demais.",
    )
    parser.add_argument("--dataset", default=str(DEFAULT_DATASET))
    parser.add_argument("--saida", default=str(DEFAULT_SAIDA))
    args = parser.parse_args()

    if args.limiar is not None:
        os.environ["NEXUS_MIN_RELEVANCE"] = str(args.limiar)
    limiar = get_min_relevance()
    casos = carregar_casos(args.dataset)
    if args.categorias:
        casos = [c for c in casos if c.categoria in args.categorias]

    print(f"Recuperação: {len(casos)} casos, limiar {limiar}...", flush=True)
    recuperacao = avaliar_recuperacao(casos, buscar_no_indice, limiar)
    r = recuperacao["resumo"]
    print(
        f"  recall@5 {_pct(r['recall@5'])}  recall@20 {_pct(r['recall@20'])}"
        f"  MRR {r['mrr']}  nDCG@5 {r['ndcg@5']}"
    )

    modelo = None
    geracao = None
    retomado_de = None
    juiz_info = None
    if not args.sem_llm:
        modelo = args.modelo or get_groq_model()
        juiz = None
        if args.juiz:
            from maintenance.juiz import criar_juiz, versao_prompt

            modelo_juiz = args.modelo_juiz or modelo
            juiz = criar_juiz(modelo_juiz)
            juiz_info = {"modelo": modelo_juiz, **versao_prompt()}
        anteriores = None
        if args.retomar:
            anteriores = _casos_anteriores(args.retomar, modelo, args.dataset)
            retomado_de = Path(args.retomar).name
        print(f"Geração com {modelo}...", flush=True)
        geracao = avaliar_modelo(modelo, casos, juiz=juiz, anteriores=anteriores)
        g = geracao["resumo"]
        print(
            f"  cobertura {_pct(g['cobertura'])}  conteúdo {_pct(g['conteudo'])}"
            f"  falsos positivos {g['falsos_positivos']}  erros {g['erros']}"
            f"  reaproveitados {geracao['reaproveitados']}"
        )

    relatorio = {
        "metadados": metadados(
            modo="recuperacao" if args.sem_llm else "completo",
            modelo=modelo,
            configuracao=_configuracao(limiar),
            dataset=args.dataset,
            casos=len(casos),
            indice=_indice(),
            juiz=juiz_info,
            rotulo=args.rotulo,
        )
        | {"retomado_de": retomado_de},
        "recuperacao": recuperacao,
        "geracao": geracao,
    }
    for arquivo in salvar(relatorio, args.saida, limiar_escolhido=args.limiar_escolhido):
        print(f"Gravado: {arquivo}")
    if geracao and geracao["resumo"]["erros"]:
        print(f"Atenção: {geracao['resumo']['erros']} casos com erro; use --retomar <json>.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
