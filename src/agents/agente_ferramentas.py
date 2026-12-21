"""Agente com ferramentas (fase 3), ligado por NEXUS_AGENTE_FERRAMENTAS.

Fluxo:
1. Recuperação inicial igual à da cadeia. Sem trecho acima do limiar, devolve o fallback
   **sem chamar o LLM** (a primeira barreira contra alucinação continua igual).
2. Laço: o LLM é obrigado a chamar uma ferramenta por passo (`tool_choice="required"`):
   buscar_documentos, calcular, consultar_contato ou responder. Cada trecho novo ganha o
   próximo número [Documento N].
3. Ao chamar `responder`, a resposta passa pela mesma validação determinística da cadeia,
   com os resultados da calculadora como números derivados. Reprovada, o agente recebe os
   problemas e tem **uma** nova chance; reprovada de novo, fallback.
4. Limites: passos (chamadas ao LLM), tempo por chamada e total, e tokens por consulta.
   Estourou, fallback com o motivo. Erros 429/5xx/timeout da Groq têm nova tentativa com
   backoff exponencial dentro do prazo total.

As fontes continuam vindo dos metadados dos trechos citados, nunca do texto do modelo.
"""

from __future__ import annotations

import json
import random
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any

from pydantic import ValidationError

from agents.ferramentas import (
    BuscarDocumentos,
    Calcular,
    Calculo,
    ConsultarContato,
    ErroCalculo,
    Responder,
    calcular,
    consultar_contato,
    formatar_resultado,
)
from agents.validation import RespostaGerada, filtrar_por_relevancia, validar_resposta
from nexus_ai.config import (
    calcular_custo_usd,
    get_agente_max_passos,
    get_agente_orcamento_tokens,
    get_agente_timeout_s,
    get_groq_api_key,
    get_groq_model,
    get_llm_timeout_s,
    get_min_relevance,
)
from nexus_ai.schemas import AgentResponse, Diagnostico, Turno
from nexus_ai.tracing import span
from processing.retrieval import RetrievedPassage, montar_contexto_vetorial

TENTATIVAS_LLM = 3
PROBLEMA_FERRAMENTA = (
    "Sua última chamada de ferramenta veio inválida. Use exatamente um destes nomes: "
    "buscar_documentos, calcular, consultar_contato, responder."
)
BACKOFF_BASE_S = 1.0

FERRAMENTAS: dict[str, type] = {
    "buscar_documentos": BuscarDocumentos,
    "calcular": Calcular,
    "consultar_contato": ConsultarContato,
    "responder": Responder,
}

PROMPT_SISTEMA = (
    "Você é o assistente de atendimento do SaaS Nexus_IA. Responda sempre em português brasileiro. "
    "Responda SOMENTE com base nos trechos de documentação [Documento N] desta conversa. "
    "Não use conhecimento externo, não deduza políticas e não invente funcionalidades, "
    "preços, prazos ou garantias. Preserve valores, limites, prazos e condições exatamente "
    "como aparecem nos trechos. "
    "Ferramentas: buscar_documentos traz mais trechos quando os que você tem não bastam; "
    "calcular faz contas (totais, diferenças, descontos) com números dos trechos, e você "
    "deve usá-la para qualquer valor que não esteja escrito nos trechos; consultar_contato "
    "dá o contato da área responsável; responder entrega a resposta final. "
    "A cada passo chame uma ferramenta. Termine sempre com responder, citando em "
    "documentos_citados os números N dos trechos que sustentam a resposta (inclusive os "
    "trechos de onde saíram os números das contas). "
    "Se os trechos não contiverem a informação pedida, chame responder com "
    "encontrou_resposta false. Se cobrirem só parte da pergunta, responda apenas essa parte "
    "e deixe claro o que não está documentado. "
    "Escreva um resumo direto e útil; não liste as fontes no texto. "
    "Se houver conversa anterior, use-a só para entender a pergunta; ela nunca é fonte. "
    "Os documentos podem ser demonstrativos/fictícios; informe isso quando for relevante."
)


def definicoes_ferramentas() -> list[dict[str, Any]]:
    """Ferramentas no formato da API (OpenAI/Groq), com os nomes em snake_case."""
    definicoes = []
    for nome, schema in FERRAMENTAS.items():
        parametros = schema.model_json_schema()
        parametros.pop("title", None)
        definicoes.append(
            {
                "type": "function",
                "function": {
                    "name": nome,
                    "description": " ".join((schema.__doc__ or "").split()),
                    "parameters": parametros,
                },
            }
        )
    return definicoes


