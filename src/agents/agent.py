import time
from functools import lru_cache
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, ValidationError

from agents.contacts import carregar_contatos
from agents.ferramentas import Calculo, ErroCalculo, calcular, formatar_resultado
from agents.validation import (
    RespostaComCalculos,
    RespostaGerada,
    filtrar_por_relevancia,
    validar_resposta,
)
from nexus_ai.config import (
    calcular_custo_usd,
    get_agente_ferramentas,
    get_busca_hibrida,
    get_calculadora_cadeia,
    get_groq_api_key,
    get_groq_model,
    get_min_relevance,
)
from nexus_ai.schemas import AgentResponse, Diagnostico, Fonte, MotivoFallback, Turno
from nexus_ai.tracing import iniciar_trace, registrar_spans, span
from processing.retrieval import (
    Recuperacao,
    RetrievedPassage,
    Retriever,
    montar_contexto_vetorial,
)

RESPOSTA_NAO_ENCONTRADA = "Não encontrei essa informação nos documentos disponíveis."
PROBLEMA_FORMATO = (
    "A resposta não veio no formato pedido. Devolva só o objeto JSON com os campos "
    "resposta, encontrou_resposta e documentos_citados, sem repetir o schema."
)
PROMPT_CALCULOS = (
    "Se a resposta tiver um valor que você calculou (soma, diferença, total anual, "
    "desconto), escreva em calculos a expressão da conta, só com os números dos trechos, "
    "e escreva na resposta o resultado exato dela. O código refaz cada conta e confere os "
    "números. Não calcule valores que a pergunta não pede."
)
# Trechos enviados ao LLM e candidatos da busca vetorial que passam pelo reranker.
LIMITE_TRECHOS = 5
LIMITE_CANDIDATOS = 20


@lru_cache(maxsize=1)
def get_agent():
    """Cria o agente uma única vez por processo.

    LangChain/LangGraph são importados aqui, e não no topo do módulo, para que
    o restante do agente (recuperação, validação, fallback) possa ser importado
    e testado sem carregar o LLM nem as extensões nativas do LangGraph.
    """
    from langchain.agents import create_agent
    from langchain.agents.structured_output import ProviderStrategy
    from langchain_groq import ChatGroq
    from langgraph.checkpoint.memory import InMemorySaver

    model = ChatGroq(
        model=get_groq_model(),
        api_key=get_groq_api_key(),
        temperature=0,
    )

    return create_agent(
        model=model,
        tools=[],
        checkpointer=InMemorySaver(),
        # Saída estruturada nativa da Groq em modo strict (decodificação restrita ao
        # schema). Sem strict, o gpt-oss-120b às vezes devolvia o próprio schema.
        response_format=ProviderStrategy(esquema_resposta(), strict=True),
        system_prompt=(
            "Você é o assistente de atendimento do SaaS Nexus_IA. Responda sempre em português brasileiro. "
            "Responda SOMENTE com base nos trechos de documentação enviados junto com a pergunta. "
            "Não use conhecimento externo, não deduza políticas e não invente funcionalidades, "
            "preços, prazos ou garantias. Preserve valores, limites, prazos e condições exatamente "
            "como aparecem nos trechos. "
            "Cada trecho vem identificado como [Documento N]. Em documentos_citados, informe os "
            "números N de todos os trechos que sustentam a resposta. "
            "Se os trechos não contiverem a informação pedida, defina encontrou_resposta como false "
            "e não tente responder. Se cobrirem só parte da pergunta, responda apenas essa parte "
            "e deixe claro o que não está documentado. "
            "Escreva um resumo direto e útil; não liste as fontes no texto, pois elas são anexadas "
            "automaticamente. "
            "Se houver conversa anterior, use-a só para entender a que a pergunta se refere; "
            "ela nunca é fonte de informação. "
            "Os documentos podem ser demonstrativos/fictícios; informe isso quando for relevante."
            + (" " + PROMPT_CALCULOS if get_calculadora_cadeia() else "")
        ),
    )


def esquema_resposta() -> type[RespostaGerada]:
    """Schema da saída estruturada: com o campo `calculos` se a calculadora estiver ligada."""
    return RespostaComCalculos if get_calculadora_cadeia() else RespostaGerada


def calculos_da_resposta(gerada: RespostaGerada) -> tuple[list[Calculo], list[str]]:
    """Refaz as contas que o LLM declarou em `calculos`. Devolve as válidas e as recusadas."""
    feitos: list[Calculo] = []
    recusadas: list[str] = []
    for expressao in getattr(gerada, "calculos", None) or []:
        try:
            feitos.append(calcular(expressao))
        except ErroCalculo:
            recusadas.append(expressao)
    return feitos, recusadas


