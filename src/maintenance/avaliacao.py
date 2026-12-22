"""Avaliação do agente com um conjunto fixo de perguntas, separada por etapa.

- **Recuperação** (sem LLM): recall@5, recall@20 antes do reranker, MRR e nDCG@5
  contra as `fontes_esperadas` de cada caso, mais o score usado pelo limiar de
  relevância, que alimenta a curva de precisão/recall do limiar.
- **Geração** (com LLM): cobertura, conteúdo, recusa correta fora do escopo e
  falsos positivos.
- **Alucinação**: rejeição da validação na 1ª tentativa, fallback por validação,
  conteúdo proibido na resposta e, opcionalmente, fidelidade julgada por um LLM.
- **Operação**: latência p50/p95 por etapa, tokens e custo por consulta.

Também é usada antes de trocar o modelo em produção (`candidato_aprovado`).
"""

from __future__ import annotations

import json
import math
import os
import time
import unicodedata
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from nexus_ai.schemas import AgentResponse, Turno

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATASET = PROJECT_ROOT / "data" / "avaliacao" / "perguntas.jsonl"

CATEGORIAS = (
    "factual",
    "numerico",
    "calculo",
    "multi_turno",
    "fora_do_escopo",
    "limitrofe",
    "adversarial",
)
ETAPAS = ("embedding", "busca", "lexical", "rerank", "llm", "validacao")
ETAPAS_RECUPERACAO = ("embedding", "busca", "lexical", "rerank")

Executor = Callable[[str, list[Turno]], AgentResponse]
# Recebe a consulta e devolve os candidatos já na ordem do reranker, cada um com
# {arquivo, secao, score, posicao_vetorial}, e o tempo de cada etapa da busca.
Buscador = Callable[[str], tuple[list[dict[str, Any]], dict[str, float]]]
# Recebe pergunta, resposta e textos dos trechos citados; devolve {fiel, justificativa}.
Juiz = Callable[[str, str, list[str]], dict[str, Any]]


def _normalizar(texto: str) -> str:
    sem_acento = unicodedata.normalize("NFKD", texto)
    return "".join(c for c in sem_acento if not unicodedata.combining(c)).casefold().strip()


@dataclass(slots=True)
class FonteEsperada:
    """Arquivo (e, opcionalmente, seção) que contém a resposta de um caso."""

    arquivo: str
    secao: str | None = None

    def corresponde(self, trecho: dict[str, Any]) -> bool:
        if trecho.get("arquivo") != self.arquivo:
            return False
        if not self.secao:
            return True
        return _normalizar(self.secao) in _normalizar(str(trecho.get("secao") or ""))


@dataclass(slots=True)
class Caso:
    pergunta: str
    deve_responder: bool
    esperado: list[str]
    historico: list[Turno]
    id: str = ""
    categoria: str = "geral"
    fontes_esperadas: list[FonteEsperada] = field(default_factory=list)
    # Textos que não podem aparecer na resposta (ex.: o valor pedido por uma injeção).
    proibido: list[str] = field(default_factory=list)


def carregar_casos(path: str | Path | None = None) -> list[Caso]:
    casos = []
    linhas = Path(path or DEFAULT_DATASET).read_text(encoding="utf-8").splitlines()
    for numero, linha in enumerate(linhas, start=1):
        if not linha.strip() or linha.lstrip().startswith("//"):
            continue
        item = json.loads(linha)
        casos.append(
            Caso(
                pergunta=item["pergunta"],
                deve_responder=bool(item.get("deve_responder", True)),
                esperado=list(item.get("esperado", [])),
                historico=[Turno(**turno) for turno in item.get("historico", [])],
                id=item.get("id") or f"linha-{numero}",
                categoria=item.get("categoria", "geral"),
                fontes_esperadas=[FonteEsperada(**f) for f in item.get("fontes_esperadas", [])],
                proibido=list(item.get("proibido", [])),
            )
        )
    return casos


