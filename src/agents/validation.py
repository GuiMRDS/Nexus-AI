"""Controle de alucinação: limiar de relevância e verificação de consistência."""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict, Field

from processing.retrieval import RetrievedPassage

# Referências como "[Documento 2]" não são valores do conteúdo e não devem ser checadas.
_DOCUMENT_REF = re.compile(r"\[?\bdocumentos?\s+\d+(?:\s*(?:,|e)\s*\d+)*\]?", re.IGNORECASE)
_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")


def _schema_estrito(schema: dict[str, Any]) -> None:
    """Ajusta o JSON Schema ao modo strict da Groq: todos os campos obrigatórios,
    sem `default`. O `additionalProperties: false` vem de `extra="forbid"`."""
    schema["required"] = list(schema["properties"])
    for campo in schema["properties"].values():
        campo.pop("default", None)


# Enviada com strict=True (ver get_agent): sem isso o modelo às vezes devolve o
# próprio schema em vez do objeto. A docstring vira a descrição do schema no prompt.
class RespostaGerada(BaseModel):
    """Saída estruturada pedida ao LLM, antes da validação."""

    model_config = ConfigDict(extra="forbid", json_schema_extra=_schema_estrito)

    resposta: str = Field(
        description="Resposta direta à pergunta, usando somente os trechos fornecidos."
    )
    encontrou_resposta: bool = Field(
        description="true se os trechos contêm a informação pedida; false caso contrário."
    )
    documentos_citados: list[int] = Field(
        default_factory=list,
        description="Números dos [Documento N] que sustentam a resposta.",
    )


class RespostaComCalculos(RespostaGerada):
    """Saída estruturada pedida ao LLM, antes da validação, com as contas feitas."""

    calculos: list[str] = Field(
        default_factory=list,
        description=(
            "Uma expressão aritmética para cada valor da resposta que foi calculado e não "
            "aparece nos trechos, só com números dos trechos e + - * / ( ), por exemplo "
            '"249,90 - 79,90" ou "79,90 * 12". Lista vazia se nenhum valor foi calculado.'
        ),
    )


def filtrar_por_relevancia(
    passages: list[RetrievedPassage],
    min_score: float,
) -> list[RetrievedPassage]:
    """Descarta trechos cujo score do reranker está abaixo do limiar."""
    return [
        passage
        for passage in passages
        if passage.rerank_score is not None and passage.rerank_score >= min_score
    ]


def _normalizar_numero(value: str) -> str:
    """Trata "79,90", "79.90" e "1.000" de forma equivalente."""
    digits = re.sub(r"[.,]", "", value)
    return digits.lstrip("0") or "0"


def _numeros(text: str) -> set[str]:
    return {_normalizar_numero(match) for match in _NUMBER.findall(text)}


# Constantes que uma conta pode usar sem estarem nos trechos: 1 (em "1 - 10%"),
# 12 (meses de um ano) e 100 (porcentagem).
CONSTANTES_CALCULO = {"1", "12", "100"}


class CalculoFeito(Protocol):
    """Uma conta feita pela calculadora do agente (`agents.ferramentas.Calculo`)."""

    resultado: float
    operandos: list[str]


def _formas(valor: float) -> set[str]:
    """Formas normalizadas de um número: 958.8 casa com "958,80" e com "958,8"."""
    formas = {_normalizar_numero(f"{valor:.2f}"), _normalizar_numero(repr(round(valor, 2)))}
    if float(valor).is_integer():
        formas.add(_normalizar_numero(str(int(valor))))
    return formas


def numeros_derivados(calculos: Iterable[CalculoFeito], permitidos: set[str]) -> set[str]:
    """Resultados de contas cujos operandos têm respaldo (nos trechos, na pergunta ou em
    outra conta já aceita). Uma conta com número inventado não gera derivado nenhum.

    As constantes (1, 12, 100) usadas numa conta aceita também passam a valer no texto:
    "79,90 * 12 = 958,80" pode ser escrito como "R$ 958,80 em 12 meses". Fora de uma
    conta aceita, continuam sem respaldo."""
    aceitos: set[str] = set()
    pendentes = list(calculos)
    mudou = True
    while mudou and pendentes:
        mudou = False
        base = permitidos | aceitos | CONSTANTES_CALCULO
        for calculo in list(pendentes):
            if all(_formas(float(op)) & base for op in calculo.operandos):
                aceitos |= _formas(calculo.resultado)
                for op in calculo.operandos:
                    aceitos |= _formas(float(op)) & CONSTANTES_CALCULO
                pendentes.remove(calculo)
                mudou = True
    return aceitos


def validar_resposta(
    gerada: RespostaGerada,
    passages: list[RetrievedPassage],
    pergunta: str = "",
    calculos: Iterable[CalculoFeito] = (),
) -> list[str]:
    """Verifica se a resposta tem respaldo nos trechos. Devolve a lista de problemas.

    Checagens determinísticas (sem uma segunda chamada ao LLM):
    - toda resposta afirmativa precisa citar ao menos um documento existente;
    - todo número da resposta (preços, limites, prazos, datas) precisa aparecer
      nos documentos citados ou na própria pergunta, ou ser o resultado de uma conta
      da calculadora cujos operandos estão lá (números derivados, só no agente com
      ferramentas).
    """
    if not gerada.encontrou_resposta:
        return []

    problemas: list[str] = []
    invalidos = [n for n in gerada.documentos_citados if not 1 <= n <= len(passages)]
    if invalidos:
        problemas.append(
            f"Documentos citados inexistentes: {invalidos}. "
            f"Use apenas números entre 1 e {len(passages)}."
        )

    citados = [passages[n - 1] for n in gerada.documentos_citados if 1 <= n <= len(passages)]
    if not citados:
        problemas.append("A resposta não cita nenhum documento que a sustente.")
        return problemas

    numeros_resposta = _numeros(_DOCUMENT_REF.sub(" ", gerada.resposta))
    numeros_permitidos = _numeros(pergunta)
    for passage in citados:
        numeros_permitidos |= _numeros(passage.text)
    numeros_permitidos |= numeros_derivados(calculos, numeros_permitidos)
    sem_respaldo = sorted(numeros_resposta - numeros_permitidos)
    if sem_respaldo:
        problemas.append(
            "Valores sem respaldo nos documentos citados: "
            + ", ".join(sem_respaldo)
            + ". Use apenas valores que aparecem nos trechos."
        )
    return problemas
