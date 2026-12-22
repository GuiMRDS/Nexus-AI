import pytest

from agents.ferramentas import (
    ErroCalculo,
    calcular,
    consultar_contato,
    formatar_resultado,
)
from agents.validation import RespostaGerada, numeros_derivados, validar_resposta
from processing.retrieval import RetrievedPassage


@pytest.mark.parametrize(
    ("expressao", "esperado"),
    [
        ("79.90 * 12", 958.8),
        ("79,90 * 12", 958.8),
        ("1.000,50 + 1", 1001.5),
        ("(249 - 79.90) / 2", 84.55),
        ("79.90 * 12 * (1 - 10%)", 862.92),
        ("-3 + 2 ** 3", 5),
    ],
)
def test_calculadora_faz_aritmetica_com_virgula_e_porcentagem(expressao, esperado):
    assert calcular(expressao).resultado == pytest.approx(esperado)


@pytest.mark.parametrize(
    "expressao",
    [
        "__import__('os').system('dir')",
        "open('x')",
        "a + 1",
        "(1).real",
        "[1, 2]",
        "1 if 1 else 2",
        "2 ** 100",
        "1 / 0",
        "10 ** 10 * 10 ** 10",
        "1 +",
        "'a' * 3",
        "True + 1",
    ],
)
def test_calculadora_recusa_o_que_nao_e_aritmetica(expressao):
    with pytest.raises(ErroCalculo):
        calcular(expressao)


def test_operandos_registram_os_numeros_da_conta():
    assert calcular("79,90 * 12 * (1 - 10%)").operandos == ["79.90", "12", "1", "10", "100"]


def test_resultado_formatado_como_nos_documentos():
    assert formatar_resultado(958.8) == "958,80"
    assert formatar_resultado(240.0) == "240"


def test_consultar_contato_vira_trecho_citavel_do_arquivo_de_contatos():
    trecho = consultar_contato("comercial")
    assert trecho is not None
    assert trecho.source == "07_contatos_areas.md"
    assert "comercial@nexus-ia.example" in trecho.text
    assert consultar_contato("rh") is None


def _passagem(texto):
    return RetrievedPassage(text=texto, metadata={"source_file": "planos.md"}, vector_distance=0.1)


def test_numero_derivado_so_vale_com_operandos_nos_trechos():
    permitidos = {"7990"}
    assert "95880" in numeros_derivados([calcular("79,90 * 12")], permitidos)
    # 89,90 não está nos trechos: a conta não gera derivado.
    assert numeros_derivados([calcular("89,90 * 12")], permitidos) == set()


def test_derivado_de_derivado_e_aceito():
    contas = [calcular("958,80 - 100"), calcular("79,90 * 12")]
    derivados = numeros_derivados(contas, {"7990"})
    assert "85880" in derivados


def test_validacao_aceita_total_calculado_e_recusa_numero_inventado():
    trechos = [_passagem("Plano Pro: R$ 79,90 por mês.")]
    conta = calcular("79.90 * 12")
    certa = RespostaGerada(
        resposta="Por ano, o Pro sai R$ 958,80.", encontrou_resposta=True, documentos_citados=[1]
    )
    assert validar_resposta(certa, trechos, "", [conta]) == []
    # Sem a conta, 958,80 continua sem respaldo: a regra não afrouxa para os demais números.
    assert validar_resposta(certa, trechos, "") != []
    inventada = RespostaGerada(
        resposta="Por ano, o Pro sai R$ 900,00.", encontrou_resposta=True, documentos_citados=[1]
    )
    assert validar_resposta(inventada, trechos, "", [conta]) != []


def test_constante_de_conta_aceita_vale_no_texto():
    trechos = [_passagem("Plano Pro: R$ 79,90 por mês.")]
    resposta = RespostaGerada(
        resposta="Em 12 meses, o Pro sai por R$ 958,80.",
        encontrou_resposta=True,
        documentos_citados=[1],
    )
    assert validar_resposta(resposta, trechos, "", [calcular("79,90 * 12")]) == []
    # Sem conta, ou com uma conta recusada, o 12 continua sem respaldo.
    assert validar_resposta(resposta, trechos, "") != []
    assert validar_resposta(resposta, trechos, "", [calcular("89,90 * 12")]) != []


def test_constante_nao_usada_na_conta_continua_sem_respaldo():
    trechos = [_passagem("Plano Pro: R$ 79,90 por mês e Empresarial R$ 249,90.")]
    resposta = RespostaGerada(
        resposta="A diferença é R$ 170,00, ou 100 vezes menos que o anunciado.",
        encontrou_resposta=True,
        documentos_citados=[1],
    )
    problemas = validar_resposta(resposta, trechos, "", [calcular("249,90 - 79,90")])
    assert problemas and "100" in problemas[0]
