import pytest

from nexus_ai.config import (
    DEFAULT_GROQ_MODEL,
    DEFAULT_MIN_RELEVANCE,
    calcular_custo_usd,
    get_groq_api_key,
    get_groq_model,
    get_min_relevance,
    get_orcamento_diario_usd,
    get_precos_usd_mtok,
)


def test_groq_api_key_carregada(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_chave_de_teste")
    assert get_groq_api_key() == "gsk_chave_de_teste"


def test_groq_api_key_ausente(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    with pytest.raises(ValueError, match="GROQ_API_KEY não encontrada"):
        get_groq_api_key()


def test_groq_api_key_vazia(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "")
    with pytest.raises(ValueError, match="GROQ_API_KEY não encontrada"):
        get_groq_api_key()


def test_groq_model_configurado(monkeypatch):
    monkeypatch.setenv("GROQ_MODEL", "  llama-3.3-70b-versatile  ")
    assert get_groq_model() == "llama-3.3-70b-versatile"


def test_groq_model_padrao(monkeypatch):
    monkeypatch.delenv("GROQ_MODEL", raising=False)
    assert get_groq_model() == DEFAULT_GROQ_MODEL


def test_groq_model_vazio_usa_padrao(monkeypatch):
    monkeypatch.setenv("GROQ_MODEL", "   ")
    assert get_groq_model() == DEFAULT_GROQ_MODEL


def test_min_relevance_padrao(monkeypatch):
    monkeypatch.delenv("NEXUS_MIN_RELEVANCE", raising=False)
    assert get_min_relevance() == DEFAULT_MIN_RELEVANCE


def test_min_relevance_configurado(monkeypatch):
    monkeypatch.setenv("NEXUS_MIN_RELEVANCE", "-2.5")
    assert get_min_relevance() == -2.5


def test_min_relevance_invalido(monkeypatch):
    monkeypatch.setenv("NEXUS_MIN_RELEVANCE", "alto")
    with pytest.raises(ValueError, match="NEXUS_MIN_RELEVANCE"):
        get_min_relevance()


def test_sync_interval_desativado_por_padrao(monkeypatch):
    from nexus_ai.config import get_sync_interval_minutes

    monkeypatch.delenv("NEXUS_SYNC_INTERVALO_MIN", raising=False)
    assert get_sync_interval_minutes() == 0.0
    monkeypatch.setenv("NEXUS_SYNC_INTERVALO_MIN", "15")
    assert get_sync_interval_minutes() == 15.0
    monkeypatch.setenv("NEXUS_SYNC_INTERVALO_MIN", "abc")
    with pytest.raises(ValueError):
        get_sync_interval_minutes()


def _sem_precos(monkeypatch):
    for nome in (
        "NEXUS_PRECO_ENTRADA_USD_MTOK",
        "NEXUS_PRECO_SAIDA_USD_MTOK",
        "NEXUS_ORCAMENTO_DIARIO_USD",
    ):
        monkeypatch.delenv(nome, raising=False)


def test_custo_usa_a_tabela_do_modelo(monkeypatch):
    _sem_precos(monkeypatch)
    assert calcular_custo_usd(2_000_000, 1_000_000, "openai/gpt-oss-120b") == pytest.approx(
        2 * 0.33 + 0.71
    )


def test_custo_desconhecido_fora_da_tabela(monkeypatch):
    _sem_precos(monkeypatch)
    assert calcular_custo_usd(1000, 1000, "modelo/sem-preco") is None


def test_precos_do_ambiente_substituem_a_tabela(monkeypatch):
    _sem_precos(monkeypatch)
    monkeypatch.setenv("NEXUS_PRECO_ENTRADA_USD_MTOK", "1")
    monkeypatch.setenv("NEXUS_PRECO_SAIDA_USD_MTOK", "2")
    assert get_precos_usd_mtok("modelo/sem-preco") == (1.0, 2.0)
    # Só um dos lados: o outro continua vindo da tabela.
    monkeypatch.delenv("NEXUS_PRECO_SAIDA_USD_MTOK")
    assert get_precos_usd_mtok("openai/gpt-oss-120b") == (1.0, 0.71)


def test_preco_invalido_gera_erro(monkeypatch):
    _sem_precos(monkeypatch)
    monkeypatch.setenv("NEXUS_PRECO_ENTRADA_USD_MTOK", "barato")
    with pytest.raises(ValueError, match="NEXUS_PRECO_ENTRADA_USD_MTOK"):
        get_precos_usd_mtok("openai/gpt-oss-120b")


@pytest.mark.parametrize(("valor", "esperado"), [(None, None), ("0", None), ("2.5", 2.5)])
def test_orcamento_diario(monkeypatch, valor, esperado):
    _sem_precos(monkeypatch)
    if valor is not None:
        monkeypatch.setenv("NEXUS_ORCAMENTO_DIARIO_USD", valor)
    assert get_orcamento_diario_usd() == esperado


def test_busca_hibrida_desligada_por_padrao(monkeypatch):
    from nexus_ai.config import get_busca_hibrida

    monkeypatch.delenv("NEXUS_BUSCA_HIBRIDA", raising=False)
    assert get_busca_hibrida() is False
    for valor, esperado in (
        ("1", True),
        ("SIM", True),
        ("true", True),
        ("0", False),
        ("não", False),
    ):
        monkeypatch.setenv("NEXUS_BUSCA_HIBRIDA", valor)
        assert get_busca_hibrida() is esperado
