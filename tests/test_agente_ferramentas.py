"""Agente com ferramentas com LLM e retriever falsos: nunca chama a Groq."""

from dataclasses import dataclass, field

import pytest

import agents.agent as agent_module
import agents.agente_ferramentas as ferramentas_module
from agents.agente_ferramentas import (
    chamar_com_retentativas,
    definicoes_ferramentas,
    erro_transitorio,
)
from processing.retrieval import Recuperacao, RetrievedPassage


def trecho(texto, score=5.0, arquivo="01_base.md", categoria="comercial", secao="Planos"):
    return RetrievedPassage(
        text=texto,
        metadata={"source_file": arquivo, "category": categoria, "section_title": secao},
        vector_distance=0.2,
        rerank_score=score,
    )


@dataclass
class Mensagem:
    tool_calls: list
    usage_metadata: dict = field(default_factory=lambda: {"input_tokens": 100, "output_tokens": 20})


def chamada(nome, **args):
    return {"name": nome, "args": args, "id": f"call_{nome}"}


def responder(resposta, citados, encontrou=True):
    return chamada(
        "responder", resposta=resposta, encontrou_resposta=encontrou, documentos_citados=citados
    )


class FakeLLM:
    def __init__(self, *passos):
        self.passos = list(passos)
        self.recebidas = []

    def invoke(self, mensagens):
        self.recebidas.append(list(mensagens))
        passo = self.passos.pop(0)
        if isinstance(passo, Exception):
            raise passo
        return passo if isinstance(passo, Mensagem) else Mensagem(tool_calls=passo)


class FakeRetriever:
    def __init__(self, por_consulta, padrao):
        self.por_consulta = por_consulta
        self.padrao = padrao
        self.chamadas = []

    def retrieve_detalhado(self, query, *, limit=5, candidate_limit=20, where=None):
        self.chamadas.append((query, where))
        passagens = self.por_consulta.get(query, self.padrao)
        return Recuperacao(
            consulta=query,
            candidatos=passagens,
            limit=limit,
            tempos_ms={"embedding": 1.0, "rerank": 2.0},
        )


PRO = trecho("Plano Pro: R$ 79,90 por organização/mês.")
EMPRESARIAL = trecho("Plano Empresarial: R$ 249,00 por organização/mês.", secao="Empresarial")


@pytest.fixture
def agente(monkeypatch):
    monkeypatch.setenv("NEXUS_MIN_RELEVANCE", "0")
    monkeypatch.setenv("NEXUS_AGENTE_FERRAMENTAS", "1")

    def _agente(llm, por_consulta=None, padrao=(PRO,)):
        retriever = FakeRetriever(por_consulta or {}, list(padrao))
        monkeypatch.setattr(agent_module, "get_retriever", lambda: retriever)
        monkeypatch.setattr(ferramentas_module, "get_llm_ferramentas", lambda: llm)
        return retriever

    return _agente


def test_sem_trecho_relevante_nao_chama_o_llm(agente):
    llm = FakeLLM()
    agente(llm, padrao=[trecho("nada a ver", score=-9.0)])

    resposta = agent_module.executar_agente("Qual o salário do CEO?")

    assert resposta.diagnostico.motivo_fallback == "sem_trechos"
    assert llm.recebidas == []
    assert resposta.diagnostico.chamadas_llm == 0


def test_busca_calcula_e_responde_com_fontes_dos_metadados(agente):
    llm = FakeLLM(
        [chamada("buscar_documentos", consulta="preço plano Empresarial", area="comercial")],
        [chamada("calcular", expressao="249,00 - 79,90")],
        [responder("O Empresarial custa R$ 169,10 a mais que o Pro.", [1, 2])],
    )
    retriever = agente(llm, por_consulta={"preço plano Empresarial": [EMPRESARIAL]})

    resposta = agent_module.executar_agente("Quanto o Empresarial custa a mais que o Pro?")

    assert resposta.encontrou_resposta
    assert {f.secao for f in resposta.fontes} == {"Planos", "Empresarial"}
    diag = resposta.diagnostico
    assert diag.modo == "ferramentas"
    assert [f["nome"] for f in diag.ferramentas] == ["buscar_documentos", "calcular"]
    assert retriever.chamadas[-1] == ("preço plano Empresarial", {"category": "comercial"})
    assert diag.chamadas_llm == 3
    assert diag.tokens_entrada == 300
    # A segunda busca continua a numeração: o trecho novo é o [Documento 2].
    resultado_busca = llm.recebidas[1][-1]["content"]
    assert "[Documento 2]" in resultado_busca and "249,00" in resultado_busca
    assert llm.recebidas[2][-1]["content"].startswith("Resultado: 169,10.")


