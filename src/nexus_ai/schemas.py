from typing import Any, Literal

from pydantic import BaseModel, Field, PrivateAttr, field_validator

Canal = Literal["chat", "email", "texto"]


class Fonte(BaseModel):
    """Referência a um trecho de documento que sustenta a resposta."""

    arquivo: str = Field(description="Nome do arquivo de origem.")
    secao: str | None = Field(default=None, description="Seção do documento.")
    localizacao: str | None = Field(
        default=None,
        description="Página, slide ou linhas do trecho, quando aplicável.",
    )
    area: str | None = Field(default=None, description="Área/categoria do documento.")
    atualizado_em: str | None = Field(
        default=None,
        description="Data (AAAA-MM-DD) da última atualização do arquivo.",
    )


MotivoFallback = Literal[
    "sem_trechos",
    "modelo_sem_resposta",
    "validacao",
    "saida_invalida",
    "orcamento",
    # Limites do agente com ferramentas.
    "limite_passos",
    "tempo_esgotado",
    "orcamento_tokens",
]


class Diagnostico(BaseModel):
    """Telemetria interna de uma execução do agente.

    Não faz parte da resposta pública da API: viaja em `AgentResponse.diagnostico`
    (atributo privado, fora do JSON e do OpenAPI) para o monitoramento e a avaliação.
    """

    modo: Literal["cadeia", "ferramentas"] = "cadeia"
    consulta: str | None = None
    consulta_com_historico: bool = False
    # Todos os candidatos da busca vetorial, já na ordem do reranker:
    # {arquivo, secao, localizacao, score, distancia, posicao_vetorial}.
    candidatos: list[dict[str, Any]] = Field(default_factory=list)
    # Trechos acima do limiar enviados ao LLM, numerados como [Documento N].
    trechos_usados: list[dict[str, Any]] = Field(default_factory=list)
    tempos_ms: dict[str, float] = Field(default_factory=dict)
    chamadas_llm: int = 0
    # Requisições à Groq, contando as novas tentativas após 429/5xx/timeout.
    tentativas_llm: int = 0
    tokens_entrada: int = 0
    tokens_saida: int = 0
    documentos_citados: list[int] = Field(default_factory=list)
    rejeitada_1a_tentativa: bool = False
    problemas_validacao: list[str] = Field(default_factory=list)
    motivo_fallback: MotivoFallback | None = None
    # Agente com ferramentas: {nome, argumentos, ms, resultado} de cada chamada.
    ferramentas: list[dict[str, Any]] = Field(default_factory=list)
    trace_id: str | None = None
    # Spans do trace (nexus_ai.tracing): {id, nome, pai, inicio_ms, duracao_ms, atributos}.
    spans: list[dict[str, Any]] = Field(default_factory=list)

    def somar_tempo(self, etapa: str, ms: float) -> None:
        self.tempos_ms[etapa] = round(self.tempos_ms.get(etapa, 0.0) + ms, 2)


class AgentResponse(BaseModel):
    """Formato padronizado de resposta do agente."""

    resposta: str = Field(description="Resposta em linguagem natural para o usuário.")
    fontes: list[Fonte] = Field(
        default_factory=list,
        description="Referências efetivamente usadas para elaborar a resposta.",
    )
    usou_rag: bool = Field(
        default=False,
        description="Indica se a resposta utilizou recuperação de documentos.",
    )
    encontrou_resposta: bool = Field(
        default=False,
        description="Indica se a documentação disponível cobre a pergunta.",
    )
    resposta_formatada: str = Field(
        default="",
        description="Resposta pronta para exibição no canal solicitado, com as referências.",
    )
    interacao_id: str | None = Field(
        default=None,
        description="Identificador da interação registrada, usado para enviar feedback.",
    )
    trace_id: str | None = Field(
        default=None,
        description="Identificador do trace da consulta (estágios, tempos e ferramentas).",
    )

    _diagnostico: Diagnostico | None = PrivateAttr(default=None)

    @property
    def diagnostico(self) -> Diagnostico | None:
        return self._diagnostico

    def com_diagnostico(self, diagnostico: Diagnostico) -> "AgentResponse":
        self._diagnostico = diagnostico
        return self


# Turnos anteriores enviados ao agente; mais que isso só aumenta o prompt.
MAX_TURNOS_HISTORICO = 3


class Turno(BaseModel):
    """Uma troca anterior da mesma sessão de conversa."""

    pergunta: str = Field(max_length=4000)
    resposta: str = Field(max_length=8000)


class AskRequest(BaseModel):
    """Corpo JSON aceito pelo endpoint de perguntas."""

    pergunta: str = Field(
        min_length=1,
        max_length=4000,
        description="Pergunta enviada ao assistente Nexus_IA.",
        examples=["Quais são os limites do plano Gratuito?"],
    )
    canal: Canal = Field(
        default="chat",
        description="Canal de exibição: chat (Markdown), email ou texto (Teams/Slack sem Markdown).",
    )
    historico: list[Turno] = Field(
        default_factory=list,
        description=(
            "Trocas anteriores da sessão, da mais antiga para a mais recente. "
            f"Só as {MAX_TURNOS_HISTORICO} últimas são usadas."
        ),
    )

    @field_validator("pergunta")
    @classmethod
    def pergunta_nao_pode_ser_vazia(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("A pergunta não pode estar vazia.")
        return value

    @field_validator("historico")
    @classmethod
    def manter_ultimos_turnos(cls, value: list[Turno]) -> list[Turno]:
        return value[-MAX_TURNOS_HISTORICO:]


Avaliacao = Literal["positivo", "negativo"]


class FeedbackRequest(BaseModel):
    """Avaliação do colaborador sobre uma resposta do agente."""

    interacao_id: str = Field(min_length=1, max_length=64)
    avaliacao: Avaliacao
    motivo: str | None = Field(
        default=None,
        max_length=500,
        description="Comentário opcional, geralmente enviado com avaliações negativas.",
    )