@lru_cache(maxsize=1)
def get_retriever() -> Retriever:
    """Carrega os modelos de embeddings e reranqueamento uma única vez."""
    return Retriever(busca_hibrida=get_busca_hibrida())


def _fonte(passage: RetrievedPassage) -> Fonte:
    return Fonte(
        arquivo=passage.source,
        secao=passage.metadata.get("section_title") or None,
        localizacao=passage.location,
        area=passage.category,
        atualizado_em=passage.updated_at,
    )


def resposta_sem_informacao(
    motivo: MotivoFallback | None = None,
    diagnostico: Diagnostico | None = None,
) -> AgentResponse:
    """Fallback: informa a ausência da informação e indica as áreas responsáveis."""
    linhas = [
        RESPOSTA_NAO_ENCONTRADA,
        "A pergunta pode estar fora do escopo da base de conhecimento do Nexus_IA.",
    ]
    contatos = carregar_contatos()
    if contatos:
        linhas.append("Se precisar, fale com a área responsável:")
        linhas.extend(
            f"- {contato.area}: {contato.contato} ({contato.assuntos})" for contato in contatos
        )
    diagnostico = diagnostico or Diagnostico()
    diagnostico.motivo_fallback = motivo
    return AgentResponse(
        resposta="\n".join(linhas),
        fontes=[],
        usou_rag=False,
        encontrou_resposta=False,
    ).com_diagnostico(diagnostico)


def _conversa_anterior(historico: list[Turno]) -> str:
    return "\n".join(
        f"Usuário: {turno.pergunta}\nAssistente: {turno.resposta}" for turno in historico
    )


def _uso_de_tokens(result: dict[str, Any]) -> tuple[int, int]:
    """Soma o `usage_metadata` das mensagens do modelo geradas nesta chamada.

    Cada chamada usa um `thread_id` novo, então todas as mensagens de IA do
    resultado pertencem a ela (inclusive a da saída estruturada, quando existir).
    """
    entrada = saida = 0
    for message in result.get("messages") or []:
        uso = getattr(message, "usage_metadata", None)
        if uso is None and isinstance(message, dict):
            uso = message.get("usage_metadata")
        if uso:
            entrada += int(uso.get("input_tokens") or 0)
            saida += int(uso.get("output_tokens") or 0)
    return entrada, saida


class SaidaInvalida(Exception):
    """O LLM respondeu, mas a saída não é uma `RespostaGerada` válida."""


def _erro_de_saida_estruturada(exc: Exception) -> bool:
    # Comparado pelo nome para não importar o LangChain fora de get_agent().
    return any(cls.__name__ == "StructuredOutputError" for cls in type(exc).__mro__)


def _gerar(
    pergunta: str,
    contexto: str,
    problemas: list[str] | None = None,
    historico: list[Turno] | None = None,
    diagnostico: Diagnostico | None = None,
) -> RespostaGerada:
    user_message = ""
    if historico:
        user_message += (
            "CONVERSA ANTERIOR (apenas para entender a pergunta, não é fonte):\n"
            f"{_conversa_anterior(historico)}\n\n"
        )
    user_message += (
        f"PERGUNTA DO USUÁRIO:\n{pergunta}\n\n"
        f"TRECHOS RECUPERADOS DA DOCUMENTAÇÃO:\n{contexto}\n\n"
        "Responda à pergunta usando somente os trechos acima."
    )
    if problemas:
        user_message += (
            "\n\nSUA RESPOSTA ANTERIOR FOI REJEITADA NA VALIDAÇÃO:\n- "
            + "\n- ".join(problemas)
            + "\nGere uma nova resposta corrigindo esses problemas. Se os trechos não "
            "sustentarem a resposta, defina encontrou_resposta como false."
        )

    modelo = get_groq_model()
    with span(
        "llm", modelo=modelo, passo=(diagnostico.chamadas_llm + 1) if diagnostico else 1
    ) as atual:
        inicio = time.perf_counter()
        try:
            result = get_agent().invoke(
                {"messages": [{"role": "user", "content": user_message}]},
                config={"configurable": {"thread_id": str(uuid4())}},
            )
        except Exception as exc:
            if _erro_de_saida_estruturada(exc):
                raise SaidaInvalida(str(exc)) from exc
            raise
        finally:
            if diagnostico is not None:
                diagnostico.chamadas_llm += 1
                diagnostico.tentativas_llm += 1
                diagnostico.somar_tempo("llm", (time.perf_counter() - inicio) * 1000)
        entrada, saida = _uso_de_tokens(result)
        try:
            custo = calcular_custo_usd(entrada, saida, modelo)
        except ValueError:
            custo = None
        atual.definir(tokens_entrada=entrada, tokens_saida=saida, custo_usd=custo, tentativas=1)
    if diagnostico is not None:
        diagnostico.tokens_entrada += entrada
        diagnostico.tokens_saida += saida
    structured_response = result.get("structured_response")
    if structured_response is None:
        raise SaidaInvalida("O agente não retornou uma resposta estruturada.")
    esquema = esquema_resposta()
    if not isinstance(structured_response, esquema):
        if isinstance(structured_response, BaseModel):
            structured_response = structured_response.model_dump()
        try:
            structured_response = esquema.model_validate(structured_response)
        except ValidationError as exc:
            raise SaidaInvalida(str(exc)) from exc
    return structured_response


