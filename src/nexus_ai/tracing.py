"""Tracing de uma consulta: um span por estágio (recuperação, rerank, LLM, ferramentas, validação).

Os spans são sempre gravados em memória (`Trace.spans`) para irem ao SQLite e ao painel,
sem depender de nenhum serviço. Com o extra `observabilidade` instalado e
`NEXUS_OTEL_EXPORTADOR=console` ou `otlp`, cada span também vira um span do OpenTelemetry,
com o mesmo trace_id; o exportador OTLP lê o destino das variáveis padrão do OpenTelemetry
(`OTEL_EXPORTER_OTLP_ENDPOINT`).

Sem trace ativo, `span()` não faz nada: o código instrumentado roda igual em testes,
scripts e na avaliação.
"""

from __future__ import annotations

import logging
import time
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any
from uuid import uuid4

from nexus_ai.config import get_otel_exportador

logger = logging.getLogger("nexus_ai.tracing")

_trace_atual: ContextVar[Trace | None] = ContextVar("nexus_trace", default=None)
_span_atual: ContextVar[Span | None] = ContextVar("nexus_span", default=None)

Atributo = str | int | float | bool


def _limpar(atributos: dict[str, Any]) -> dict[str, Atributo]:
    """Só valores escalares (o que o OpenTelemetry aceita); None é descartado."""
    limpos: dict[str, Atributo] = {}
    for chave, valor in atributos.items():
        if valor is None:
            continue
        if isinstance(valor, float):
            valor = round(valor, 6)
        elif not isinstance(valor, str | int | bool):
            valor = str(valor)
        limpos[chave] = valor
    return limpos


@dataclass(slots=True)
class Span:
    id: str
    nome: str
    pai: str | None
    inicio_ms: float
    duracao_ms: float | None = None
    atributos: dict[str, Atributo] = field(default_factory=dict)
    _otel: Any = None

    def definir(self, **atributos: Any) -> None:
        limpos = _limpar(atributos)
        self.atributos.update(limpos)
        if self._otel is not None:
            self._otel.set_attributes(limpos)

    def como_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "nome": self.nome,
            "pai": self.pai,
            "inicio_ms": round(self.inicio_ms, 2),
            "duracao_ms": round(self.duracao_ms, 2) if self.duracao_ms is not None else None,
            "atributos": dict(self.atributos),
        }


@dataclass(slots=True)
class Trace:
    trace_id: str
    inicio: float
    spans: list[Span] = field(default_factory=list)

    def relativo_ms(self, instante: float) -> float:
        return (instante - self.inicio) * 1000

    def como_lista(self) -> list[dict[str, Any]]:
        return [span.como_dict() for span in self.spans]


@lru_cache(maxsize=1)
def _tracer_otel() -> Any | None:
    """Tracer do OpenTelemetry, ou None se desligado ou sem o extra instalado."""
    exportador = get_otel_exportador()
    if exportador is None:
        return None
    try:
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor, ConsoleSpanExporter
    except ImportError:
        logger.warning(
            "NEXUS_OTEL_EXPORTADOR=%s, mas o OpenTelemetry não está instalado "
            "(uv sync --extra observabilidade); spans só no SQLite.",
            exportador,
        )
        return None
    if exportador == "otlp":
        try:
            from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        except ImportError:
            logger.warning("Exportador OTLP não instalado; usando o console.")
            destino: Any = ConsoleSpanExporter()
        else:
            destino = OTLPSpanExporter()
    else:
        destino = ConsoleSpanExporter()
    provedor = TracerProvider(resource=Resource.create({"service.name": "nexus-ai"}))
    provedor.add_span_processor(BatchSpanProcessor(destino))
    return provedor.get_tracer("nexus_ai")


def trace_atual() -> Trace | None:
    return _trace_atual.get()


@contextmanager
def iniciar_trace(nome: str = "consulta", **atributos: Any):
    """Abre um trace (ou reaproveita o ativo) com um span raiz."""
    existente = _trace_atual.get()
    if existente is not None:
        with span(nome, **atributos):
            yield existente
        return
    trace = Trace(trace_id=uuid4().hex, inicio=time.perf_counter())
    token = _trace_atual.set(trace)
    try:
        with span(nome, **atributos):
            yield trace
    finally:
        _trace_atual.reset(token)


def _abrir_otel(nome: str, pai: Span | None, atributos: dict[str, Atributo], **extra: Any):
    tracer = _tracer_otel()
    if tracer is None:
        return None
    from opentelemetry import trace as otel_trace

    contexto = otel_trace.set_span_in_context(pai._otel) if pai and pai._otel else None
    return tracer.start_span(nome, context=contexto, attributes=atributos, **extra)


@contextmanager
def span(nome: str, **atributos: Any):
    """Span de um estágio. Sem trace ativo, devolve um span solto que não é gravado."""
    trace = _trace_atual.get()
    pai = _span_atual.get()
    inicio = time.perf_counter()
    limpos = _limpar(atributos)
    atual = Span(
        id=uuid4().hex[:16],
        nome=nome,
        pai=pai.id if pai else None,
        inicio_ms=trace.relativo_ms(inicio) if trace else 0.0,
        atributos=limpos,
    )
    if trace is None:
        yield atual
        return
    atual._otel = _abrir_otel(nome, pai, limpos)
    if pai is None and atual._otel is not None:
        # O trace_id do OpenTelemetry passa a ser o da consulta, para casar com o coletor.
        trace.trace_id = format(atual._otel.get_span_context().trace_id, "032x")
    trace.spans.append(atual)
    token = _span_atual.set(atual)
    try:
        yield atual
    except Exception as exc:
        atual.definir(erro=type(exc).__name__)
        raise
    finally:
        _span_atual.reset(token)
        atual.duracao_ms = (time.perf_counter() - inicio) * 1000
        if atual._otel is not None:
            atual._otel.end()


def registrar_spans(etapas: list[tuple[str, float]]) -> None:
    """Grava estágios já medidos, na ordem em que rodaram e terminando agora.

    Ex.: embedding, busca e rerank, cronometrados dentro do `Retriever`. O último termina
    no instante da chamada, e cada anterior termina onde o seguinte começa.
    """
    trace = _trace_atual.get()
    if trace is None or not etapas:
        return
    pai = _span_atual.get()
    fim_rel = trace.relativo_ms(time.perf_counter())
    fim_ns = time.time_ns()
    novos = []
    for nome, duracao_ms in reversed(etapas):
        inicio_rel = fim_rel - duracao_ms
        inicio_ns = fim_ns - int(duracao_ms * 1_000_000)
        novos.append(
            Span(
                id=uuid4().hex[:16],
                nome=nome,
                pai=pai.id if pai else None,
                inicio_ms=inicio_rel,
                duracao_ms=duracao_ms,
            )
        )
        otel = _abrir_otel(nome, pai, {}, start_time=inicio_ns)
        if otel is not None:
            otel.end(end_time=fim_ns)
        fim_rel, fim_ns = inicio_rel, inicio_ns
    trace.spans.extend(reversed(novos))


def registrar_span(nome: str, duracao_ms: float, **atributos: Any) -> None:
    """Grava um único estágio já medido, terminando agora."""
    trace = _trace_atual.get()
    if trace is None:
        return
    registrar_spans([(nome, duracao_ms)])
    if atributos:
        trace.spans[-1].definir(**atributos)
