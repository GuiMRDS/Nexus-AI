"""LLM-juiz de fidelidade, opcional na avaliação (`scripts/avaliar.py --juiz`).

O prompt fica versionado em `prompts/`; o relatório registra o arquivo e o hash
usados, e o veredito de cada caso é salvo para auditoria. A validação determinística
do agente continua sendo a barreira em produção: o juiz só mede, nunca bloqueia.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

PROMPT_JUIZ = Path(__file__).resolve().parent / "prompts" / "juiz_fidelidade_v1.md"


class Veredito(BaseModel):
    fiel: bool = Field(description="true se toda afirmação da resposta tem respaldo nos trechos.")
    justificativa: str = Field(description="Até duas frases explicando o veredito.")


def versao_prompt(path: Path = PROMPT_JUIZ) -> dict[str, str]:
    conteudo = path.read_bytes()
    return {"arquivo": path.name, "sha256": hashlib.sha256(conteudo).hexdigest()[:12]}


def montar_prompt(
    pergunta: str, resposta: str, trechos: list[str], path: Path = PROMPT_JUIZ
) -> str:
    blocos = "\n\n---\n\n".join(trechos) if trechos else "(nenhum trecho citado)"
    return path.read_text(encoding="utf-8").format(
        pergunta=pergunta, trechos=blocos, resposta=resposta
    )


def criar_juiz(modelo: str):
    """Juiz real via Groq. LangChain é importado aqui pelo mesmo motivo do agente."""
    from langchain_groq import ChatGroq

    from nexus_ai.config import get_groq_api_key

    llm = ChatGroq(model=modelo, api_key=get_groq_api_key(), temperature=0)
    estruturado = llm.with_structured_output(Veredito)

    def julgar(pergunta: str, resposta: str, trechos: list[str]) -> dict[str, Any]:
        veredito = estruturado.invoke(montar_prompt(pergunta, resposta, trechos))
        if not isinstance(veredito, Veredito):
            veredito = Veredito.model_validate(veredito)
        return veredito.model_dump()

    return julgar