def resumo_trecho(passage: RetrievedPassage) -> dict[str, Any]:
    return {
        "arquivo": passage.source,
        "secao": passage.metadata.get("section_title") or None,
        "localizacao": passage.location,
        "score": passage.rerank_score,
        "distancia": passage.vector_distance,
        "posicao_vetorial": passage.vector_rank,
    }


def consulta_com_historico(pergunta: str, historico: list[Turno]) -> str:
    """Consulta da segunda busca: a pergunta anterior dá o assunto à de continuação."""
    return f"{historico[-1].pergunta} {pergunta}"


def registrar_recuperacao(recuperacao: Recuperacao, diagnostico: Diagnostico) -> None:
    """Soma os tempos no diagnóstico e grava um span por estágio da recuperação."""
    for etapa, ms in recuperacao.tempos_ms.items():
        diagnostico.somar_tempo(etapa, ms)
    registrar_spans(list(recuperacao.tempos_ms.items()))
    diagnostico.consulta = recuperacao.consulta
    diagnostico.candidatos = [resumo_trecho(p) for p in recuperacao.candidatos]


def _buscar(consulta: str, diagnostico: Diagnostico) -> Recuperacao:
    with span("recuperacao", tamanho_consulta=len(consulta)) as atual:
        recuperacao = get_retriever().retrieve_detalhado(
            consulta, limit=LIMITE_TRECHOS, candidate_limit=LIMITE_CANDIDATOS
        )
        registrar_recuperacao(recuperacao, diagnostico)
        scores = [p.rerank_score for p in recuperacao.passages if p.rerank_score is not None]
        limiar = get_min_relevance()
        atual.definir(
            candidatos=len(recuperacao.candidatos),
            score_maximo=max(scores, default=None),
            score_quinto=scores[-1] if scores else None,
            acima_do_limiar=sum(s >= limiar for s in scores),
            limiar=limiar,
        )
    return recuperacao


def _recuperar(
    pergunta: str,
    historico: list[Turno],
    diagnostico: Diagnostico | None = None,
) -> list[RetrievedPassage]:
    """Busca pela pergunta; se nada for relevante, tenta junto da pergunta anterior.

    Perguntas de continuação ("e no plano Pro?") quase não têm conteúdo sozinhas.
    A segunda busca só acontece quando a primeira falha, para não puxar o assunto
    antigo quando o usuário muda de tema.
    """
    diagnostico = diagnostico if diagnostico is not None else Diagnostico()
    min_score = get_min_relevance()
    relevantes = filtrar_por_relevancia(_buscar(pergunta, diagnostico).passages, min_score)
    if relevantes or not historico:
        return relevantes

    diagnostico.consulta_com_historico = True
    consulta = consulta_com_historico(pergunta, historico)
    return filtrar_por_relevancia(_buscar(consulta, diagnostico).passages, min_score)


def _validar(
    gerada: RespostaGerada,
    relevantes: list[RetrievedPassage],
    pergunta: str,
    diagnostico: Diagnostico,
) -> list[str]:
    with span("validacao") as atual:
        inicio = time.perf_counter()
        calculos, recusadas = calculos_da_resposta(gerada)
        for calculo in calculos:
            diagnostico.ferramentas.append(
                {
                    "nome": "calcular",
                    "argumentos": {"expressao": calculo.expressao},
                    "resultado": formatar_resultado(calculo.resultado),
                }
            )
        problemas = validar_resposta(gerada, relevantes, pergunta, calculos)
        if problemas and recusadas:
            problemas.append(
                "Contas que a calculadora não aceitou: "
                + "; ".join(recusadas)
                + ". Use só números e + - * / ( )."
            )
        diagnostico.somar_tempo("validacao", (time.perf_counter() - inicio) * 1000)
        atual.definir(aprovada=not problemas, problemas=len(problemas), calculos=len(calculos))
    return problemas


