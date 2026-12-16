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
