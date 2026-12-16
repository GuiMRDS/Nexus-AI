"""Dados de treino do reranker ajustado (fase 2, item 4; decisões em docs/adr/).

Etapa 1 (`gerar`): um LLM lê cada seção dos documentos indexáveis e escreve perguntas
sintéticas com a resposta curta copiada literalmente do texto. O gerador nunca vê o
conjunto de avaliação; perguntas quase idênticas a ele (cosseno >= 0,85) são
descartadas para não vazar. As etapas seguintes (positivo no chunking adotado,
negativos difíceis, divisão por trecho) ficam em `montar_pares`.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from processing.lexical import normalizar

PROJECT_ROOT = Path(__file__).resolve().parents[2]
PASTA = PROJECT_ROOT / "data" / "treino_reranker"
PROMPT_GERADOR = Path(__file__).resolve().parent / "prompts" / "gerar_perguntas_v1.md"
LIMIAR_VAZAMENTO = 0.85
# Unidade de geração: a seção inteira (até 2000 caracteres), independente do chunking.
MAX_CHARS_SECAO = 2000


class PerguntaGerada(BaseModel):
    pergunta: str = Field(description="Pergunta que um usuário faria.")
    resposta_curta: str = Field(description="Trecho literal do texto que responde à pergunta.")


class PerguntasGeradas(BaseModel):
    perguntas: list[PerguntaGerada] = Field(default_factory=list)


@dataclass(slots=True)
class Secao:
    id: str
    arquivo: str
    secao: str | None
    texto: str


@dataclass(slots=True)
class PerguntaSintetica:
    id: str
    secao_id: str
    arquivo: str
    secao: str | None
    pergunta: str
    resposta_curta: str


def secoes(documentos: Path) -> list[Secao]:
    """Seções dos arquivos indexáveis, com o mesmo pipeline de extração e limpeza."""
    from processing.pipeline import processar_documento
    from processing.store.indexing import arquivos_indexaveis

    resultado = []
    for path in arquivos_indexaveis(documentos):
        chunks = processar_documento(
            path, enable_ocr=False, max_chars=MAX_CHARS_SECAO, overlap_chars=0
        )
        for n, chunk in enumerate(chunks):
            secao = chunk.metadata.get("section_title") or None
            chave = f"{path.name}|{n}|{chunk.text}"
            resultado.append(
                Secao(
                    id=hashlib.sha256(chave.encode("utf-8")).hexdigest()[:12],
                    arquivo=path.name,
                    secao=secao,
                    texto=chunk.text,
                )
            )
    return resultado


def versao_prompt(path: Path = PROMPT_GERADOR) -> dict[str, str]:
    return {"arquivo": path.name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()[:12]}


def montar_prompt(secao: Secao, quantidade: int = 5, path: Path = PROMPT_GERADOR) -> str:
    return path.read_text(encoding="utf-8").format(
        quantidade=quantidade, arquivo=secao.arquivo, secao=secao.secao or "—", texto=secao.texto
    )


def literal(resposta: str, texto: str) -> bool:
    """A resposta curta aparece no texto (sem caixa, acento nem pontuação)?"""
    alvo = normalizar(resposta)
    return bool(alvo) and alvo in normalizar(texto)


def filtrar(
    brutas: Iterable[tuple[Secao, PerguntaGerada]],
    perguntas_avaliacao: list[str],
    similaridade: Callable[[list[str], list[str]], list[list[float]]],
    limiar: float = LIMIAR_VAZAMENTO,
) -> tuple[list[PerguntaSintetica], dict[str, Any]]:
    """Aplica os filtros e devolve as perguntas aceitas e a contagem de cada descarte.

    `similaridade(a, b)` devolve a matriz de cosseno entre as listas `a` e `b`.
    """
    contagem = {"geradas": 0, "sem_resposta_literal": 0, "duplicadas": 0, "vazamento": 0}
    candidatas: list[tuple[Secao, PerguntaGerada]] = []
    vistas: set[str] = set()
    for secao, gerada in brutas:
        contagem["geradas"] += 1
        if not literal(gerada.resposta_curta, secao.texto):
            contagem["sem_resposta_literal"] += 1
            continue
        chave = normalizar(gerada.pergunta)
        if chave in vistas:
            contagem["duplicadas"] += 1
            continue
        vistas.add(chave)
        candidatas.append((secao, gerada))

    descartadas: list[dict[str, Any]] = []
    aceitas: list[PerguntaSintetica] = []
    matriz = (
        similaridade([g.pergunta for _, g in candidatas], perguntas_avaliacao)
        if candidatas and perguntas_avaliacao
        else [[] for _ in candidatas]
    )
    for (secao, gerada), linha in zip(candidatas, matriz, strict=True):
        maior = max(linha, default=0.0)
        if maior >= limiar:
            contagem["vazamento"] += 1
            descartadas.append(
                {
                    "pergunta": gerada.pergunta,
                    "parecida_com": perguntas_avaliacao[linha.index(maior)],
                    "cosseno": round(maior, 3),
                }
            )
            continue
        aceitas.append(
            PerguntaSintetica(
                id=f"sin-{len(aceitas) + 1:04d}",
                secao_id=secao.id,
                arquivo=secao.arquivo,
                secao=secao.secao,
                pergunta=gerada.pergunta.strip(),
                resposta_curta=gerada.resposta_curta.strip(),
            )
        )
    contagem["aceitas"] = len(aceitas)
    contagem["exemplos_vazamento"] = descartadas
    return aceitas, contagem


def ler_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(linha) for linha in path.read_text(encoding="utf-8").splitlines() if linha]


def gravar_jsonl(path: Path, itens: Iterable[Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    linhas = [
        json.dumps(asdict(i) if hasattr(i, "__dataclass_fields__") else i, ensure_ascii=False)
        for i in itens
    ]
    path.write_text("\n".join(linhas) + ("\n" if linhas else ""), encoding="utf-8")