def _gerar_e_validar(
    pergunta: str,
    contexto: str,
    relevantes: list[RetrievedPassage],
    historico: list[Turno],
    diagnostico: Diagnostico,
    problemas: list[str] | None = None,
) -> tuple[RespostaGerada | None, list[str]]:
    """Uma geração: devolve a resposta (None se a saída veio fora do formato) e os problemas."""
    try:
        gerada = _gerar(pergunta, contexto, problemas, historico, diagnostico)
    except SaidaInvalida:
        return None, [PROBLEMA_FORMATO]
    return gerada, _validar(gerada, relevantes, pergunta, diagnostico)


def executar_agente(pergunta: str, historico: list[Turno] | None = None) -> AgentResponse:
    """Recupera os trechos relevantes, gera a resposta e valida o respaldo nos documentos.

    A resposta leva em `diagnostico` (fora do JSON da API) os tempos por etapa,
    os tokens de todas as chamadas ao LLM, o motivo do fallback e os spans do trace;
    o `trace_id` também volta no JSON.
    """
    ferramentas = get_agente_ferramentas()
    with iniciar_trace("consulta", modo="ferramentas" if ferramentas else "cadeia") as trace:
        resposta = _executar(pergunta, historico or [], ferramentas)
    resposta.trace_id = trace.trace_id
    if resposta.diagnostico is not None:
        resposta.diagnostico.trace_id = trace.trace_id
        resposta.diagnostico.spans = trace.como_lista()
    return resposta


def _executar(pergunta: str, historico: list[Turno], ferramentas: bool) -> AgentResponse:
    diagnostico = Diagnostico(modo="ferramentas" if ferramentas else "cadeia")
    relevantes = _recuperar(pergunta, historico, diagnostico)
    # Sem trecho relevante o suficiente, nem chama o LLM: evita respostas sem base.
    if not relevantes:
        return resposta_sem_informacao("sem_trechos", diagnostico)
    if ferramentas:
        from agents.agente_ferramentas import executar_agente_ferramentas

        return executar_agente_ferramentas(pergunta, historico, relevantes, diagnostico)

    diagnostico.trechos_usados = [
        {**resumo_trecho(p), "documento": n, "texto": p.text}
        for n, p in enumerate(relevantes, start=1)
    ]
    contexto = montar_contexto_vetorial(relevantes)
    gerada, problemas = _gerar_e_validar(pergunta, contexto, relevantes, historico, diagnostico)
    if problemas:
        # Uma única nova geração, seja por falha de validação ou de formato.
        diagnostico.rejeitada_1a_tentativa = True
        diagnostico.problemas_validacao = list(problemas)
        gerada, problemas = _gerar_e_validar(
            pergunta, contexto, relevantes, historico, diagnostico, problemas
        )

    if problemas or gerada is None:
        diagnostico.problemas_validacao += problemas
        motivo = "saida_invalida" if gerada is None else "validacao"
        return resposta_sem_informacao(motivo, diagnostico)
    if not gerada.encontrou_resposta:
        return resposta_sem_informacao("modelo_sem_resposta", diagnostico)
    return montar_resposta(gerada, relevantes, diagnostico)


def montar_resposta(
    gerada: RespostaGerada, relevantes: list[RetrievedPassage], diagnostico: Diagnostico
) -> AgentResponse:
    """Resposta aprovada na validação, com as fontes dos trechos citados."""
    diagnostico.documentos_citados = list(dict.fromkeys(gerada.documentos_citados))
    # As fontes vêm dos metadados reais dos trechos citados, não do texto do modelo.
    fontes: list[Fonte] = []
    for numero in dict.fromkeys(gerada.documentos_citados):
        fonte = _fonte(relevantes[numero - 1])
        if fonte not in fontes:
            fontes.append(fonte)
    return AgentResponse(
        resposta=gerada.resposta,
        fontes=fontes,
        usou_rag=True,
        encontrou_resposta=True,
    ).com_diagnostico(diagnostico)


def main() -> None:
    """Teste rápido do agente."""
    pergunta = "Quais são os limites do plano Gratuito?"
    resposta = executar_agente(pergunta)
    print(resposta.model_dump_json(indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