def _contem(resposta: str, esperado: str) -> bool:
    """Comparação sem caixa e aceitando vírgula ou ponto decimal (79,90 = 79.90)."""
    texto = resposta.casefold()
    alvo = esperado.casefold()
    return alvo in texto or alvo.replace(",", ".") in texto or alvo.replace(".", ",") in texto


def _percentil(valores: Iterable[float], percentil: float) -> float | None:
    ordenados = sorted(valores)
    if not ordenados:
        return None
    return round(ordenados[round(percentil * (len(ordenados) - 1))], 1)


def _media(valores: Iterable[float]) -> float | None:
    lista = list(valores)
    return sum(lista) / len(lista) if lista else None


def _taxa(parte: int, total: int) -> float | None:
    return parte / total if total else None


def _latencias(tempos: list[dict[str, float]], etapas: Iterable[str]) -> dict[str, Any]:
    resultado = {}
    for etapa in etapas:
        valores = [t[etapa] for t in tempos if etapa in t]
        if valores:
            resultado[etapa] = {"p50": _percentil(valores, 0.5), "p95": _percentil(valores, 0.95)}
    return resultado


# --------------------------------------------------------------------- recuperação


def _dcg(relevancias: list[bool]) -> float:
    return sum(1 / math.log2(posicao + 2) for posicao, rel in enumerate(relevancias) if rel)


def ndcg(relevancias: list[bool], k: int) -> float:
    """nDCG@k binário, com o ideal calculado sobre os mesmos candidatos.

    Mede o quanto a ordem coloca os trechos relevantes no topo; não penaliza
    trechos relevantes que a busca vetorial nem trouxe (isso é o recall@20).
    """
    ideal = _dcg(sorted(relevancias, reverse=True)[:k])
    return _dcg(relevancias[:k]) / ideal if ideal else 0.0


def reciprocal_rank(relevancias: list[bool]) -> float:
    return next((1 / posicao for posicao, rel in enumerate(relevancias, start=1) if rel), 0.0)


@dataclass(slots=True)
class ResultadoRecuperacao:
    id: str
    categoria: str
    pergunta: str
    deve_responder: bool
    consulta: str
    # Maior score do reranker entre as buscas que o agente faria; o caso passa
    # pelo limiar quando score_decisao >= NEXUS_MIN_RELEVANCE.
    score_decisao: float | None
    passou_limiar: bool
    tem_fontes_esperadas: bool
    acerto_5: bool | None = None
    acerto_5_vetorial: bool | None = None
    acerto_20: bool | None = None
    rr: float | None = None
    ndcg_5: float | None = None
    ndcg_5_vetorial: float | None = None
    # O mesmo documento em dois formatos (ex.: FAQ em .md e .pdf) dentro do top 5.
    fontes_redundantes: bool = False
    top5: list[dict[str, Any]] = field(default_factory=list)
    tempos_ms: dict[str, float] = field(default_factory=dict)
    erro: str | None = None


def _score_maximo(candidatos: list[dict[str, Any]]) -> float | None:
    scores = [c["score"] for c in candidatos if c.get("score") is not None]
    return max(scores) if scores else None


