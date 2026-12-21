"""Gera as perguntas sintéticas de treino do reranker (fase 2, item 4).

Um LLM de outra família que o do agente (padrão `qwen/qwen3.8-27b`, cota própria na
Groq) lê cada seção dos documentos indexáveis e escreve perguntas com a resposta curta
copiada do texto. O gerador nunca vê data/avaliacao/perguntas.jsonl; no fim, perguntas
com cosseno >= 0,85 (MiniLM) contra o conjunto de avaliação são descartadas.

A geração bruta vai sendo gravada em data/treino_reranker/geracao_bruta.jsonl: rodar de
novo pula as seções já geradas (útil ao bater no limite da Groq). Requer GROQ_API_KEY.

    uv run --extra avaliacao python scripts/experimentos/reranker_gerar_perguntas.py
"""

import argparse
import json
import sys
import time
from datetime import datetime

from maintenance.avaliacao import DEFAULT_DATASET, carregar_casos
from maintenance.relatorio_avaliacao import commit_atual
from maintenance.treino_reranker import (
    PASTA,
    PerguntaGerada,
    PerguntasGeradas,
    filtrar,
    gravar_jsonl,
    ler_jsonl,
    montar_prompt,
    secoes,
    versao_prompt,
)
from nexus_ai.config import get_groq_api_key

DOCUMENTOS = PASTA.parents[1] / "data" / "documents"
BRUTA = PASTA / "geracao_bruta.jsonl"


def _quantidade(texto: str) -> int:
    """Seções curtas (uma pergunta do FAQ) rendem menos perguntas boas."""
    return 5 if len(texto) >= 400 else 3


def _similaridade(a: list[str], b: list[str]) -> list[list[float]]:
    from processing.store.embeddings import EmbeddingService

    servico = EmbeddingService()
    va, vb = servico.encode_documents(a), servico.encode_documents(b)
    # Vetores normalizados: o produto escalar é o cosseno.
    return [[sum(x * y for x, y in zip(u, v, strict=True)) for v in vb] for u in va]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--modelo", default="qwen/qwen3.8-27b")
    parser.add_argument("--pausa", type=float, default=8.0, help="Segundos entre chamadas.")
    args = parser.parse_args()

    from langchain_groq import ChatGroq

    llm = ChatGroq(
        model=args.modelo,
        api_key=get_groq_api_key(),
        temperature=0.7,
        reasoning_format="hidden",
        max_retries=0,
    )
    gerador = llm.with_structured_output(PerguntasGeradas)

    todas = secoes(DOCUMENTOS)
    feitas = {item["secao_id"]: item for item in ler_jsonl(BRUTA)}
    pendentes = [s for s in todas if s.id not in feitas]
    print(f"{len(todas)} seções, {len(pendentes)} pendentes, modelo {args.modelo}", flush=True)

    for n, secao in enumerate(pendentes, start=1):
        try:
            gerada = gerador.invoke(montar_prompt(secao, _quantidade(secao.texto)))
        except Exception as exc:
            if "429" in str(exc) or "RateLimit" in type(exc).__name__:
                print(f"Limite da Groq atingido; rode de novo para continuar. ({exc})")
                break
            print(f"  erro em {secao.arquivo} / {secao.secao}: {exc}")
            continue
        feitas[secao.id] = {
            "secao_id": secao.id,
            "arquivo": secao.arquivo,
            "secao": secao.secao,
            "perguntas": [p.model_dump() for p in gerada.perguntas],
        }
        gravar_jsonl(BRUTA, [feitas[s.id] for s in todas if s.id in feitas])
        print(
            f"  {n}/{len(pendentes)} {secao.arquivo} / {secao.secao}: "
            f"{len(gerada.perguntas)} perguntas",
            flush=True,
        )
        time.sleep(args.pausa)

    if len(feitas) < len(todas):
        print(f"Faltam {len(todas) - len(feitas)} seções.")
        return 1

    por_id = {s.id: s for s in todas}
    brutas = [
        (por_id[item["secao_id"]], PerguntaGerada(**p))
        for item in (feitas[s.id] for s in todas)
        for p in item["perguntas"]
    ]
    avaliacao = [c.pergunta for c in carregar_casos(DEFAULT_DATASET)]
    aceitas, contagem = filtrar(brutas, avaliacao, _similaridade)
    gravar_jsonl(PASTA / "perguntas_sinteticas.jsonl", aceitas)
    metadados = {
        "gerado_em": datetime.now().astimezone().isoformat(timespec="seconds"),
        "commit": commit_atual(),
        "modelo": args.modelo,
        "temperatura": 0.7,
        "prompt": versao_prompt(),
        "secoes": len(todas),
        "contagem": contagem,
    }
    (PASTA / "metadados_geracao.json").write_text(
        json.dumps(metadados, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(
        json.dumps(
            {k: v for k, v in contagem.items() if k != "exemplos_vazamento"}, ensure_ascii=False
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