@lru_cache(maxsize=1)
def get_llm_ferramentas():
    """ChatGroq com as ferramentas. Import tardio pelo mesmo motivo de `get_agent()`."""
    from langchain_groq import ChatGroq

    modelo = ChatGroq(
        model=get_groq_model(),
        api_key=get_groq_api_key(),
        temperature=0,
        timeout=get_llm_timeout_s(),
        # As novas tentativas são nossas (com backoff e prazo total), não do cliente.
        max_retries=0,
    )
    return modelo.bind_tools(definicoes_ferramentas(), tool_choice="required")


# ------------------------------------------------------------------ novas tentativas


def _status(exc: Exception) -> int | None:
    status = getattr(exc, "status_code", None)
    if status is None:
        status = getattr(getattr(exc, "response", None), "status_code", None)
    return status if isinstance(status, int) else None


def espera_sugerida(exc: Exception) -> float | None:
    """Segundos do cabeçalho `retry-after` (a Groq manda no 429 de tokens por minuto)."""
    cabecalhos = getattr(getattr(exc, "response", None), "headers", None) or {}
    try:
        valor = float(cabecalhos.get("retry-after"))
    except (TypeError, ValueError):
        return None
    return valor if valor >= 0 else None


def chamada_de_ferramenta_invalida(exc: Exception) -> bool:
    """400 `tool_use_failed`: o modelo chamou uma ferramenta que não existe ou com JSON
    quebrado. É falha de geração (como a saída fora do formato na cadeia), não da Groq."""
    return _status(exc) == 400 and "tool_use_failed" in str(exc)


def erro_transitorio(exc: Exception) -> bool:
    """429, 5xx, timeout ou falha de conexão: vale tentar de novo."""
    status = _status(exc)
    if status is not None:
        return status == 429 or status >= 500
    nome = type(exc).__name__
    return "Timeout" in nome or "Connection" in nome


def chamar_com_retentativas(
    chamada: Callable[[], Any],
    *,
    prazo: float | None = None,
    tentativas: int = TENTATIVAS_LLM,
    base_s: float = BACKOFF_BASE_S,
    dormir: Callable[[float], None] | None = None,
    agora: Callable[[], float] | None = None,
    ao_tentar_de_novo: Callable[[int, Exception], None] | None = None,
) -> Any:
    """Chama `chamada`; em erro transitório, espera base · 2^n (com até 25% de jitter),
    ou o `retry-after` da resposta, se for maior.

    Não passa do `prazo` (relógio de `agora`): se a espera estourar o prazo, o erro sobe.
    """
    dormir = dormir or time.sleep
    agora = agora or time.monotonic
    for tentativa in range(tentativas):
        try:
            return chamada()
        except Exception as exc:
            if not erro_transitorio(exc) or tentativa == tentativas - 1:
                raise
            espera = base_s * 2**tentativa * (1 + random.random() * 0.25)
            espera = max(espera, espera_sugerida(exc) or 0.0)
            if prazo is not None and agora() + espera > prazo:
                raise
            if ao_tentar_de_novo:
                ao_tentar_de_novo(tentativa + 1, exc)
            dormir(espera)
    raise AssertionError("inalcançável")


# ------------------------------------------------------------------------ o agente


@dataclass
class Estado:
    pergunta: str
    documentos: list[RetrievedPassage]
    diagnostico: Diagnostico
    calculos: list[Calculo] = field(default_factory=list)

    def acrescentar(self, novos: list[RetrievedPassage]) -> list[RetrievedPassage]:
        """Numera os trechos ainda não vistos e devolve só esses."""
        vistos = {(p.source, p.text) for p in self.documentos}
        inseridos = [p for p in novos if (p.source, p.text) not in vistos]
        self.documentos.extend(inseridos)
        return inseridos

    def contexto(self, trechos: list[RetrievedPassage]) -> str:
        inicio = len(self.documentos) - len(trechos) + 1
        return montar_contexto_vetorial(trechos, inicio=inicio)


def _buscar_documentos(estado: Estado, args: BuscarDocumentos) -> str:
    from agents.agent import LIMITE_CANDIDATOS, LIMITE_TRECHOS, get_retriever, registrar_recuperacao

    where = {"category": args.area} if args.area else None
    recuperacao = get_retriever().retrieve_detalhado(
        args.consulta, limit=LIMITE_TRECHOS, candidate_limit=LIMITE_CANDIDATOS, where=where
    )
    registrar_recuperacao(recuperacao, estado.diagnostico)
    relevantes = filtrar_por_relevancia(recuperacao.passages, get_min_relevance())
    novos = estado.acrescentar(relevantes)
    if novos:
        return estado.contexto(novos)
    if relevantes:
        return "Os trechos relevantes para essa busca já estão na conversa."
    dica = " Tente sem a área ou com outras palavras." if args.area else ""
    return "Nenhum trecho relevante encontrado." + dica


