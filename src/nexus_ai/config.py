import os
from functools import lru_cache

from dotenv import load_dotenv

# Carrega as variáveis do .env na inicialização do pacote de configuração.
load_dotenv()


@lru_cache(maxsize=4)
def _segredo_do_vault(secret_ocid: str) -> str:
    from nexus_ai.oci_cloud import ler_segredo

    return ler_segredo(secret_ocid)


def get_groq_api_key() -> str:
    """Retorna a chave da Groq ou lança erro se ela não estiver configurada.

    Localmente, vem de GROQ_API_KEY (.env). Na OCI, NEXUS_GROQ_SECRET_OCID aponta
    para o segredo no OCI Vault, e a chave nunca fica em variável de ambiente.
    """
    api_key = os.getenv("GROQ_API_KEY")
    if api_key and api_key.strip():
        return api_key.strip()

    secret_ocid = os.getenv("NEXUS_GROQ_SECRET_OCID", "").strip()
    if secret_ocid:
        api_key = _segredo_do_vault(secret_ocid)
        if api_key:
            return api_key
        raise ValueError("O segredo da Groq no OCI Vault está vazio.")

    raise ValueError("GROQ_API_KEY não encontrada. Configure essa variável no arquivo .env.")


DEFAULT_GROQ_MODEL = "openai/gpt-oss-120b"


def get_groq_model() -> str:
    """Retorna o modelo da Groq definido em GROQ_MODEL ou o modelo padrão."""
    model = os.getenv("GROQ_MODEL", "").strip()
    return model or DEFAULT_GROQ_MODEL


# O cross-encoder padrão devolve logits (podem ser negativos). Calibrado com os
# documentos de data/documents: perguntas cobertas ficaram acima de -3,1 e a
# maioria das perguntas fora do escopo abaixo de -3,5.
DEFAULT_MIN_RELEVANCE = -3.5


def get_min_relevance() -> float:
    """Score mínimo do reranker para um trecho ser usado como contexto.

    Configurável por NEXUS_MIN_RELEVANCE. Abaixo dele, o agente não tenta
    gerar resposta e informa que não encontrou a informação.
    """
    value = os.getenv("NEXUS_MIN_RELEVANCE", "").strip()
    if not value:
        return DEFAULT_MIN_RELEVANCE
    try:
        return float(value)
    except ValueError as exc:
        raise ValueError("NEXUS_MIN_RELEVANCE deve ser um número.") from exc


def get_sync_interval_minutes() -> float:
    """Intervalo da sincronização automática de documentos dentro da API.

    Configurável por NEXUS_SYNC_INTERVALO_MIN. Zero ou ausente desativa; nesse
    caso a sincronização fica a cargo de scripts/sync_documents.py.
    """
    value = os.getenv("NEXUS_SYNC_INTERVALO_MIN", "").strip()
    if not value:
        return 0.0
    try:
        return max(float(value), 0.0)
    except ValueError as exc:
        raise ValueError("NEXUS_SYNC_INTERVALO_MIN deve ser um número.") from exc


def get_documents_bucket() -> tuple[str, str] | None:
    """Bucket do OCI Object Storage com os documentos originais e o prefixo.

    Configurável por NEXUS_DOCUMENTS_BUCKET e NEXUS_DOCUMENTS_PREFIX. Ausente,
    a sincronização usa só a pasta local.
    """
    bucket = os.getenv("NEXUS_DOCUMENTS_BUCKET", "").strip()
    if not bucket:
        return None
    return bucket, os.getenv("NEXUS_DOCUMENTS_PREFIX", "").strip()


# Preços da Groq em USD por milhão de tokens (entrada, saída), sem desconto de
# cache nem de batch. Fonte: https://console.groq.com/docs/model/openai/gpt-oss-120b
# (seção "Pricing"), consultada em 2026-12-15. Confira antes de usar como orçamento:
# preços mudam. Modelos fora da tabela só têm custo se as variáveis abaixo existirem.
PRECOS_GROQ_USD_MTOK: dict[str, tuple[float, float]] = {
    "openai/gpt-oss-120b": (0.33, 0.71),
}
FONTE_PRECOS = "https://console.groq.com/docs/model/openai/gpt-oss-120b (consultado em 2026-12-15)"


def _float_opcional(nome: str) -> float | None:
    value = os.getenv(nome, "").strip()
    if not value:
        return None
    try:
        return float(value)
    except ValueError as exc:
        raise ValueError(f"{nome} deve ser um número.") from exc


def get_precos_usd_mtok(modelo: str | None = None) -> tuple[float, float] | None:
    """Preço (entrada, saída) em USD por milhão de tokens do modelo.

    NEXUS_PRECO_ENTRADA_USD_MTOK e NEXUS_PRECO_SAIDA_USD_MTOK substituem a tabela
    (valem para o modelo configurado). Sem as duas e fora da tabela, devolve None:
    os tokens continuam registrados, mas o custo fica desconhecido.
    """
    entrada = _float_opcional("NEXUS_PRECO_ENTRADA_USD_MTOK")
    saida = _float_opcional("NEXUS_PRECO_SAIDA_USD_MTOK")
    tabela = PRECOS_GROQ_USD_MTOK.get(modelo or get_groq_model())
    if entrada is not None and saida is not None:
        return entrada, saida
    if tabela is None:
        return None
    return (
        entrada if entrada is not None else tabela[0],
        saida if saida is not None else tabela[1],
    )


