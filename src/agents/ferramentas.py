"""Ferramentas do agente (fase 3): schemas de entrada e implementação.

- `buscar_documentos(consulta, area?)`: o `Retriever` atual, com filtro `where` por
  categoria, e o mesmo limiar de relevância da cadeia fixa.
- `calcular(expressao)`: aritmética sem `eval`, só com os nós de `ast` permitidos.
  O resultado entra na validação numérica como número derivado (dívida 2).
- `consultar_contato(area)`: lê a tabela de `07_contatos_areas.md`.
- `responder(...)`: a resposta final, com o mesmo schema da cadeia (`RespostaGerada`).
  O agente é obrigado a chamar alguma ferramenta a cada passo e termina quando chama esta.

Os schemas são classes Pydantic: o LangChain converte a docstring e as descrições dos
campos na definição da ferramenta enviada à Groq.
"""

from __future__ import annotations

import ast
import math
import operator
import re
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, Field

from agents.contacts import DEFAULT_CONTACTS_FILE, carregar_contatos
from agents.validation import RespostaGerada
from processing.retrieval import RetrievedPassage

Area = Literal["comercial", "produto", "suporte", "privacidade-legal", "geral"]


class BuscarDocumentos(BaseModel):
    """Busca trechos da documentação do Nexus_IA. Use uma consulta curta e específica.
    Os trechos encontrados ganham um número [Documento N] para citar na resposta."""

    consulta: str = Field(description="O que procurar, em português.", min_length=2, max_length=300)
    area: Area | None = Field(
        default=None,
        description=(
            "Restringe a busca a uma área: comercial (planos, preços), produto "
            "(funcionalidades, limites), suporte (uso, acesso, prazos), privacidade-legal "
            "(dados pessoais, termos). Omita se não tiver certeza."
        ),
    )


class Calcular(BaseModel):
    """Faz uma conta com números que aparecem nos documentos (somas, diferenças, totais,
    descontos). Use só os números dos trechos, mais as constantes 1, 12 (meses do ano) e
    100, que não precisam estar nos trechos. Aceita + - * / ** ( ) e porcentagem (10%)."""

    expressao: str = Field(
        description="Expressão aritmética, ex.: 79.90 * 12 * (1 - 10%).", max_length=200
    )


class ConsultarContato(BaseModel):
    """Contato da área responsável, para encaminhar o usuário."""

    area: Area = Field(description="Área do assunto.")


class Responder(RespostaGerada):
    """Resposta final ao usuário. Chame esta ferramenta uma única vez, no fim."""


# --------------------------------------------------------------------- calculadora

_BINARIOS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Pow: operator.pow,
}
_UNARIOS = {ast.UAdd: operator.pos, ast.USub: operator.neg}
_PORCENTAGEM = re.compile(r"(\d+(?:[.,]\d+)?)\s*%")
LIMITE_EXPOENTE = 10
LIMITE_VALOR = 1e12


class ErroCalculo(ValueError):
    """Expressão fora do que a calculadora aceita."""


@dataclass(slots=True)
class Calculo:
    expressao: str
    resultado: float
    # Números literais usados na conta, como aparecem na expressão (porcentagens já em /100).
    operandos: list[str] = field(default_factory=list)


def _numero_decimal(texto: str) -> str:
    """Vírgula decimal brasileira vira ponto ("79,90" -> "79.90"); "1.000,50" -> "1000.50"."""
    if "," in texto:
        texto = texto.replace(".", "").replace(",", ".")
    return texto


def calcular(expressao: str) -> Calculo:
    """Avalia `expressao` só com números e + - * / ** ( ). Nada de nomes, chamadas ou atributos."""
    texto = re.sub(r"\d+(?:\.\d{3})*,\d+|\d+,\d+", lambda m: _numero_decimal(m.group()), expressao)
    texto = _PORCENTAGEM.sub(lambda m: f"({m.group(1)}/100)", texto)
    try:
        arvore = ast.parse(texto, mode="eval")
    except SyntaxError as exc:
        raise ErroCalculo(f"Expressão inválida: {expressao!r}.") from exc
    operandos: list[str] = []

    def avaliar(no: ast.AST) -> float:
        if isinstance(no, ast.Expression):
            return avaliar(no.body)
        if isinstance(no, ast.Constant) and type(no.value) in (int, float):
            operandos.append(ast.get_source_segment(texto, no) or repr(no.value))
            return float(no.value)
        if isinstance(no, ast.BinOp) and type(no.op) in _BINARIOS:
            esquerda, direita = avaliar(no.left), avaliar(no.right)
            if isinstance(no.op, ast.Pow) and abs(direita) > LIMITE_EXPOENTE:
                raise ErroCalculo("Expoente grande demais.")
            if isinstance(no.op, ast.Div) and direita == 0:
                raise ErroCalculo("Divisão por zero.")
            valor = _BINARIOS[type(no.op)](esquerda, direita)
        elif isinstance(no, ast.UnaryOp) and type(no.op) in _UNARIOS:
            valor = _UNARIOS[type(no.op)](avaliar(no.operand))
        else:
            raise ErroCalculo(f"Operação não permitida: {type(no).__name__}.")
        if isinstance(valor, complex) or not math.isfinite(valor) or abs(valor) > LIMITE_VALOR:
            raise ErroCalculo("Resultado fora do intervalo aceito.")
        return valor

    resultado = avaliar(arvore)
    return Calculo(expressao=expressao, resultado=resultado, operandos=operandos)


def formatar_resultado(valor: float) -> str:
    """Duas casas com vírgula, como nos documentos (958.8 -> "958,80"); inteiros sem casas."""
    if float(valor).is_integer():
        return f"{int(valor)}"
    return f"{valor:.2f}".replace(".", ",")


# ------------------------------------------------------------------------- contatos


def consultar_contato(area: str) -> RetrievedPassage | None:
    """Contato da área como um trecho citável, com o arquivo de contatos como fonte."""
    alvo = area.casefold()
    for contato in carregar_contatos():
        if contato.categoria.casefold() == alvo or contato.area.casefold() == alvo:
            texto = (
                f"Área: {contato.area}\nAssuntos: {contato.assuntos}\nContato: {contato.contato}"
            )
            return RetrievedPassage(
                text=texto,
                metadata={
                    "source_file": DEFAULT_CONTACTS_FILE.name,
                    "section_title": "Contatos das áreas",
                    "category": "geral",
                },
                vector_distance=None,
            )
    return None