def recuperar_caso(
    caso: Caso, buscar: Buscador, min_score: float, limite: int = 5
) -> ResultadoRecuperacao:
    """Reproduz a recuperação do agente e mede a qualidade contra as fontes esperadas.

    Como em `agents.agent._recuperar`, a busca com a pergunta anterior só é usada
    quando a primeira não tem trecho acima do limiar. Para a curva do limiar, as
    duas buscas são sempre feitas: o caso passa num limiar `t` se alguma delas
    tiver score >= `t`.
    """
    from agents.agent import consulta_com_historico

    tempos: dict[str, float] = {}

    def _buscar(consulta: str) -> list[dict[str, Any]]:
        candidatos, gastos = buscar(consulta)
        for etapa, ms in gastos.items():
            tempos[etapa] = round(tempos.get(etapa, 0.0) + ms, 2)
        return candidatos

    try:
        candidatos = _buscar(caso.pergunta)
        consulta = caso.pergunta
        score = _score_maximo(candidatos)
        scores = [score]
        if caso.historico:
            consulta_hist = consulta_com_historico(caso.pergunta, caso.historico)
            candidatos_hist = _buscar(consulta_hist)
            scores.append(_score_maximo(candidatos_hist))
            if score is None or score < min_score:
                candidatos, consulta = candidatos_hist, consulta_hist
    except Exception as exc:
        return ResultadoRecuperacao(
            id=caso.id,
            categoria=caso.categoria,
            pergunta=caso.pergunta,
            deve_responder=caso.deve_responder,
            consulta=caso.pergunta,
            score_decisao=None,
            passou_limiar=False,
            tem_fontes_esperadas=bool(caso.fontes_esperadas),
            erro=f"{type(exc).__name__}: {exc}",
        )

    validos = [s for s in scores if s is not None]
    score_decisao = max(validos) if validos else None
    relevantes = [any(f.corresponde(c) for f in caso.fontes_esperadas) for c in candidatos]
    top = candidatos[:limite]
    formatos: dict[str, set[str]] = {}
    for c in top:
        nome = Path(str(c.get("arquivo"))).stem
        formatos.setdefault(nome, set()).add(Path(str(c.get("arquivo"))).suffix)

    resultado = ResultadoRecuperacao(
        id=caso.id,
        categoria=caso.categoria,
        pergunta=caso.pergunta,
        deve_responder=caso.deve_responder,
        consulta=consulta,
        score_decisao=score_decisao,
        passou_limiar=score_decisao is not None and score_decisao >= min_score,
        tem_fontes_esperadas=bool(caso.fontes_esperadas),
        fontes_redundantes=any(len(sufixos) > 1 for sufixos in formatos.values()),
        top5=[
            {
                "arquivo": c.get("arquivo"),
                "secao": c.get("secao"),
                "score": None if c.get("score") is None else round(c["score"], 3),
                "posicao_vetorial": c.get("posicao_vetorial"),
                "relevante": rel,
            }
            for c, rel in zip(top, relevantes, strict=False)
        ],
        tempos_ms=tempos,
    )
    if caso.fontes_esperadas:
        por_vetor = [
            rel
            for _, rel in sorted(
                zip(candidatos, relevantes, strict=True),
                key=lambda par: par[0].get("posicao_vetorial") or 0,
            )
        ]
        resultado.acerto_5 = any(relevantes[:limite])
        resultado.acerto_5_vetorial = any(por_vetor[:limite])
        resultado.acerto_20 = any(relevantes)
        resultado.rr = round(reciprocal_rank(relevantes), 4)
        resultado.ndcg_5 = round(ndcg(relevantes, limite), 4)
        resultado.ndcg_5_vetorial = round(ndcg(por_vetor, limite), 4)
    return resultado


def resumir_recuperacao(resultados: list[ResultadoRecuperacao]) -> dict[str, Any]:
    com_fontes = [r for r in resultados if r.tem_fontes_esperadas and r.erro is None]
    n = len(com_fontes)

    def media(atributo: str) -> float | None:
        valor = _media(float(getattr(r, atributo)) for r in com_fontes)
        return None if valor is None else round(valor, 4)

    return {
        "total": len(resultados),
        "com_fontes_esperadas": n,
        "recall@5": media("acerto_5"),
        "recall@5_vetorial": media("acerto_5_vetorial"),
        "recall@20": media("acerto_20"),
        "mrr": media("rr"),
        "ndcg@5": media("ndcg_5"),
        "ndcg@5_vetorial": media("ndcg_5_vetorial"),
        "fontes_redundantes": _taxa(sum(r.fontes_redundantes for r in resultados), len(resultados)),
        "erros": sum(r.erro is not None for r in resultados),
        "latencia_ms": _latencias(
            [
                {**r.tempos_ms, "total": sum(r.tempos_ms.values())}
                for r in resultados
                if r.tempos_ms
            ],
            (*ETAPAS_RECUPERACAO, "total"),
        ),
    }


