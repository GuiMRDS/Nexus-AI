import logging
import os
import sqlite3
import threading
import time
from contextlib import asynccontextmanager
from functools import lru_cache
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from agents.formatting import formatar_resposta
from nexus_ai import __version__
from nexus_ai.config import (
    calcular_custo_usd,
    get_documents_bucket,
    get_groq_model,
    get_orcamento_diario_usd,
    get_sync_interval_minutes,
)
from nexus_ai.logs import configurar_logs, interacao_atual
from nexus_ai.monitoring import MonitoringStore
from nexus_ai.schemas import AgentResponse, AskRequest, FeedbackRequest, Turno

logger = logging.getLogger("nexus_ai")
configurar_logs()

WEB_DIR = Path(__file__).resolve().parent / "web"
DOCUMENTS_DIR = Path(os.getenv("NEXUS_DOCUMENTS_DIR", "data/documents"))


def _sincronizar_periodicamente(intervalo_min: float, parar: threading.Event) -> None:
    """Mantém o índice em dia usando o mesmo VectorStore que atende as perguntas."""
    from agents.agent import get_retriever
    from processing.store.sync import sync_directory

    while not parar.is_set():
        try:
            origem = get_documents_bucket()
            if origem:
                from nexus_ai.oci_cloud import baixar_documentos

                bucket, prefixo = origem
                baixados = baixar_documentos(bucket, DOCUMENTS_DIR, prefixo)
                if baixados["baixados"] or baixados["removidos"]:
                    logger.info("Documentos do Object Storage: %s", baixados)
            resumo = sync_directory(DOCUMENTS_DIR, vector_store=get_retriever().vector_store)
            mudancas = len(resumo["added"]) + len(resumo["updated"]) + len(resumo["removed"])
            if mudancas or resumo["errors"]:
                logger.info("Sincronização de documentos: %s", resumo)
        except Exception:
            logger.exception("Falha na sincronização periódica de documentos.")
        parar.wait(intervalo_min * 60)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    intervalo = get_sync_interval_minutes()
    parar = threading.Event()
    if intervalo > 0:
        threading.Thread(
            target=_sincronizar_periodicamente,
            args=(intervalo, parar),
            name="nexus-sync",
            daemon=True,
        ).start()
    yield
    parar.set()


app = FastAPI(
    title="Nexus_IA API",
    description=(
        "API do assistente Nexus_IA. Consulta a documentação local do produto "
        "para responder perguntas sobre planos, funcionalidades, suporte e políticas."
    ),
    version=__version__,
    lifespan=lifespan,
)
app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")


@lru_cache(maxsize=1)
def get_monitoring() -> MonitoringStore:
    return MonitoringStore()


def executar_agente(pergunta: str, historico: list[Turno] | None = None) -> AgentResponse:
    """Carrega o agente sob demanda para permitir testar a API sem inicializá-lo."""
    from agents.agent import executar_agente as executar

    return executar(pergunta, historico)


def _orcamento_esgotado() -> bool:
    """True se o gasto do dia (UTC) já alcançou NEXUS_ORCAMENTO_DIARIO_USD.

    O teto é conferido antes de cada pergunta, sem reservar valor: a consulta que
    cruza o teto termina normalmente, e só as seguintes são bloqueadas. Consultas
    sem preço conhecido não entram na soma. Valor inválido na variável é erro de
    configuração (503); falha ao ler o monitoramento não bloqueia a pergunta.
    """
    orcamento = get_orcamento_diario_usd()
    if orcamento is None:
        return False
    try:
        return get_monitoring().custo_do_dia() >= orcamento
    except sqlite3.Error:
        logger.exception("Não foi possível consultar o gasto do dia; orçamento ignorado.")
        return False


def _resposta_orcamento_esgotado() -> AgentResponse:
    from agents.agent import resposta_sem_informacao

    return resposta_sem_informacao("orcamento")


def _telemetria(response: AgentResponse | None, modelo: str) -> dict:
    """Tokens, chamadas ao LLM, custo e motivo do fallback a partir do diagnóstico."""
    diagnostico = response.diagnostico if response else None
    if diagnostico is None:
        return {}
    try:
        custo = calcular_custo_usd(diagnostico.tokens_entrada, diagnostico.tokens_saida, modelo)
    except ValueError:
        # Preço inválido no ambiente: a interação é gravada com custo desconhecido.
        logger.exception("Não foi possível calcular o custo da consulta.")
        custo = None
    return {
        "tokens_entrada": diagnostico.tokens_entrada,
        "tokens_saida": diagnostico.tokens_saida,
        "chamadas_llm": diagnostico.chamadas_llm,
        "custo_usd": custo,
        "motivo_fallback": diagnostico.motivo_fallback,
        "trace_id": diagnostico.trace_id,
        "trace": {
            "modo": diagnostico.modo,
            "tentativas_llm": diagnostico.tentativas_llm,
            "spans": diagnostico.spans,
            "ferramentas": diagnostico.ferramentas,
        },
    }


def _registrar(pergunta: str, response: AgentResponse | None, inicio: float, **extra) -> str | None:
    """Registra a interação sem nunca derrubar a resposta ao usuário."""
    try:
        modelo = get_groq_model()
        return get_monitoring().registrar_interacao(
            pergunta,
            response,
            round((time.perf_counter() - inicio) * 1000),
            modelo=modelo,
            **_telemetria(response, modelo),
            **extra,
        )
    except Exception:
        logger.exception("Não foi possível registrar a interação.")
        return None


