"""Ajuste fino do reranker com as perguntas sintéticas (fase 2, item 4).

1. Indexa data/documents com o chunking escolhido (padrão: 500, o candidato da ablação).
2. Monta os pares: positivo = trecho que contém a resposta curta; até 4 negativos difíceis
   entre os 10 primeiros do pipeline atual; divisão 70/15/15 por trecho.
3. Treina o cross-encoder (BCE, até 2 épocas) e guarda o melhor checkpoint pela validação
   em data/modelos/ (fora do git).
4. Compara original e ajustado no teste sintético (trechos nunca vistos) e no conjunto
   oficial de avaliação, com o limiar recalibrado para manter o recall do gate.
Não chama a Groq.

    uv run --extra avaliacao python scripts/experimentos/reranker_ajuste.py
"""

import argparse
import json
import sys
import time
from dataclasses import asdict

from maintenance.avaliacao import (
    DEFAULT_DATASET,
    carregar_casos,
    recuperar_caso,
    resumir_recuperacao,
)
from maintenance.experimentos import (
    buscador,
    construir_indice,
    recalibrar_limiar,
    salvar_experimento,
)
from maintenance.relatorio_avaliacao import _num, _pct, _tabela
from maintenance.treino_reranker import (
    PASTA,
    PerguntaSintetica,
    id_trecho,
    ler_jsonl,
    montar_pares,
    mrr_pares,
    treinar,
)
from nexus_ai.config import get_min_relevance
from processing.retrieval import Retriever
from processing.store.reranker import DEFAULT_MODEL_NAME, Reranker

DESTINO = PASTA.parents[1] / "data" / "modelos" / "reranker-nexus"


def _trechos(store) -> list[dict]:
    dados = store.collection.get(include=["documents", "metadatas"])
    return [
        {
            "id": id_trecho(meta),
            "arquivo": meta.get("source_file"),
            "secao": meta.get("section_title") or None,
            "texto": texto,
        }
        for texto, meta in zip(dados["documents"], dados["metadatas"], strict=True)
    ]


def _avaliar_oficial(casos, store, cross_encoder, limiar):
    buscar = buscador(Retriever(store, Reranker(model=cross_encoder)))
    resultados = [recuperar_caso(c, buscar, limiar) for c in casos]
    return buscar, resultados


def _gate(resultados, limiar):
    devem = [r for r in resultados if r.deve_responder and r.score_decisao is not None]
    nao = [r for r in resultados if not r.deve_responder and r.score_decisao is not None]
    passam = sum(r.score_decisao >= limiar for r in devem)
    falsos = sum(r.score_decisao >= limiar for r in nao)
    return {
        "limiar": round(limiar, 4),
        "recall": passam / len(devem) if devem else None,
        "precisao": passam / (passam + falsos) if passam + falsos else None,
        "falsos_positivos": falsos,
    }