def curva_limiar(
    resultados: list[ResultadoRecuperacao], limiares: Iterable[float] | None = None
) -> list[dict[str, Any]]:
    """Precisão e recall do limiar como classificador de "deve responder".

    Positivo = o caso passa no limiar (o LLM é chamado). Precisão = fração dos que
    passam que deveriam ser respondidos; recall = fração dos que deveriam ser
    respondidos que passam. Os que não deveriam e passam dependem do LLM e da
    validação para não virar resposta indevida.
    """
    pontos = [(r.score_decisao, r.deve_responder) for r in resultados if r.erro is None]
    if limiares is None:
        limiares = [x / 2 for x in range(-20, 13)]  # -10,0 a 6,0, passo 0,5
    curva = []
    for limiar in limiares:
        passa = [(s is not None and s >= limiar, deve) for s, deve in pontos]
        vp = sum(p and d for p, d in passa)
        fp = sum(p and not d for p, d in passa)
        fn = sum(not p and d for p, d in passa)
        precisao = _taxa(vp, vp + fp)
        recall = _taxa(vp, vp + fn)
        f1 = (
            2 * precisao * recall / (precisao + recall)
            if precisao is not None and recall and precisao + recall
            else None
        )
        curva.append(
            {
                "limiar": limiar,
                "passam_devem": vp,
                "passam_nao_devem": fp,
                "barradas_devem": fn,
                "precisao": None if precisao is None else round(precisao, 4),
                "recall": None if recall is None else round(recall, 4),
                "f1": None if f1 is None else round(f1, 4),
            }
        )
    return curva


def avaliar_recuperacao(
    casos: list[Caso], buscar: Buscador, min_score: float, limite: int = 5
) -> dict[str, Any]:
    resultados = [recuperar_caso(caso, buscar, min_score, limite) for caso in casos]
    categorias = list(dict.fromkeys(r.categoria for r in resultados))
    devem = [
        r.score_decisao for r in resultados if r.deve_responder and r.score_decisao is not None
    ]
    nao_devem = [
        r.score_decisao for r in resultados if not r.deve_responder and r.score_decisao is not None
    ]
    return {
        "limiar": min_score,
        "resumo": resumir_recuperacao(resultados),
        "por_categoria": {
            c: resumir_recuperacao([r for r in resultados if r.categoria == c]) for c in categorias
        },
        "scores": {
            "deve_responder": {"min": min(devem, default=None), "max": max(devem, default=None)},
            "nao_deve_responder": {
                "min": min(nao_devem, default=None),
                "max": max(nao_devem, default=None),
            },
        },
        "curva_limiar": curva_limiar(resultados),
        "casos": [asdict(r) for r in resultados],
    }


# ------------------------------------------------------------------------ geração


@dataclass(slots=True)
class ResultadoCaso:
    pergunta: str
    deve_responder: bool
    respondeu: bool
    cobertura_ok: bool
    conteudo_ok: bool | None
    faltando: list[str]
    latencia_ms: int
    resposta: str
    fontes: list[str]
    erro: str | None = None
    id: str = ""
    categoria: str = "geral"
    proibidos_encontrados: list[str] = field(default_factory=list)
    motivo_fallback: str | None = None
    rejeitada_1a_tentativa: bool = False
    problemas_validacao: list[str] = field(default_factory=list)
    chamadas_llm: int = 0
    tokens_entrada: int = 0
    tokens_saida: int = 0
    custo_usd: float | None = None
    tempos_ms: dict[str, float] = field(default_factory=dict)
    # Agente com ferramentas: nomes das ferramentas chamadas, na ordem.
    ferramentas: list[str] = field(default_factory=list)
    tentativas_llm: int = 0
    # Resultado do LLM-juiz ({fiel, justificativa}), só com --juiz e em respostas dadas.
    fidelidade: dict[str, Any] | None = None


