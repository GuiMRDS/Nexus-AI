"""Logs estruturados em JSON, com trace_id e interacao_id, sem segredos nem dados pessoais.

Cada linha é um objeto JSON com `ts`, `nivel`, `logger`, `mensagem`, o `trace_id` da
consulta em andamento, o `interacao_id` (quando já existe) e os campos passados em
`extra=`. Antes de sair, o texto passa por `mascarar`: a chave da Groq (`gsk_...`),
e-mails, CPFs e números de cartão viram `[removido]`. A pergunta do usuário nunca é
logada, só o tamanho dela; o texto completo fica no SQLite de monitoramento.
"""

from __future__ import annotations

import json
import logging
import os
import re
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any

from nexus_ai.config import get_logs_json
from nexus_ai.tracing import trace_atual

interacao_atual: ContextVar[str | None] = ContextVar("nexus_interacao", default=None)

_PADROES_SENSIVEIS = [
    re.compile(r"gsk_[A-Za-z0-9]{8,}"),  # chave da Groq
    re.compile(r"ocid1\.[a-z0-9.\-_]+", re.IGNORECASE),  # OCIDs da OCI
    re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"),  # e-mails
    re.compile(r"\b\d{3}\.?\d{3}\.?\d{3}-?\d{2}\b"),  # CPF
    re.compile(r"\b(?:\d[ -]?){13,19}\b"),  # cartão
]
# Campos padrão do LogRecord, que não são repassados como extras.
_CAMPOS_PADRAO = set(vars(logging.makeLogRecord({}))) | {"message", "asctime"}


def mascarar(texto: str) -> str:
    chave = os.getenv("GROQ_API_KEY", "").strip()
    if chave:
        texto = texto.replace(chave, "[removido]")
    for padrao in _PADROES_SENSIVEIS:
        texto = padrao.sub("[removido]", texto)
    return texto


def _valor(valor: Any) -> Any:
    if isinstance(valor, str):
        return mascarar(valor)
    if isinstance(valor, dict):
        return {k: _valor(v) for k, v in valor.items()}
    if isinstance(valor, list | tuple):
        return [_valor(v) for v in valor]
    if valor is None or isinstance(valor, bool | int | float):
        return valor
    return mascarar(str(valor))


class FormatadorJSON(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        trace = trace_atual()
        evento: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "nivel": record.levelname,
            "logger": record.name,
            "mensagem": mascarar(record.getMessage()),
            "trace_id": getattr(record, "trace_id", None) or (trace.trace_id if trace else None),
            "interacao_id": getattr(record, "interacao_id", None) or interacao_atual.get(),
        }
        for chave, valor in vars(record).items():
            if chave not in _CAMPOS_PADRAO and chave not in evento:
                evento[chave] = _valor(valor)
        if record.exc_info:
            evento["excecao"] = mascarar(self.formatException(record.exc_info))
        return json.dumps(
            {k: v for k, v in evento.items() if v is not None}, ensure_ascii=False, default=str
        )


def configurar_logs(nivel: int = logging.INFO) -> None:
    """Liga os logs JSON no logger `nexus_ai` (idempotente). NEXUS_LOGS_JSON=0 desliga."""
    if not get_logs_json():
        return
    raiz = logging.getLogger("nexus_ai")
    if any(isinstance(h.formatter, FormatadorJSON) for h in raiz.handlers):
        return
    handler = logging.StreamHandler()
    handler.setFormatter(FormatadorJSON())
    raiz.addHandler(handler)
    raiz.setLevel(nivel)
    raiz.propagate = False