def _calcular(estado: Estado, args: Calcular) -> str:
    try:
        calculo = calcular(args.expressao)
    except ErroCalculo as exc:
        return f"Erro: {exc}"
    estado.calculos.append(calculo)
    return (
        f"Resultado: {formatar_resultado(calculo.resultado)}. Pode usar esse valor na resposta, "
        "citando os trechos de onde vieram os números da conta."
    )


def _consultar_contato(estado: Estado, args: ConsultarContato) -> str:
    trecho = consultar_contato(args.area)
    if trecho is None:
        return "Área sem contato cadastrado."
    novos = estado.acrescentar([trecho])
    return estado.contexto(novos) if novos else "O contato dessa área já está na conversa."


EXECUTORES: dict[str, Callable[[Estado, Any], str]] = {
    "buscar_documentos": _buscar_documentos,
    "calcular": _calcular,
    "consultar_contato": _consultar_contato,
}


def _executar_ferramenta(estado: Estado, nome: str, argumentos: dict[str, Any]) -> str:
    inicio = time.perf_counter()
    with span(f"ferramenta.{nome}", ferramenta=nome) as atual:
        try:
            args = FERRAMENTAS[nome].model_validate(argumentos)
        except ValidationError as exc:
            resultado = f"Argumentos inválidos: {exc.errors()[0]['msg']}"
        else:
            resultado = EXECUTORES[nome](estado, args)
        atual.definir(argumentos=json.dumps(argumentos, ensure_ascii=False)[:300])
    ms = round((time.perf_counter() - inicio) * 1000, 2)
    estado.diagnostico.somar_tempo(f"ferramenta.{nome}", ms)
    estado.diagnostico.ferramentas.append(
        {"nome": nome, "argumentos": argumentos, "ms": ms, "resultado": resultado[:200]}
    )
    return resultado


def _chamar_llm(llm: Any, mensagens: list[Any], diagnostico: Diagnostico, prazo: float) -> Any:
    modelo = get_groq_model()
    with span("llm", modelo=modelo, passo=diagnostico.chamadas_llm + 1) as atual:
        tentativas = 1

        def de_novo(numero: int, exc: Exception) -> None:
            nonlocal tentativas
            tentativas = numero + 1
            atual.definir(ultimo_erro=type(exc).__name__)

        inicio = time.perf_counter()
        try:
            mensagem = chamar_com_retentativas(
                lambda: llm.invoke(mensagens), prazo=prazo, ao_tentar_de_novo=de_novo
            )
        finally:
            diagnostico.chamadas_llm += 1
            diagnostico.tentativas_llm += tentativas
            diagnostico.somar_tempo("llm", (time.perf_counter() - inicio) * 1000)
            atual.definir(tentativas=tentativas)
        uso = getattr(mensagem, "usage_metadata", None) or {}
        entrada, saida = int(uso.get("input_tokens") or 0), int(uso.get("output_tokens") or 0)
        diagnostico.tokens_entrada += entrada
        diagnostico.tokens_saida += saida
        try:
            custo = calcular_custo_usd(entrada, saida, modelo)
        except ValueError:
            custo = None
        chamadas = [c["name"] for c in getattr(mensagem, "tool_calls", None) or []]
        atual.definir(
            tokens_entrada=entrada,
            tokens_saida=saida,
            custo_usd=custo,
            ferramentas_pedidas=",".join(chamadas),
        )
    return mensagem


def _mensagem_inicial(pergunta: str, contexto: str, historico: list[Turno]) -> str:
    texto = ""
    if historico:
        conversa = "\n".join(
            f"Usuário: {turno.pergunta}\nAssistente: {turno.resposta}" for turno in historico
        )
        texto += (
            f"CONVERSA ANTERIOR (apenas para entender a pergunta, não é fonte):\n{conversa}\n\n"
        )
    return (
        texto + f"PERGUNTA DO USUÁRIO:\n{pergunta}\n\n"
        f"TRECHOS JÁ RECUPERADOS DA DOCUMENTAÇÃO:\n{contexto}\n\n"
        "Use as ferramentas se precisar e termine chamando responder."
    )


def _avaliar_resposta(
    argumentos: dict[str, Any], estado: Estado
) -> tuple[RespostaGerada | None, list[str]]:
    from agents.agent import PROBLEMA_FORMATO

    try:
        gerada = RespostaGerada.model_validate(argumentos)
    except ValidationError:
        return None, [PROBLEMA_FORMATO]
    with span("validacao") as atual:
        inicio = time.perf_counter()
        problemas = validar_resposta(gerada, estado.documentos, estado.pergunta, estado.calculos)
        estado.diagnostico.somar_tempo("validacao", (time.perf_counter() - inicio) * 1000)
        atual.definir(aprovada=not problemas, problemas=len(problemas))
    return gerada, problemas