def calcular_custo_usd(
    tokens_entrada: int,
    tokens_saida: int,
    modelo: str | None = None,
) -> float | None:
    """Custo de uma consulta a partir dos tokens. None se o preço for desconhecido."""
    precos = get_precos_usd_mtok(modelo)
    if precos is None:
        return None
    return (tokens_entrada * precos[0] + tokens_saida * precos[1]) / 1_000_000


def get_orcamento_diario_usd() -> float | None:
    """Teto de gasto com o LLM por dia (UTC), em NEXUS_ORCAMENTO_DIARIO_USD.

    Ausente ou zero desativa o controle. Atingido o teto, a API responde com o
    fallback sem chamar o LLM até a virada do dia.
    """
    value = _float_opcional("NEXUS_ORCAMENTO_DIARIO_USD")
    return value if value and value > 0 else None


def get_busca_hibrida() -> bool:
    """Liga a busca híbrida (vetorial + BM25 com RRF) em NEXUS_BUSCA_HIBRIDA.

    Aceita 1/true/sim/on (sem caixa). Desligada por padrão: só vira padrão se
    melhorar o recall@5 sem piorar a latência p95 em mais de 20% (docs/ml.md).
    """
    return os.getenv("NEXUS_BUSCA_HIBRIDA", "").strip().casefold() in {"1", "true", "sim", "on"}


def _ligado(nome: str) -> bool:
    return os.getenv(nome, "").strip().casefold() in {"1", "true", "sim", "on"}


def get_calculadora_cadeia() -> bool:
    """Calculadora na cadeia fixa, em NEXUS_CALCULADORA_CADEIA.

    O LLM devolve, junto da resposta, as expressões das contas que fez; o código as
    calcula e os resultados entram na validação como números derivados (dívida 2),
    sem o laço do agente com ferramentas. Ligada por padrão desde a avaliação completa
    (ADR 0009); 0/false/nao/off desliga.
    """
    return os.getenv("NEXUS_CALCULADORA_CADEIA", "1").strip().casefold() not in {
        "0",
        "false",
        "nao",
        "não",
        "off",
    }


def get_agente_ferramentas() -> bool:
    """Usa o agente com ferramentas (fase 3) em vez da cadeia fixa, em NEXUS_AGENTE_FERRAMENTAS.

    Desligado por padrão: só substitui a cadeia se a avaliação completa não piorar
    cobertura, alucinação e custo (docs/adr/).
    """
    return _ligado("NEXUS_AGENTE_FERRAMENTAS")


def _positivo(nome: str, padrao: float) -> float:
    value = _float_opcional(nome)
    if value is None:
        return padrao
    if value <= 0:
        raise ValueError(f"{nome} deve ser maior que zero.")
    return value


def get_agente_max_passos() -> int:
    """Máximo de chamadas ao LLM por consulta no agente com ferramentas (NEXUS_AGENTE_MAX_PASSOS)."""
    return int(_positivo("NEXUS_AGENTE_MAX_PASSOS", 5))


def get_llm_timeout_s() -> float:
    """Tempo máximo de cada chamada ao LLM, em segundos (NEXUS_LLM_TIMEOUT_S)."""
    return _positivo("NEXUS_LLM_TIMEOUT_S", 30)


def get_agente_timeout_s() -> float:
    """Tempo máximo de uma consulta no agente com ferramentas (NEXUS_AGENTE_TIMEOUT_S)."""
    return _positivo("NEXUS_AGENTE_TIMEOUT_S", 60)


def get_agente_orcamento_tokens() -> int:
    """Tokens (entrada + saída) por consulta no agente com ferramentas (NEXUS_AGENTE_ORCAMENTO_TOKENS)."""
    return int(_positivo("NEXUS_AGENTE_ORCAMENTO_TOKENS", 12000))


def get_otel_exportador() -> str | None:
    """Espelha os spans no OpenTelemetry: `console` ou `otlp` (NEXUS_OTEL_EXPORTADOR).

    Vazio desliga o OpenTelemetry; os spans continuam no SQLite e no painel.
    """
    value = os.getenv("NEXUS_OTEL_EXPORTADOR", "").strip().casefold()
    if not value:
        return None
    if value not in {"console", "otlp"}:
        raise ValueError("NEXUS_OTEL_EXPORTADOR deve ser console ou otlp.")
    return value


def get_logs_json() -> bool:
    """Logs da aplicação em JSON, uma linha por evento (NEXUS_LOGS_JSON; padrão ligado)."""
    return os.getenv("NEXUS_LOGS_JSON", "1").strip().casefold() not in {
        "0",
        "false",
        "nao",
        "não",
        "off",
    }