def markdown(info) -> str:
    def linha(nome, r):
        g, s = r["gate"], r["resumo"]
        return [
            nome,
            _pct(s["recall@5"]),
            _num(s["mrr"]),
            _num(s["ndcg@5"]),
            _num(g["limiar"], 2),
            _pct(g["recall"]),
            _pct(g["precisao"]),
            str(g["falsos_positivos"]),
            _num(s["latencia_ms"]["total"]["p95"], 0),
        ]

    d, h = info["divisao"], info["historico"]
    veredito = "segue para a avaliação com a Groq" if info["candidato"] else "é rejeitado"
    return "\n".join(
        [
            "# Reranker ajustado com perguntas sintéticas",
            "",
            f"Base `{info['modelo_base']}`; índice MiniLM com chunks de {info['chunk']} "
            f"caracteres ({info['trechos']} trechos). Treino em CPU: "
            f"{info['segundos_treino']:.0f} s.",
            "",
            "## Dados",
            "",
            f"{info['perguntas']} perguntas sintéticas (geradas por `{info['gerador']}`, sem ver a "
            f"avaliação); {d['sem_positivo']} sem trecho com a resposta e {d['sem_negativos']} sem "
            "negativos ficaram de fora. A divisão é por trecho positivo, estratificada por arquivo: "
            "todas as perguntas de um trecho caem no mesmo lado.",
            "",
            *_tabela(
                ["Lado", "Pares", "Trechos"],
                [
                    [lado, str(d[f"pares_{lado}"]), str(d[f"trechos_{lado}"])]
                    for lado in ("treino", "validacao", "teste")
                ],
            ),
            "",
            "## Treino",
            "",
            *_tabela(
                ["Época", "Perda", "MRR validação", "Escolhida"],
                [
                    [
                        str(e["epoca"]),
                        _num(e["perda"], 4) if e["perda"] is not None else "— (original)",
                        _num(e["mrr_validacao"]),
                        "sim" if e["escolhida"] else "",
                    ]
                    for e in h
                ],
            ),
            "",
            "## Teste sintético (trechos que o modelo nunca viu)",
            "",
            f"MRR do positivo entre ele e os seus negativos difíceis: original "
            f"{_num(info['teste_sintetico']['original'])}, ajustado "
            f"{_num(info['teste_sintetico']['ajustado'])}.",
            "",
            "## Conjunto oficial (99 casos)",
            "",
            "O limiar do ajustado é recalibrado nos próprios casos oficiais: o maior com a melhor "
            "precisão entre os que mantêm o recall do gate do original. Isso usa o conjunto de "
            "avaliação para escolher um parâmetro; o ADR registra esse limite.",
            "",
            *_tabela(
                [
                    "Reranker",
                    "recall@5",
                    "MRR",
                    "nDCG@5",
                    "Limiar",
                    "Recall do gate",
                    "Precisão do gate",
                    "Falsos positivos",
                    "p95 (ms)",
                ],
                [
                    linha("Original", info["oficial"]["original"]),
                    linha("Ajustado", info["oficial"]["ajustado"]),
                ],
            ),
            "",
            f"**Regra (recuperação):** recall@5 ≥ o original, MRR ou nDCG@5 maior, p95 até +20% e "
            f"teste sintético sem piora. Resultado: {info['decisao']}. O ajustado {veredito}.",
            "",
        ]
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--chunk", type=int, default=500)
    parser.add_argument("--epocas", type=int, default=2)
    parser.add_argument("--semente", type=int, default=42)
    args = parser.parse_args()

    from sentence_transformers import CrossEncoder

    casos = carregar_casos(DEFAULT_DATASET)
    limiar = get_min_relevance()
    store, indice = construir_indice(
        f"reranker_{args.chunk}", max_chars=args.chunk, overlap_chars=args.chunk // 10
    )
    trechos = _trechos(store)
    original = CrossEncoder(DEFAULT_MODEL_NAME)
    buscar_original = buscador(Retriever(store, Reranker(model=original)))

    def candidatos_de(pergunta: str) -> list[dict]:
        candidatos, _ = buscar_original(pergunta)
        return [{"id": id_trecho(c["metadata"]), **c} for c in candidatos]

    perguntas = [PerguntaSintetica(**p) for p in ler_jsonl(PASTA / "perguntas_sinteticas.jsonl")]
    pares, divisao = montar_pares(perguntas, trechos, candidatos_de, semente=args.semente)
    # Sem metadados nem textos repetidos: os pares guardam só o necessário para auditar.
    (PASTA / f"pares_chunk{args.chunk}.jsonl").write_text(
        "".join(
            json.dumps(
                {
                    "id": p.id,
                    "split": p.split,
                    "pergunta": p.pergunta,
                    "positivo": p.positivo["id"],
                    "negativos": [n["id"] for n in p.negativos],
                },
                ensure_ascii=False,
            )
            + "\n"
            for p in pares
        ),
        encoding="utf-8",
    )
    lado = {s: [p for p in pares if p.split == s] for s in ("treino", "validacao", "teste")}
    print(json.dumps(divisao, ensure_ascii=False), flush=True)

    inicio = time.perf_counter()
    historico = treinar(
        DEFAULT_MODEL_NAME,
        lado["treino"],
        lado["validacao"],
        DESTINO,
        epocas=args.epocas,
        semente=args.semente,
    )
    segundos = time.perf_counter() - inicio
    print(json.dumps(historico), flush=True)
    ajustado = CrossEncoder(str(DESTINO))

    def pontuar(modelo):
        return lambda entradas: [
            float(s) for s in modelo.predict(entradas, show_progress_bar=False)
        ]

    teste = {
        "original": mrr_pares(pontuar(original), lado["teste"]),
        "ajustado": mrr_pares(pontuar(ajustado), lado["teste"]),
    }

    oficial = {}
    res_original = [recuperar_caso(c, buscar_original, limiar) for c in casos]
    gate_original = _gate(res_original, limiar)
    oficial["original"] = {"resumo": resumir_recuperacao(res_original), "gate": gate_original}

    _, res_ajustado = _avaliar_oficial(casos, store, ajustado, limiar)
    ponto = recalibrar_limiar(res_ajustado, gate_original["recall"])
    novo_limiar = ponto["limiar"] if ponto else limiar
    _, res_ajustado = _avaliar_oficial(casos, store, ajustado, novo_limiar)
    oficial["ajustado"] = {
        "resumo": resumir_recuperacao(res_ajustado),
        "gate": _gate(res_ajustado, novo_limiar),
    }

    o, a = oficial["original"]["resumo"], oficial["ajustado"]["resumo"]
    variacao_p95 = (a["latencia_ms"]["total"]["p95"] - o["latencia_ms"]["total"]["p95"]) / o[
        "latencia_ms"
    ]["total"]["p95"]
    criterios = {
        "recall@5": a["recall@5"] >= o["recall@5"],
        "mrr_ou_ndcg": a["mrr"] > o["mrr"] or a["ndcg@5"] > o["ndcg@5"],
        "p95": variacao_p95 <= 0.20,
        "teste_sintetico": teste["ajustado"] >= teste["original"],
        "falsos_positivos": oficial["ajustado"]["gate"]["falsos_positivos"]
        <= gate_original["falsos_positivos"],
    }
    candidato = all(criterios.values())
    info = {
        "modelo_base": DEFAULT_MODEL_NAME,
        "gerador": json.loads((PASTA / "metadados_geracao.json").read_text(encoding="utf-8"))[
            "modelo"
        ],
        "chunk": args.chunk,
        "trechos": indice["trechos"],
        "perguntas": len(perguntas),
        "divisao": divisao,
        "historico": historico,
        "segundos_treino": round(segundos, 1),
        "teste_sintetico": teste,
        "oficial": oficial,
        "variacao_p95": round(variacao_p95, 4),
        "criterios": criterios,
        "decisao": ", ".join(f"{k} {'ok' if v else 'falhou'}" for k, v in criterios.items()),
        "candidato": candidato,
    }
    arquivos = salvar_experimento(
        f"reranker_ajuste_chunk{args.chunk}",
        {
            **info,
            "casos": {
                "original": [asdict(r) for r in res_original],
                "ajustado": [asdict(r) for r in res_ajustado],
            },
        },
        markdown(info),
        configuracao={
            "NEXUS_MIN_RELEVANCE": limiar,
            "limiar_ajustado": novo_limiar,
            "max_chars": args.chunk,
            "epocas": args.epocas,
            "taxa": 2e-5,
            "lote": 16,
            "semente": args.semente,
            "indice": indice,
        },
        dataset=str(DEFAULT_DATASET),
        casos=len(casos),
        script="reranker_ajuste",
    )
    for arquivo in arquivos:
        print(f"Gravado: {arquivo}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