def _logar_consulta(
    payload: AskRequest, response: AgentResponse, interacao_id: str | None, inicio: float
) -> None:
    """Uma linha JSON por consulta; a pergunta não vai para o log, só o tamanho dela."""
    diagnostico = response.diagnostico
    token = interacao_atual.set(interacao_id)
    try:
        logger.info(
            "consulta concluída",
            extra={
                "evento": "consulta",
                "trace_id": response.trace_id,
                "canal": payload.canal,
                "tamanho_pergunta": len(payload.pergunta),
                "turnos_historico": len(payload.historico),
                "encontrou_resposta": response.encontrou_resposta,
                "latencia_ms": round((time.perf_counter() - inicio) * 1000),
                "modo": diagnostico.modo if diagnostico else None,
                "motivo_fallback": diagnostico.motivo_fallback if diagnostico else None,
                "chamadas_llm": diagnostico.chamadas_llm if diagnostico else None,
                "tentativas_llm": diagnostico.tentativas_llm if diagnostico else None,
                "tokens_entrada": diagnostico.tokens_entrada if diagnostico else None,
                "tokens_saida": diagnostico.tokens_saida if diagnostico else None,
                "ferramentas": [f["nome"] for f in diagnostico.ferramentas]
                if diagnostico
                else None,
            },
        )
    finally:
        interacao_atual.reset(token)


@app.get("/", include_in_schema=False)
def interface() -> FileResponse:
    """Chat web do assistente."""
    return FileResponse(WEB_DIR / "index.html")


@app.get("/trace", include_in_schema=False)
def pagina_trace() -> FileResponse:
    """Painel: trace de uma interação (/trace?id=<interacao_id>)."""
    return FileResponse(WEB_DIR / "trace.html")


@app.get("/health", tags=["Sistema"])
def health() -> dict[str, str]:
    """Verifica se a API está no ar sem chamar o provedor de IA."""
    return {"status": "ok", "service": "nexus-ai", "version": __version__}


@app.post(
    "/api/v1/perguntar",
    response_model=AgentResponse,
    tags=["Assistente"],
    summary="Enviar uma pergunta ao Nexus_IA",
)
def perguntar(payload: AskRequest) -> AgentResponse:
    """Executa o agente e devolve uma resposta JSON validada, formatada para o canal."""
    inicio = time.perf_counter()
    try:
        if _orcamento_esgotado():
            response = _resposta_orcamento_esgotado()
        else:
            response = executar_agente(payload.pergunta, payload.historico)
    except ValueError as exc:
        _registrar(payload.pergunta, None, inicio, canal=payload.canal, erro="configuracao")
        # Erros de configuração, como ausência de chave, são reportados sem
        # devolver detalhes internos da aplicação ao consumidor da API.
        raise HTTPException(
            status_code=503,
            detail="O serviço de IA não está configurado corretamente.",
        ) from exc
    except Exception as exc:
        _registrar(payload.pergunta, None, inicio, canal=payload.canal, erro=type(exc).__name__)
        raise HTTPException(
            status_code=502,
            detail="Não foi possível obter uma resposta do serviço de IA.",
        ) from exc

    interacao_id = _registrar(payload.pergunta, response, inicio, canal=payload.canal)
    _logar_consulta(payload, response, interacao_id, inicio)
    return response.model_copy(
        update={
            "resposta_formatada": formatar_resposta(response, payload.canal),
            "interacao_id": interacao_id,
        }
    )


@app.post(
    "/api/v1/feedback",
    status_code=204,
    tags=["Assistente"],
    summary="Avaliar uma resposta (positivo/negativo)",
)
def feedback(payload: FeedbackRequest) -> Response:
    """Grava a avaliação do colaborador. Enviar de novo substitui a anterior."""
    if not get_monitoring().registrar_feedback(
        payload.interacao_id, payload.avaliacao, payload.motivo
    ):
        raise HTTPException(status_code=404, detail="Interação não encontrada.")
    return Response(status_code=204)


@app.get("/api/v1/metricas", tags=["Manutenção"], summary="Indicadores de qualidade")
def metricas(dias: int = Query(default=30, ge=1, le=365)) -> dict:
    """Perguntas sem resposta, feedback negativo e tempo de resposta do período."""
    return get_monitoring().metricas(dias=dias)


@app.get(
    "/api/v1/interacoes/{interacao_id}/trace",
    tags=["Manutenção"],
    summary="Trace de uma interação",
)
def trace_interacao(interacao_id: str) -> dict:
    """Estágios, tempos, tokens e ferramentas usadas numa interação registrada."""
    dados = get_monitoring().obter_trace(interacao_id)
    if dados is None:
        raise HTTPException(status_code=404, detail="Interação não encontrada.")
    return dados


@app.get("/api/v1/curadoria", tags=["Manutenção"], summary="Pendências de curadoria")
def curadoria() -> dict:
    """Documentos com revisão vencida, em rascunho ou alterados depois da revisão."""
    from maintenance.curadoria import relatorio_curadoria

    return relatorio_curadoria(DOCUMENTS_DIR)