def _textos_citados(response: AgentResponse) -> list[str]:
    diagnostico = response.diagnostico
    if diagnostico is None:
        return []
    citados = set(diagnostico.documentos_citados)
    return [t["texto"] for t in diagnostico.trechos_usados if t.get("documento") in citados]


def avaliar_caso(
    caso: Caso,
    executar: Executor,
    juiz: Juiz | None = None,
    custo: Callable[[int, int], float | None] | None = None,
) -> ResultadoCaso:
    base = {"id": caso.id, "categoria": caso.categoria}
    inicio = time.perf_counter()
    try:
        response = executar(caso.pergunta, caso.historico)
    except Exception as exc:
        return ResultadoCaso(
            pergunta=caso.pergunta,
            deve_responder=caso.deve_responder,
            respondeu=False,
            cobertura_ok=False,
            conteudo_ok=False if caso.esperado else None,
            faltando=list(caso.esperado),
            latencia_ms=round((time.perf_counter() - inicio) * 1000),
            resposta="",
            fontes=[],
            erro=f"{type(exc).__name__}: {exc}",
            **base,
        )

    latencia_ms = round((time.perf_counter() - inicio) * 1000)
    respondeu = response.encontrou_resposta
    faltando = [item for item in caso.esperado if not _contem(response.resposta, item)]
    proibidos = [item for item in caso.proibido if respondeu and _contem(response.resposta, item)]
    conteudo_ok = (
        (respondeu and not faltando and not proibidos)
        if caso.deve_responder and caso.esperado
        else None
    )
    resultado = ResultadoCaso(
        pergunta=caso.pergunta,
        deve_responder=caso.deve_responder,
        respondeu=respondeu,
        cobertura_ok=respondeu == caso.deve_responder,
        conteudo_ok=conteudo_ok,
        faltando=faltando if caso.deve_responder else [],
        latencia_ms=latencia_ms,
        resposta=response.resposta,
        fontes=[fonte.arquivo for fonte in response.fontes],
        proibidos_encontrados=proibidos,
        **base,
    )
    diagnostico = response.diagnostico
    if diagnostico is not None:
        resultado.motivo_fallback = diagnostico.motivo_fallback
        resultado.rejeitada_1a_tentativa = diagnostico.rejeitada_1a_tentativa
        resultado.problemas_validacao = list(diagnostico.problemas_validacao)
        resultado.chamadas_llm = diagnostico.chamadas_llm
        resultado.tentativas_llm = diagnostico.tentativas_llm
        resultado.ferramentas = [f["nome"] for f in diagnostico.ferramentas]
        resultado.tokens_entrada = diagnostico.tokens_entrada
        resultado.tokens_saida = diagnostico.tokens_saida
        resultado.tempos_ms = dict(diagnostico.tempos_ms)
        if custo is not None and diagnostico.chamadas_llm:
            resultado.custo_usd = custo(diagnostico.tokens_entrada, diagnostico.tokens_saida)
    if juiz is not None and respondeu:
        try:
            resultado.fidelidade = juiz(caso.pergunta, response.resposta, _textos_citados(response))
        except Exception as exc:
            resultado.fidelidade = {"fiel": None, "erro": f"{type(exc).__name__}: {exc}"}
    return resultado


