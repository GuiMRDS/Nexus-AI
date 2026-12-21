from maintenance.avaliacao import Caso, FonteEsperada
from maintenance.experimentos import ablacao, contexto, selecionar


def _c(arquivo, score, posicao, texto="texto"):
    return {
        "arquivo": arquivo,
        "secao": None,
        "score": score,
        "posicao_vetorial": posicao,
        "texto": texto,
        "metadata": {"source_file": arquivo},
    }


CANDIDATOS = [_c("a.md", 3.0, 3, "AAAA"), _c("b.md", 1.0, 1, "BB"), _c("c.md", -9.0, 2, "C")]


def test_selecionar_com_reranker_aplica_limiar_e_sem_reranker_usa_ordem_vetorial():
    com = selecionar(CANDIDATOS, 3, reranker=True, limiar=0.0)
    sem = selecionar(CANDIDATOS, 2, reranker=False, limiar=0.0)
    assert [c["arquivo"] for c in com] == ["a.md", "b.md"]
    assert [c["arquivo"] for c in sem] == ["b.md", "c.md"]


def test_contexto_tem_o_formato_enviado_ao_llm():
    texto = contexto(CANDIDATOS[:1])
    assert texto.startswith("[Documento 1]") and "AAAA" in texto


def test_ablacao_mede_recall_e_tokens_por_configuracao():
    casos = [Caso("q", True, [], [], fontes_esperadas=[FonteEsperada("a.md")])]

    def buscar(_consulta):
        return CANDIDATOS, {"embedding": 1.0, "busca": 1.0, "rerank": 10.0}

    linhas = ablacao(
        casos, {1000: buscar}, ks=(1,), limiar=0.0, contar=len, preco_entrada_usd_mtok=1.0
    )

    com, sem = linhas
    assert (com["reranker"], com["recall@k"], com["chamam_llm"]) == (True, 1.0, 1)
    # Sem reranker, o 1º vetorial é b.md: a fonte esperada fica de fora do top 1.
    assert (sem["reranker"], sem["recall@k"]) == (False, 0.0)
    assert com["tokens_contexto"] == len(contexto(CANDIDATOS[:1]))
    assert com["custo_contexto_usd_1000"] == round(com["tokens_contexto"] / 1000, 4)
    assert com["latencia_total_p95_ms"] == 12.0
    assert sem["latencia_total_p95_ms"] == 2.0


def test_recalibrar_limiar_mantem_recall_e_maximiza_precisao():
    from maintenance.avaliacao import ResultadoRecuperacao
    from maintenance.experimentos import recalibrar_limiar

    def r(score, deve):
        return ResultadoRecuperacao(
            id="x",
            categoria="c",
            pergunta="p",
            deve_responder=deve,
            consulta="p",
            score_decisao=score,
            passou_limiar=False,
            tem_fontes_esperadas=False,
        )

    resultados = [r(5.0, True), r(4.0, True), r(1.0, True), r(3.0, False), r(-2.0, False)]

    ponto = recalibrar_limiar(resultados, recall_minimo=1.0)
    assert ponto["limiar"] == 1.0  # o maior limiar que ainda deixa passar os 3 que devem
    assert ponto["precisao"] == 0.75

    assert recalibrar_limiar(resultados, recall_minimo=2 / 3)["limiar"] == 4.0