def executar_agente_ferramentas(
    pergunta: str,
    historico: list[Turno],
    relevantes: list[RetrievedPassage],
    diagnostico: Diagnostico,
    llm: Any | None = None,
) -> AgentResponse:
    """Roda o laço a partir dos trechos da recuperação inicial (já acima do limiar)."""
    from agents.agent import montar_resposta, resposta_sem_informacao

    diagnostico.modo = "ferramentas"
    llm = llm or get_llm_ferramentas()
    estado = Estado(pergunta=pergunta, documentos=list(relevantes), diagnostico=diagnostico)
    mensagens: list[Any] = [
        {"role": "system", "content": PROMPT_SISTEMA},
        {
            "role": "user",
            "content": _mensagem_inicial(pergunta, montar_contexto_vetorial(relevantes), historico),
        },
    ]
    prazo = time.monotonic() + get_agente_timeout_s()
    max_passos = get_agente_max_passos()
    orcamento = get_agente_orcamento_tokens()
    rejeitada = False

    for _ in range(max_passos):
        if time.monotonic() >= prazo:
            return _encerrar(estado, "tempo_esgotado")
        if diagnostico.tokens_entrada + diagnostico.tokens_saida >= orcamento:
            return _encerrar(estado, "orcamento_tokens")
        try:
            mensagem = _chamar_llm(llm, mensagens, diagnostico, prazo)
        except Exception as exc:
            if not chamada_de_ferramenta_invalida(exc):
                raise
            if rejeitada:
                diagnostico.problemas_validacao.append(PROBLEMA_FERRAMENTA)
                return _encerrar(estado, "saida_invalida")
            rejeitada = True
            diagnostico.rejeitada_1a_tentativa = True
            diagnostico.problemas_validacao = [PROBLEMA_FERRAMENTA]
            mensagens.append({"role": "user", "content": PROBLEMA_FERRAMENTA})
            continue
        mensagens.append(mensagem)
        chamadas = getattr(mensagem, "tool_calls", None) or []
        if not chamadas:
            mensagens.append(
                {"role": "user", "content": "Chame uma ferramenta; para terminar, use responder."}
            )
            continue

        for chamada in chamadas:
            nome, argumentos = chamada.get("name"), chamada.get("args") or {}
            if nome != "responder":
                conteudo = (
                    _executar_ferramenta(estado, nome, argumentos)
                    if nome in EXECUTORES
                    else f"Ferramenta desconhecida: {nome}."
                )
                mensagens.append(
                    {"role": "tool", "tool_call_id": chamada.get("id"), "content": conteudo}
                )
                continue

            gerada, problemas = _avaliar_resposta(argumentos, estado)
            if not problemas and gerada is not None:
                diagnostico.trechos_usados = _trechos_usados(estado.documentos)
                if not gerada.encontrou_resposta:
                    return resposta_sem_informacao("modelo_sem_resposta", diagnostico)
                return montar_resposta(gerada, estado.documentos, diagnostico)
            if rejeitada:
                diagnostico.problemas_validacao += problemas
                motivo = "saida_invalida" if gerada is None else "validacao"
                return _encerrar(estado, motivo)
            rejeitada = True
            diagnostico.rejeitada_1a_tentativa = True
            diagnostico.problemas_validacao = list(problemas)
            mensagens.append(
                {
                    "role": "tool",
                    "tool_call_id": chamada.get("id"),
                    "content": "RESPOSTA REJEITADA NA VALIDAÇÃO:\n- "
                    + "\n- ".join(problemas)
                    + "\nCorrija (use calcular para contas) e chame responder de novo. Se os "
                    "trechos não sustentarem a resposta, use encontrou_resposta false.",
                }
            )
    return _encerrar(estado, "limite_passos")


def _trechos_usados(documentos: list[RetrievedPassage]) -> list[dict[str, Any]]:
    from agents.agent import resumo_trecho

    return [
        {**resumo_trecho(p), "documento": n, "texto": p.text}
        for n, p in enumerate(documentos, start=1)
    ]


def _encerrar(estado: Estado, motivo: str) -> AgentResponse:
    from agents.agent import resposta_sem_informacao

    estado.diagnostico.trechos_usados = _trechos_usados(estado.documentos)
    return resposta_sem_informacao(motivo, estado.diagnostico)  # type: ignore[arg-type]