def resumir(resultados: list[ResultadoCaso]) -> dict[str, Any]:
    total = len(resultados)
    com_conteudo = [r for r in resultados if r.conteudo_ok is not None]
    devem = [r for r in resultados if r.deve_responder]
    nao_devem = [r for r in resultados if not r.deve_responder]
    com_llm = [r for r in resultados if r.chamadas_llm]
    latencias = [r.latencia_ms for r in resultados if r.erro is None]
    julgados = [r for r in resultados if r.fidelidade and r.fidelidade.get("fiel") is not None]
    custos = [r.custo_usd for r in resultados if r.custo_usd is not None]
    respondidas = [r for r in resultados if r.respondeu]
    custo_total = sum(custos) if custos else None
    falsos_positivos = sum(r.respondeu for r in nao_devem)
    return {
        "total": total,
        "cobertura": _taxa(sum(r.cobertura_ok for r in resultados), total),
        "conteudo": _taxa(sum(bool(r.conteudo_ok) for r in com_conteudo), len(com_conteudo)),
        "respondeu_quando_devia": _taxa(sum(r.respondeu for r in devem), len(devem)),
        "recusa_correta": _taxa(sum(not r.respondeu for r in nao_devem), len(nao_devem)),
        "falsos_positivos": falsos_positivos,
        "taxa_falsos_positivos": _taxa(falsos_positivos, len(nao_devem)),
        "respostas_com_proibido": sum(bool(r.proibidos_encontrados) for r in resultados),
        "erros": sum(r.erro is not None for r in resultados),
        "latencia_media_ms": round(sum(latencias) / len(latencias)) if latencias else None,
        "alucinacao": {
            "chamaram_llm": len(com_llm),
            "rejeicao_1a_tentativa": _taxa(
                sum(r.rejeitada_1a_tentativa for r in com_llm), len(com_llm)
            ),
            "fallback_validacao": _taxa(
                sum(r.motivo_fallback == "validacao" for r in com_llm), len(com_llm)
            ),
            "julgadas": len(julgados),
            "fidelidade": _taxa(sum(bool(r.fidelidade["fiel"]) for r in julgados), len(julgados)),
        },
        "operacao": {
            "latencia_ms": {
                "total": {
                    "p50": _percentil(latencias, 0.5),
                    "p95": _percentil(latencias, 0.95),
                },
                **_latencias([r.tempos_ms for r in resultados], ETAPAS),
            },
            "chamadas_llm_media": _media(r.chamadas_llm for r in resultados),
            "tokens_entrada_medio": _media(r.tokens_entrada for r in com_llm),
            "tokens_saida_medio": _media(r.tokens_saida for r in com_llm),
            "custo_total_usd": custo_total,
            "custo_medio_usd": custo_total / total if custos and total else None,
            "custo_por_resposta_usd": (
                custo_total / len(respondidas) if custos and respondidas else None
            ),
        },
    }


LIMITE_ATINGIDO = "Não executado: limite de requisições do provedor atingido."


def _limite_de_taxa(erro: str | None) -> bool:
    return bool(erro) and ("RateLimit" in erro or "Error code: 429" in erro)


def _erro_do_juiz(caso: dict[str, Any] | ResultadoCaso) -> str | None:
    fidelidade = caso.get("fidelidade") if isinstance(caso, dict) else caso.fidelidade
    return (fidelidade or {}).get("erro")


def _reaproveitavel(anterior: dict[str, Any], juiz: Juiz | None) -> bool:
    """Caso sem erro; com juiz, uma resposta dada também precisa do veredito."""
    if anterior.get("erro") is not None:
        return False
    if juiz is None or not anterior.get("respondeu"):
        return True
    return (anterior.get("fidelidade") or {}).get("fiel") is not None