def test_resposta_com_numero_sem_conta_e_rejeitada_uma_vez_e_corrigida(agente):
    llm = FakeLLM(
        [responder("Por ano, o Pro sai R$ 958,80.", [1])],
        [chamada("calcular", expressao="79,90 * 12")],
        [responder("Por ano, o Pro sai R$ 958,80.", [1])],
    )
    agente(llm)

    resposta = agent_module.executar_agente("Quanto custa o Pro por ano?")

    assert resposta.encontrou_resposta
    assert resposta.diagnostico.rejeitada_1a_tentativa
    rejeicao = llm.recebidas[1][-1]
    assert rejeicao["role"] == "tool" and "958" in rejeicao["content"]


def test_segunda_rejeicao_vira_fallback(agente):
    llm = FakeLLM(
        [responder("Custa R$ 99,00.", [1])],
        [responder("Custa R$ 99,00.", [1])],
    )
    agente(llm)

    resposta = agent_module.executar_agente("Quanto custa o Pro?")

    assert not resposta.encontrou_resposta
    assert resposta.diagnostico.motivo_fallback == "validacao"


def test_contato_da_area_e_citavel(agente):
    llm = FakeLLM(
        [chamada("consultar_contato", area="comercial")],
        [responder("Fale com o Comercial em comercial@nexus-ia.example.", [2])],
    )
    agente(llm)

    resposta = agent_module.executar_agente("Com quem falo sobre desconto?")

    assert [f.arquivo for f in resposta.fontes] == ["07_contatos_areas.md"]


def test_limite_de_passos(agente, monkeypatch):
    monkeypatch.setenv("NEXUS_AGENTE_MAX_PASSOS", "2")
    llm = FakeLLM(
        [chamada("calcular", expressao="1 + 1")],
        [chamada("calcular", expressao="2 + 2")],
    )
    agente(llm)

    resposta = agent_module.executar_agente("Pergunta qualquer?")

    assert resposta.diagnostico.motivo_fallback == "limite_passos"
    assert resposta.diagnostico.chamadas_llm == 2


def test_orcamento_de_tokens(agente, monkeypatch):
    monkeypatch.setenv("NEXUS_AGENTE_ORCAMENTO_TOKENS", "120")
    llm = FakeLLM([chamada("calcular", expressao="1 + 1")])
    agente(llm)

    resposta = agent_module.executar_agente("Pergunta qualquer?")

    assert resposta.diagnostico.motivo_fallback == "orcamento_tokens"
    assert resposta.diagnostico.chamadas_llm == 1


def test_tempo_total_esgotado(agente, monkeypatch):
    relogio = iter([0.0, 100.0, 200.0, 300.0])
    monkeypatch.setattr(ferramentas_module.time, "monotonic", lambda: next(relogio))
    monkeypatch.setenv("NEXUS_AGENTE_TIMEOUT_S", "50")
    llm = FakeLLM()
    agente(llm)

    resposta = agent_module.executar_agente("Pergunta qualquer?")

    assert resposta.diagnostico.motivo_fallback == "tempo_esgotado"
    assert llm.recebidas == []


def test_ferramenta_desconhecida_e_argumento_invalido_voltam_como_erro(agente):
    llm = FakeLLM(
        [chamada("apagar_tudo"), chamada("consultar_contato", area="rh")],
        [responder("O Pro custa R$ 79,90.", [1])],
    )
    agente(llm)

    resposta = agent_module.executar_agente("Quanto custa o Pro?")

    assert resposta.encontrou_resposta
    conteudos = [
        m["content"] for m in llm.recebidas[1] if isinstance(m, dict) and m["role"] == "tool"
    ]
    assert conteudos[0] == "Ferramenta desconhecida: apagar_tudo."
    assert conteudos[1].startswith("Argumentos inválidos")


def test_trace_tem_spans_de_cada_estagio(agente):
    llm = FakeLLM(
        [chamada("calcular", expressao="79,90 * 12")],
        [responder("Por ano, R$ 958,80.", [1])],
    )
    agente(llm)

    resposta = agent_module.executar_agente("Quanto custa o Pro por ano?")

    assert resposta.trace_id and len(resposta.trace_id) == 32
    nomes = [s["nome"] for s in resposta.diagnostico.spans]
    for esperado in (
        "consulta",
        "recuperacao",
        "embedding",
        "rerank",
        "llm",
        "ferramenta.calcular",
        "validacao",
    ):
        assert esperado in nomes
    llm_spans = [s for s in resposta.diagnostico.spans if s["nome"] == "llm"]
    assert llm_spans[0]["atributos"]["tokens_entrada"] == 100
    assert llm_spans[0]["atributos"]["tentativas"] == 1
    raiz = resposta.diagnostico.spans[0]
    assert raiz["pai"] is None
    assert all(s["pai"] for s in resposta.diagnostico.spans[1:])


