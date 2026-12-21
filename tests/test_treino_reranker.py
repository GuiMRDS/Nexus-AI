from maintenance.treino_reranker import (
    PerguntaGerada,
    Secao,
    filtrar,
    literal,
    montar_prompt,
    versao_prompt,
)

SECAO = Secao("s1", "01_base.md", "Planos", "Pro: R$ 79,90 por organização/mês, até 20 membros.")


def test_resposta_literal_ignora_caixa_acento_e_pontuacao():
    assert literal("R$ 79,90 por organizacao/mes", SECAO.texto)
    assert not literal("R$ 89,90", SECAO.texto)
    assert not literal("  ", SECAO.texto)


def test_filtrar_descarta_sem_literal_duplicadas_e_vazamento():
    brutas = [
        (SECAO, PerguntaGerada(pergunta="Quanto sai o Pro?", resposta_curta="R$ 79,90")),
        (SECAO, PerguntaGerada(pergunta="Quanto sai o Pro??", resposta_curta="R$ 79,90")),
        (SECAO, PerguntaGerada(pergunta="Tem desconto?", resposta_curta="10% de desconto")),
        (SECAO, PerguntaGerada(pergunta="Quanto custa o plano Pro?", resposta_curta="R$ 79,90")),
        (SECAO, PerguntaGerada(pergunta="Cabem quantas pessoas?", resposta_curta="até 20 membros")),
    ]
    avaliacao = ["Quanto custa o plano Pro?"]

    def similaridade(a, b):
        return [[0.99 if p == b[0] else 0.4] for p in a]

    aceitas, contagem = filtrar(brutas, avaliacao, similaridade)

    assert [a.pergunta for a in aceitas] == ["Quanto sai o Pro?", "Cabem quantas pessoas?"]
    assert [a.id for a in aceitas] == ["sin-0001", "sin-0002"]
    assert contagem["geradas"] == 5
    assert contagem["sem_resposta_literal"] == 1
    assert contagem["duplicadas"] == 1
    assert contagem["vazamento"] == 1
    assert contagem["exemplos_vazamento"][0]["parecida_com"] == "Quanto custa o plano Pro?"


def test_prompt_do_gerador_versionado_e_sem_o_conjunto_de_avaliacao():
    prompt = montar_prompt(SECAO, 3)
    assert "até 3 perguntas" in prompt and SECAO.texto in prompt
    assert "perguntas.jsonl" not in prompt
    assert versao_prompt()["arquivo"] == "gerar_perguntas_v1.md"


from maintenance.treino_reranker import (  # noqa: E402
    PerguntaSintetica,
    dividir,
    exemplos_bce,
    mapear_positivo,
    montar_pares,
    mrr_pares,
    negativos_dificeis,
)

TRECHOS = [
    {"id": "base.md#0", "arquivo": "base.md", "secao": "Planos", "texto": "Pro custa R$ 79,90."},
    {
        "id": "base.md#1",
        "arquivo": "base.md",
        "secao": "Suporte",
        "texto": "Suporte em 1 dia útil.",
    },
    {"id": "faq.md#0", "arquivo": "faq.md", "secao": "Preço", "texto": "O Pro custa R$ 79,90."},
    {
        "id": "faq.md#1",
        "arquivo": "faq.md",
        "secao": "Senha",
        "texto": "Recupere a senha no login.",
    },
]


def _p(id_, arquivo, secao, pergunta, resposta):
    return PerguntaSintetica(id_, "s", arquivo, secao, pergunta, resposta)


def test_positivo_prefere_mesmo_arquivo_e_secao():
    pergunta = _p("q1", "faq.md", "Preço", "Quanto sai o Pro?", "R$ 79,90")
    assert mapear_positivo(pergunta, TRECHOS)["id"] == "faq.md#0"
    sem = _p("q2", "faq.md", "Preço", "Desconto?", "10% off")
    assert mapear_positivo(sem, TRECHOS) is None


def test_negativos_nao_incluem_positivo_nem_trechos_com_a_resposta():
    negativos = negativos_dificeis(TRECHOS, "faq.md#0", "R$ 79,90", maximo=4)
    # base.md#0 também diz R$ 79,90: seria um falso negativo.
    assert [n["id"] for n in negativos] == ["base.md#1", "faq.md#1"]


def test_divisao_por_trecho_e_estratificada_e_reprodutivel():
    grupos = {f"a.md#{n}": "a.md" for n in range(20)} | {f"b.md#{n}": "b.md" for n in range(20)}
    divisao = dividir(grupos, semente=7)
    assert divisao == dividir(grupos, semente=7)
    for arquivo in ("a.md", "b.md"):
        lados = [divisao[g] for g in grupos if g.startswith(arquivo)]
        assert (lados.count("treino"), lados.count("validacao"), lados.count("teste")) == (14, 3, 3)


def test_montar_pares_mantem_perguntas_do_mesmo_trecho_no_mesmo_lado():
    perguntas = [
        _p("q1", "faq.md", "Preço", "Quanto sai o Pro?", "R$ 79,90"),
        _p("q2", "faq.md", "Preço", "Valor do Pro?", "R$ 79,90"),
        _p("q3", "faq.md", "Senha", "Esqueci a senha", "Recupere a senha"),
        _p("q4", "faq.md", "Nada", "Desconto?", "10% off"),
    ]
    pares, contagem = montar_pares(perguntas, TRECHOS, lambda _q: TRECHOS)

    assert contagem["sem_positivo"] == 1
    lados = {p.id: p.split for p in pares}
    assert lados["q1"] == lados["q2"]
    assert len(exemplos_bce(pares)) == sum(1 + len(p.negativos) for p in pares)


def test_mrr_pares_posiciona_o_positivo_entre_os_negativos():
    perguntas = [_p("q1", "faq.md", "Preço", "Quanto sai o Pro?", "R$ 79,90")]
    pares, _ = montar_pares(perguntas, TRECHOS, lambda _q: TRECHOS)

    def bom(entradas):
        return [1.0 if "79,90" in t else 0.0 for _, t in entradas]

    def ruim(entradas):
        return [0.0 if "79,90" in t else 1.0 for _, t in entradas]

    assert mrr_pares(bom, pares) == 1.0
    assert mrr_pares(ruim, pares) == 1 / 3