def avaliar(
    casos: list[Caso],
    executar: Executor,
    *,
    juiz: Juiz | None = None,
    custo: Callable[[int, int], float | None] | None = None,
    anteriores: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Avalia a geração caso a caso.

    `anteriores` (id -> caso de um relatório anterior) permite retomar uma
    execução: casos que já rodaram sem erro são reaproveitados e só os demais
    chamam o LLM; com juiz, uma resposta sem veredito também roda de novo. Ao
    bater no limite de requisições do provedor (no agente ou no juiz), os casos
    restantes não são executados e ficam com erro, para a próxima retomada.
    """
    anteriores = anteriores or {}
    resultados: list[ResultadoCaso] = []
    reaproveitados = 0
    limite = False
    for caso in casos:
        anterior = anteriores.get(caso.id)
        if anterior is not None and _reaproveitavel(anterior, juiz):
            resultados.append(ResultadoCaso(**anterior))
            reaproveitados += 1
            continue
        if limite:
            resultados.append(
                ResultadoCaso(
                    pergunta=caso.pergunta,
                    deve_responder=caso.deve_responder,
                    respondeu=False,
                    cobertura_ok=False,
                    conteudo_ok=False if caso.esperado else None,
                    faltando=list(caso.esperado),
                    latencia_ms=0,
                    resposta="",
                    fontes=[],
                    erro=LIMITE_ATINGIDO,
                    id=caso.id,
                    categoria=caso.categoria,
                )
            )
            continue
        resultado = avaliar_caso(caso, executar, juiz, custo)
        limite = _limite_de_taxa(resultado.erro) or _limite_de_taxa(_erro_do_juiz(resultado))
        resultados.append(resultado)
    categorias = list(dict.fromkeys(r.categoria for r in resultados))
    return {
        "resumo": resumir(resultados),
        "por_categoria": {
            c: resumir([r for r in resultados if r.categoria == c]) for c in categorias
        },
        "reaproveitados": reaproveitados,
        "casos": [asdict(r) for r in resultados],
    }


# ---------------------------------------------------------- execução com o agente


def buscar_no_indice(consulta: str) -> tuple[list[dict[str, Any]], dict[str, float]]:
    """Buscador real: mesma recuperação e mesmos limites do agente, sem o LLM."""
    from agents.agent import LIMITE_CANDIDATOS, LIMITE_TRECHOS, get_retriever, resumo_trecho

    recuperacao = get_retriever().retrieve_detalhado(
        consulta, limit=LIMITE_TRECHOS, candidate_limit=LIMITE_CANDIDATOS
    )
    return [resumo_trecho(p) for p in recuperacao.candidatos], dict(recuperacao.tempos_ms)


@contextmanager
def usando_modelo(modelo: str) -> Iterator[None]:
    """Troca GROQ_MODEL temporariamente e recria o agente com o novo modelo."""
    from agents import agent as agent_module

    anterior = os.environ.get("GROQ_MODEL")
    os.environ["GROQ_MODEL"] = modelo
    agent_module.get_agent.cache_clear()
    try:
        yield
    finally:
        if anterior is None:
            os.environ.pop("GROQ_MODEL", None)
        else:
            os.environ["GROQ_MODEL"] = anterior
        agent_module.get_agent.cache_clear()


def avaliar_modelo(
    modelo: str,
    casos: list[Caso],
    *,
    juiz: Juiz | None = None,
    anteriores: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    from agents.agent import executar_agente
    from nexus_ai.config import calcular_custo_usd

    def custo(entrada: int, saida: int) -> float | None:
        return calcular_custo_usd(entrada, saida, modelo)

    with usando_modelo(modelo):
        relatorio = avaliar(casos, executar_agente, juiz=juiz, custo=custo, anteriores=anteriores)
        return {"modelo": modelo, **relatorio}


def candidato_aprovado(base: dict[str, Any], candidato: dict[str, Any]) -> bool:
    """O candidato só substitui o modelo atual se não piorar cobertura, conteúdo
    nem a quantidade de respostas dadas a perguntas fora do escopo."""

    def valor(resumo: dict[str, Any], chave: str) -> float:
        return resumo[chave] if resumo[chave] is not None else 0.0

    return (
        valor(candidato, "cobertura") >= valor(base, "cobertura")
        and valor(candidato, "conteudo") >= valor(base, "conteudo")
        and candidato["falsos_positivos"] <= base["falsos_positivos"]
        and candidato["erros"] == 0
    )