def test_definicoes_das_ferramentas_em_snake_case():
    nomes = [d["function"]["name"] for d in definicoes_ferramentas()]
    assert nomes == ["buscar_documentos", "calcular", "consultar_contato", "responder"]
    responder_def = definicoes_ferramentas()[-1]["function"]["parameters"]
    assert set(responder_def["required"]) == {
        "resposta",
        "encontrou_resposta",
        "documentos_citados",
    }


class ErroHTTP(Exception):
    def __init__(self, status):
        super().__init__(f"HTTP {status}")
        self.status_code = status


class APITimeoutError(Exception):
    pass


class Resposta429:
    def __init__(self):
        self.status_code = 429
        self.headers = {"retry-after": "16"}


class RateLimitError(Exception):
    def __init__(self):
        super().__init__("429 tokens por minuto")
        self.response = Resposta429()


def test_respeita_retry_after_dentro_do_prazo():
    esperas = []
    erros = [RateLimitError()]

    def chamada_falha():
        if erros:
            raise erros.pop(0)
        return "ok"

    assert chamar_com_retentativas(chamada_falha, dormir=esperas.append) == "ok"
    assert esperas == [16.0]

    with pytest.raises(RateLimitError):
        chamar_com_retentativas(
            lambda: (_ for _ in ()).throw(RateLimitError()),
            dormir=esperas.append,
            prazo=10.0,
            agora=lambda: 0.0,
        )


def test_erros_transitorios():
    assert erro_transitorio(ErroHTTP(429))
    assert erro_transitorio(ErroHTTP(503))
    assert erro_transitorio(APITimeoutError())
    assert not erro_transitorio(ErroHTTP(400))
    assert not erro_transitorio(ValueError("chave ausente"))


def test_backoff_exponencial_ate_dar_certo():
    erros = [ErroHTTP(429), ErroHTTP(500)]
    esperas = []

    def chamada_falha():
        if erros:
            raise erros.pop(0)
        return "ok"

    resultado = chamar_com_retentativas(chamada_falha, dormir=esperas.append, base_s=1.0)

    assert resultado == "ok"
    assert len(esperas) == 2
    assert 1.0 <= esperas[0] <= 1.25 and 2.0 <= esperas[1] <= 2.5


def test_backoff_nao_repete_erro_permanente_nem_passa_do_prazo():
    esperas = []
    with pytest.raises(ErroHTTP):
        chamar_com_retentativas(lambda: (_ for _ in ()).throw(ErroHTTP(400)), dormir=esperas.append)
    assert esperas == []

    with pytest.raises(ErroHTTP):
        chamar_com_retentativas(
            lambda: (_ for _ in ()).throw(ErroHTTP(429)),
            dormir=esperas.append,
            prazo=10.5,
            agora=lambda: 10.0,
        )
    assert esperas == []


def test_llm_que_falha_com_429_tenta_de_novo_e_registra_tentativas(agente, monkeypatch):
    monkeypatch.setattr(ferramentas_module.time, "sleep", lambda _s: None)
    llm = FakeLLM(ErroHTTP(429), [responder("O Pro custa R$ 79,90.", [1])])
    agente(llm)

    resposta = agent_module.executar_agente("Quanto custa o Pro?")

    assert resposta.encontrou_resposta
    assert resposta.diagnostico.chamadas_llm == 1
    assert resposta.diagnostico.tentativas_llm == 2


class BadRequestError(Exception):
    def __init__(self):
        super().__init__("Error code: 400 - {'error': {'code': 'tool_use_failed'}}")
        self.status_code = 400


def test_chamada_de_ferramenta_invalida_tem_uma_nova_chance(agente):
    llm = FakeLLM(BadRequestError(), [responder("O Pro custa R$ 79,90.", [1])])
    agente(llm)

    resposta = agent_module.executar_agente("Quanto custa o Pro?")

    assert resposta.encontrou_resposta
    assert resposta.diagnostico.rejeitada_1a_tentativa
    assert "calcular" in llm.recebidas[1][-1]["content"]


def test_duas_chamadas_invalidas_viram_fallback_sem_erro(agente):
    agente(FakeLLM(BadRequestError(), BadRequestError()))

    resposta = agent_module.executar_agente("Quanto custa o Pro?")

    assert resposta.diagnostico.motivo_fallback == "saida_invalida"
    assert resposta.diagnostico.chamadas_llm == 2
