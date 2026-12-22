import io
import json
import logging

import pytest
from fastapi.testclient import TestClient

import nexus_ai.api as api_module
from nexus_ai.api import app
from nexus_ai.logs import FormatadorJSON, interacao_atual, mascarar
from nexus_ai.monitoring import MonitoringStore
from nexus_ai.schemas import AgentResponse, Diagnostico
from nexus_ai.tracing import iniciar_trace, registrar_span, registrar_spans, span, trace_atual

client = TestClient(app)


def test_spans_aninhados_com_atributos_e_duracao():
    with iniciar_trace("consulta", modo="cadeia") as trace:
        with span("recuperacao", candidatos=20) as rec:
            registrar_span("rerank", 12.5, modelo="x")
            rec.definir(score_maximo=4.12345678, custo_usd=0.000817234)
        with span("llm"):
            pass

    nomes = [s["nome"] for s in trace.como_lista()]
    assert nomes == ["consulta", "recuperacao", "rerank", "llm"]
    raiz, recuperacao, rerank, llm = trace.como_lista()
    assert recuperacao["pai"] == raiz["id"] and rerank["pai"] == recuperacao["id"]
    assert llm["pai"] == raiz["id"]
    assert rerank["duracao_ms"] == 12.5
    # Seis casas: o custo de uma consulta fica em décimos de milésimo de dólar.
    assert recuperacao["atributos"] == {
        "candidatos": 20,
        "score_maximo": 4.123457,
        "custo_usd": 0.000817,
    }
    assert all(s["duracao_ms"] is not None for s in trace.como_lista())
    assert trace_atual() is None


def test_sem_trace_os_spans_nao_fazem_nada():
    with span("solto") as atual:
        atual.definir(x=1)
    registrar_span("solto", 1.0)
    assert trace_atual() is None


def test_trace_aninhado_reaproveita_o_externo():
    with iniciar_trace("api") as externo, iniciar_trace("consulta") as interno:
        assert interno is externo
    assert [s["nome"] for s in externo.como_lista()] == ["api", "consulta"]


def test_span_registra_o_erro():
    try:
        with iniciar_trace() as trace, span("llm"):
            raise TimeoutError
    except TimeoutError:
        pass
    assert trace.como_lista()[1]["atributos"]["erro"] == "TimeoutError"


def test_mascarar_remove_chave_e_dados_pessoais(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "segredo-local-123")
    texto = mascarar(
        "chave gsk_abcdefghijklmnop e segredo-local-123, e-mail ana@empresa.com.br, "
        "CPF 123.456.789-09, cartão 4111 1111 1111 1111"
    )
    assert "gsk_" not in texto and "segredo-local" not in texto
    assert "ana@" not in texto and "123.456" not in texto and "4111" not in texto


def _registro(mensagem, **extra):
    registro = logging.makeLogRecord(
        {"name": "nexus_ai", "levelname": "INFO", "levelno": 20, "msg": mensagem, **extra}
    )
    return json.loads(FormatadorJSON().format(registro))


def test_log_json_leva_trace_e_interacao():
    token = interacao_atual.set("abc123")
    try:
        with iniciar_trace() as trace:
            linha = _registro("consulta concluída", evento="consulta", latencia_ms=10)
    finally:
        interacao_atual.reset(token)
    assert linha["trace_id"] == trace.trace_id
    assert linha["interacao_id"] == "abc123"
    assert linha["evento"] == "consulta" and linha["latencia_ms"] == 10
    assert linha["nivel"] == "INFO" and linha["mensagem"] == "consulta concluída"


def test_log_json_mascara_campos_extras():
    linha = _registro("x", detalhe={"email": "bob@x.com"})
    assert linha["detalhe"] == {"email": "[removido]"}


def test_monitoramento_grava_e_le_o_trace(tmp_path):
    store = MonitoringStore(tmp_path / "m.db")
    trace = {"modo": "ferramentas", "spans": [{"nome": "llm"}], "ferramentas": []}
    interacao = store.registrar_interacao("p?", None, 10, trace_id="t" * 32, trace=trace)

    dados = store.obter_trace(interacao)

    assert dados["trace_id"] == "t" * 32
    assert dados["trace"] == trace
    assert store.obter_trace("nao-existe") is None


def _resposta_com_trace():
    diagnostico = Diagnostico(
        modo="ferramentas",
        chamadas_llm=2,
        tentativas_llm=3,
        trace_id="f" * 32,
        spans=[{"id": "1", "nome": "consulta", "pai": None, "inicio_ms": 0, "duracao_ms": 5}],
        ferramentas=[
            {"nome": "calcular", "argumentos": {"expressao": "1+1"}, "ms": 0.1, "resultado": "2"}
        ],
    )
    resposta = AgentResponse(
        resposta="ok", encontrou_resposta=True, usou_rag=True, trace_id="f" * 32
    )
    return resposta.com_diagnostico(diagnostico)


def test_api_devolve_trace_id_e_serve_o_trace(monkeypatch):
    monkeypatch.setattr(api_module, "executar_agente", lambda *_a: _resposta_com_trace())

    dados = client.post("/api/v1/perguntar", json={"pergunta": "Quanto custa?"}).json()

    assert dados["trace_id"] == "f" * 32
    trace = client.get(f"/api/v1/interacoes/{dados['interacao_id']}/trace").json()
    assert trace["trace_id"] == "f" * 32
    assert trace["trace"]["modo"] == "ferramentas"
    assert trace["trace"]["tentativas_llm"] == 3
    assert trace["trace"]["ferramentas"][0]["nome"] == "calcular"
    assert client.get("/api/v1/interacoes/nao-existe/trace").status_code == 404


def test_pagina_de_trace_e_servida():
    resposta = client.get("/trace?id=abc")
    assert resposta.status_code == 200
    assert "/static/trace.js" in resposta.text


def test_api_loga_json_sem_a_pergunta(monkeypatch):
    monkeypatch.setattr(api_module, "executar_agente", lambda *_a: _resposta_com_trace())
    saida = io.StringIO()
    handler = logging.StreamHandler(saida)
    handler.setFormatter(FormatadorJSON())
    logger = logging.getLogger("nexus_ai")
    logger.addHandler(handler)
    try:
        interacao = client.post(
            "/api/v1/perguntar", json={"pergunta": "Meu e-mail é ana@x.com, quanto custa?"}
        ).json()["interacao_id"]
    finally:
        logger.removeHandler(handler)

    linhas = [json.loads(linha) for linha in saida.getvalue().splitlines()]
    evento = next(linha for linha in linhas if linha.get("evento") == "consulta")
    assert evento["trace_id"] == "f" * 32
    assert evento["interacao_id"] == interacao
    assert evento["ferramentas"] == ["calcular"]
    assert "ana@x.com" not in saida.getvalue() and "quanto custa" not in saida.getvalue()


def test_estagios_medidos_ficam_em_sequencia():
    with iniciar_trace() as trace, span("recuperacao"):
        registrar_spans([("embedding", 10.0), ("busca", 2.0), ("rerank", 30.0)])
    _, _, embedding, busca, rerank = trace.como_lista()
    assert [embedding["nome"], busca["nome"], rerank["nome"]] == ["embedding", "busca", "rerank"]
    assert embedding["inicio_ms"] + 10.0 == pytest.approx(busca["inicio_ms"])
    assert busca["inicio_ms"] + 2.0 == pytest.approx(rerank["inicio_ms"])
