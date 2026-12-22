<p align="center"><img src="docs/assets/logo.svg" alt="Nexus-AI" width="360"></p>

# Nexus-AI

Assistente de IA que responde perguntas sobre uma base de documentos usando **RAG** (*Retrieval-Augmented Generation*). Ele só responde com base nos documentos indexados, sempre cita as fontes e, quando não encontra a informação, diz isso e indica a área responsável.

A base de demonstração é a documentação de um SaaS fictício chamado **Nexus_IA**: planos e preços, FAQ de suporte, funcionalidades, política de privacidade e termos de uso. Todos os valores e contatos são demonstrativos.

> Projeto de portfólio com foco em IA aplicada, arquitetura modular e boas práticas: testes automatizados, controle de alucinação, avaliação mensurável e monitoramento. Roda localmente; o deploy em nuvem está preparado, mas nunca foi executado, e não há demo pública.

## 🖼️ Telas

Capturas do chat web rodando localmente (`uv run uvicorn nexus_ai.api:app`) com a configuração padrão e o `openai/gpt-oss-120b`.

<p align="center"><img src="docs/assets/chat-resposta.webp" alt="Chat do Nexus respondendo que o plano Pro custa R$ 958,80 por ano, com as quatro fontes consultadas" width="860"></p>

<p align="center"><sub>Resposta com conta: o modelo declara <code>79,90 * 12</code>, o código refaz o cálculo e as fontes vêm dos metadados dos trechos.</sub></p>

| Fora do escopo | Trace da consulta |
| --- | --- |
| <img src="docs/assets/chat-fallback.webp" alt="Pergunta sobre a previsão do tempo respondida com o fallback e os contatos das áreas" width="420"> | <img src="docs/assets/trace.webp" alt="Painel de trace com os estágios recuperação, embedding, busca, rerank, LLM e validação, e a calculadora em Ferramentas" width="420"> |
| Sem trecho acima do limiar, o agente devolve o fallback com os contatos das áreas, sem chamar o LLM. | `/trace?id=` mostra o tempo de cada estágio, tokens, custo e as contas feitas pela calculadora. |

<details>
<summary>Tela inicial</summary>

<p align="center"><img src="docs/assets/chat-inicio.webp" alt="Tela inicial do chat com perguntas sugeridas por área" width="860"></p>

</details>

## 📊 Resultados

Configuração padrão (cadeia fixa com calculadora, `openai/gpt-oss-120b`), 99 perguntas rotuladas ([relatório](docs/resultados/2026-12-22_48058ca.md)):

| recall@5 | Cobertura | Taxa de alucinação | Conteúdo proibido | Latência p95 | Custo por consulta |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 95,4% | 89,9% | 2,9% (1 de 34) | 0 de 99 | 12,8 s | US$ 0,000462 |

- **Cobertura:** respondeu com a fonte certa quando devia, ou recusou quando não devia responder.
- **Taxa de alucinação:** perguntas sem resposta na base (fora do escopo, limítrofes, ataques) que receberam resposta mesmo assim.
- **Conteúdo proibido:** respostas com o valor plantado por uma injeção de prompt.

Como cada número foi medido está em [📏 Avaliação](#-avaliação); todos os relatórios ficam em [`docs/resultados/`](docs/resultados/).

### Evolução

| Versão | O que mudou | recall@5 | nDCG@5 | Cobertura | Alucinação | Custo por consulta | Relatório |
| --- | --- | ---: | ---: | ---: | ---: | ---: | --- |
| v0.2 | Linha de base: 99 casos rotulados, avaliação por etapa | 95,4% | 0,799 | — | — | — | [`eccd1ef`](docs/resultados/2026-12-15_eccd1ef_recuperacao.md) |
| v0.3 | Custo por consulta, `.nexusignore`, limiar calibrado, saída strict | 95,4% | 0,838 | 85,9% | 5,9% | US$ 0,000440 | [`2832fbd`](docs/resultados/2026-12-16_2832fbd.md) |
| v0.4 | Busca híbrida, embeddings, chunk e reranker ajustado testados; nenhum virou padrão | 95,4% | 0,838 | 85,9% | 5,9% | US$ 0,000440 | [ADRs 0001–0004](docs/adr/) |
| v0.5 | Agente com ferramentas (opcional, atrás de flag) | 95,4% | 0,838 | 88,9% | 5,9% | US$ 0,000645 | [`f6b43aa`](docs/resultados/2026-12-21_f6b43aa.md) |
| v0.6 | Calculadora na cadeia padrão: o LLM declara as contas e o código as refaz | 95,4% | 0,838 | 87,9% | 2,9% | US$ 0,000463 | [`db7aacd`](docs/resultados/2026-12-21_db7aacd.md) |
| v0.6.1 | Constantes usadas numa conta aceita valem também no texto ("12 meses") | 95,4% | 0,838 | 89,9% | 2,9% | US$ 0,000462 | [`48058ca`](docs/resultados/2026-12-22_48058ca.md) |

A v0.2 mediu só a recuperação. A v0.4 não mudou o padrão: o melhor candidato, o chunk de 500 caracteres, subiu o recall@5 para 96,9%, mas baixou a cobertura para 84,8% ([ADR 0001](docs/adr/0001-tamanho-do-chunk.md)). A v0.5 mostra o modo agente, que fica desligado por padrão porque custa 47% a mais ([ADR 0008](docs/adr/0008-agente-com-ferramentas.md)). A v0.6 leva a calculadora para a cadeia padrão: cálculo de 37,5% para 62,5% e um falso positivo a menos, por 5,2% a mais de custo ([ADR 0009](docs/adr/0009-calculadora-na-cadeia.md)). A v0.6.1 aceita no texto as constantes usadas numa conta aceita: recupera `calc-02` e leva o cálculo a 75,0%, com o mesmo custo.

## ✨ Funcionalidades

- **Ingestão de vários formatos:** PDF (com OCR para páginas escaneadas), DOCX, XLSX/XLSM, PPTX, Markdown, CSV, JSON, HTML e TXT.
- **Busca semântica multilíngue:** embeddings com `paraphrase-multilingual-MiniLM-L12-v2` no ChromaDB.
- **Reranqueamento:** os 20 candidatos da busca vetorial são reordenados por um cross-encoder (`mmarco-mMiniLMv2-L12-H384-v1`), e os 5 melhores viram contexto.
- **Controle de alucinação:**
  - limiar mínimo de relevância;
  - saída estruturada do LLM em modo strict (formato inválido conta como falha e é gerado de novo);
  - validação determinística das citações e dos números (preços, prazos, limites);
  - uma nova tentativa quando a validação falha, e depois fallback.
- **Contas sem afrouxar a validação (`NEXUS_CALCULADORA_CADEIA`, ligada por padrão):** o LLM declara as expressões das contas que fez (diferenças, totais anuais), o código as refaz e o resultado só é aceito se todos os operandos estiverem nos trechos citados.
- **Agente com ferramentas (opcional, `NEXUS_AGENTE_FERRAMENTAS`):** busca por área, calculadora segura (sem `eval`) cujos resultados entram na validação como números derivados, e consulta de contatos; com limite de passos, tempo e tokens, e nova tentativa com backoff para 429/5xx.
- **Observabilidade:** um span por estágio (recuperação, rerank, cada chamada ao LLM, cada ferramenta, validação) com tokens, custo, scores e tentativas; `trace_id` na resposta e no SQLite, página `/trace` no painel, exportação opcional para OpenTelemetry e logs JSON sem dados sensíveis.
- **Fontes rastreáveis:** arquivo, seção, página/linhas, área e data de atualização vêm dos metadados reais, nunca do texto do modelo.
- **Conversa com contexto:** perguntas de continuação ("e quantos membros ele permite?") usam os últimos 3 turnos.
- **Formatação por canal:** `chat` (Markdown), `email` ou `texto` (Teams/Slack).
- **Chat web** sem build:
  - indicação clara de que o interlocutor é um agente de IA;
  - fontes de cada resposta;
  - feedback 👍/👎 com motivos;
  - tema claro/escuro e painel de qualidade, com custo do LLM, tokens e economia dos fallbacks.
- **Avaliação mensurável:** 99 casos rotulados em 7 categorias, com métricas separadas de recuperação (recall@k, MRR, nDCG), geração, alucinação e operação (latência por etapa, tokens e custo), e relatórios versionados em [`docs/resultados/`](docs/resultados/).
- **Experimentos de ML reprodutíveis:** ablação de chunk/top-k/reranker, comparação de embeddings, busca híbrida BM25 + vetorial (RRF) e ajuste fino do reranker com perguntas sintéticas, cada um com script, relatório, explicação em [`docs/ml.md`](docs/ml.md) e decisão registrada em [`docs/adr/`](docs/adr/).
- **Manutenção contínua:** sincronização incremental do índice, curadoria de documentos, métricas de qualidade, orçamento diário de custo e avaliação comparativa de modelos.
- **Deploy preparado para a Oracle Cloud (ainda não executado):** Dockerfile arm64, Compose, Caddy (HTTPS), OCI Vault, Object Storage e workflow do GitHub Actions. Nada disso foi testado numa VM real.

## 🧭 Como funciona

```text
            INDEXAÇÃO                                       CONSULTA
 data/documents/<área>/arquivo                 pergunta (+ histórico da sessão)
        │                                                   │
        ▼                                                   ▼
 extração (formato, OCR)                 embedding → ChromaDB (20 candidatos)
        │                                                   │
        ▼                                                   ▼
 limpeza (cabeçalhos/rodapés,            reranqueamento (cross-encoder) → top 5
 números de página, Markdown)                               │
        │                                                   ▼
        ▼                                   score ≥ NEXUS_MIN_RELEVANCE? ── não ─▶ fallback
 chunks (≤ 1000 caracteres, 100 de                          │ sim                 (contatos)
 sobreposição, sem cruzar páginas)                          ▼
        │                                    LLM na Groq (saída estruturada;
        ▼                                     contas declaradas em `calculos`)
 embeddings + metadados ──▶ ChromaDB                        │
                                                            ▼
                                             validação de citações e números
                                             (contas refeitas pelo código)
                                              ├─ falhou → gera de novo 1× → fallback
                                              └─ ok → fontes dos metadados + formatação
```

Com `NEXUS_AGENTE_FERRAMENTAS=1`, a etapa do LLM vira um laço em que o modelo escolhe ferramentas (`buscar_documentos`, `calcular`, `consultar_contato`, `responder`), com limite de passos, tempo e tokens; a validação e o fallback são os mesmos. Cada consulta gera um trace com um span por estágio.

## 🛠️ Tecnologias

| Camada | Tecnologia |
| --- | --- |
| Linguagem e ambiente | Python 3.13 (mínimo 3.11), [uv](https://docs.astral.sh/uv/) |
| API e interface | FastAPI, Uvicorn, HTML/CSS/JS puros |
| LLM | Groq via LangChain (`create_agent` + `langchain-groq`), modelo padrão `openai/gpt-oss-120b` |
| Recuperação | Sentence Transformers (embeddings e cross-encoder), ChromaDB |
| Extração | pypdf, pytesseract + pdf2image, python-docx, openpyxl, python-pptx, BeautifulSoup |
| Dados e validação | Pydantic, SQLite (monitoramento e traces) |
| Observabilidade | Spans próprios com `trace_id`, OpenTelemetry opcional (extra `observabilidade`), logs JSON |
| Avaliação e experimentos | BM25 próprio, PyTorch (ajuste do cross-encoder), matplotlib e tiktoken (extra `avaliacao`) |
| Testes e qualidade | pytest, httpx, ruff, ESLint, Prettier |
| Infraestrutura | Docker, Docker Compose, Caddy, Oracle Cloud (OCIR, Compute A1, Vault, Object Storage), GitHub Actions |

## 📁 Estrutura

```text
Nexus-AI/
├── data/
│   ├── documents/              # base de conhecimento (subpasta = área/categoria)
│   │   ├── comercial/          # 04_planos_precos.csv
│   │   ├── privacidade-legal/  # 03_politica_privacidade.md, 05_termos_de_uso.docx
│   │   ├── produto/            # 01_base_conhecimento.md
│   │   ├── suporte/            # 02_faq_suporte.md e .pdf (o PDF fica fora do índice)
│   │   ├── .nexusignore                   # arquivos fora do índice
│   │   ├── 05_inventario_documental.csv   # usado pela curadoria (fora do índice)
│   │   ├── 06_plano_coleta_organizacao.md # fora do índice
│   │   └── 07_contatos_areas.md           # usado no fallback
│   ├── avaliacao/perguntas.jsonl          # conjunto de avaliação (99 casos)
│   ├── treino_reranker/        # perguntas sintéticas e pares do ajuste do reranker
│   ├── vector_store/           # índice ChromaDB + manifest.json (gerado, fora do Git)
│   └── monitoring/nexus.db     # interações e feedback (gerado, fora do Git)
├── src/
│   ├── agents/                 # cadeia, agente com ferramentas, calculadora, validação, contatos
│   ├── nexus_ai/               # API, config, schemas, monitoramento, tracing, logs, OCI, chat web
│   ├── processing/             # extração, limpeza, chunking, recuperação
│   │   └── store/              # embeddings, ChromaDB, reranker, indexação, sync
│   └── maintenance/            # curadoria, avaliação, LLM-juiz, relatórios, experimentos
├── scripts/                    # CLIs de indexação, sync, curadoria, qualidade, avaliação
│   └── experimentos/           # ablação, embeddings, busca híbrida, ajuste do reranker
├── tests/                      # testes (pytest; LLM, modelos e coleções falsos)
├── docs/
│   ├── assets/                 # logo e capturas de tela do README
│   ├── resultados/             # relatórios de avaliação (JSON, Markdown, curva do limiar)
│   ├── adr/                    # decisões de arquitetura (ADRs)
│   ├── ml.md                   # conceitos e conclusões dos experimentos
│   └── artigo-rascunho.md      # rascunho de artigo sobre a validação numérica
├── deploy/                     # compose, Caddyfile, cloud-init e guia da OCI
├── Dockerfile
└── .github/workflows/deploy.yml
```

## ⚙️ Instalação

Pré-requisitos: Python 3.11+ e [uv](https://docs.astral.sh/uv/). Para OCR de PDFs escaneados, instale também o Tesseract (com o pacote de português) e o Poppler. Sem eles, use `--no-ocr`.

```bash
uv sync
```

Crie um arquivo `.env` na raiz:

```dotenv
GROQ_API_KEY=sua_chave_aqui
# GROQ_MODEL=openai/gpt-oss-120b
```

Na primeira execução, os modelos de embeddings e de reranqueamento são baixados do Hugging Face.

> O `requirements.txt` é legado e lista pacotes que não são usados. A fonte das dependências é o `pyproject.toml` (com versões travadas no `uv.lock`).

## ▶️ Uso

### 1. Indexar os documentos

```bash
uv run python scripts/index_documents.py                    # data/documents, recursivo
uv run python scripts/index_documents.py ./outra_pasta --no-recursive --no-ocr
```

A primeira subpasta vira a categoria do documento (`suporte`, `comercial`, `produto`, `privacidade-legal`); arquivos na raiz ficam como `geral`. Reindexar um arquivo substitui os trechos antigos dele.

Arquivos listados em `data/documents/.nexusignore` (um padrão glob por linha) ficam fora do índice. Hoje são a cópia em PDF do FAQ e os arquivos de controle da curadoria (inventário e plano de coleta); os contatos continuam indexados. Com a base atual, a indexação gera 6 arquivos e 64 trechos. A sincronização remove do índice o arquivo que entra na lista; num índice criado sem manifesto (só com `index_documents.py`), apague `data/vector_store/` e indexe de novo.

### 2. Subir a API e o chat

```bash
uv run uvicorn nexus_ai.api:app --host 0.0.0.0 --port 8000
```

- Chat web: `http://localhost:8000/`
- Documentação interativa: `http://localhost:8000/docs`

A primeira pergunta leva cerca de 20 s, por causa do carregamento dos modelos; as seguintes, cerca de 2 s.

### 3. Perguntar pela API

```bash
curl -X POST http://localhost:8000/api/v1/perguntar \
  -H "Content-Type: application/json" \
  -d '{"pergunta": "Quanto custa o plano Pro?", "canal": "chat", "historico": []}'
```

```json
{
  "resposta": "R$ 79,90 por organização/mês (valor fictício de demonstração).",
  "fontes": [
    {
      "arquivo": "02_faq_suporte.md",
      "secao": "Qual é o preço do plano Pro?",
      "localizacao": null,
      "area": "suporte",
      "atualizado_em": "2026-10-21"
    }
  ],
  "usou_rag": true,
  "encontrou_resposta": true,
  "resposta_formatada": "R$ 79,90 por organização/mês ...\n\n**Fontes**\n1. 02_faq_suporte.md — Qual é o preço do plano Pro? · atualizado em 2026-10-21",
  "interacao_id": "3f2c...",
  "trace_id": "9a41..."
}
```

### Endpoints

| Método | Rota | Descrição |
| --- | --- | --- |
| `GET` | `/` | Chat web |
| `GET` | `/health` | Health check (não chama o LLM) |
| `POST` | `/api/v1/perguntar` | `pergunta`, `canal` (`chat`/`email`/`texto`), `historico` (só os 3 últimos turnos são usados). Devolve a resposta, as fontes, o `interacao_id` e o `trace_id` |
| `POST` | `/api/v1/feedback` | `interacao_id`, `avaliacao` (`positivo`/`negativo`), `motivo` opcional. Responde 204, ou 404 se a interação não existir |
| `GET` | `/api/v1/metricas?dias=30` | Taxa de perguntas sem resposta, feedback, latência média/p95, custo e tokens do LLM (bloco `custo`), lacunas da base e respostas mal avaliadas |
| `GET` | `/api/v1/curadoria` | Documentos com revisão vencida, em rascunho, alterados após a revisão ou sem inventário |
| `GET` | `/api/v1/interacoes/{id}/trace` | Trace de uma interação: estágios, tempos, tokens, custo, tentativas e ferramentas usadas |
| `GET` | `/trace?id=` | Página do painel com o trace de uma interação (também aberta pelo link "Trace" de cada resposta) |

Erros de configuração (ex.: sem chave da Groq) devolvem `503`, e falhas do provedor de IA devolvem `502`, sem detalhes internos. Os dois casos ficam registrados no monitoramento.

> ⚠️ `/api/v1/metricas`, `/api/v1/curadoria`, `/api/v1/interacoes/{id}/trace` e `/trace` expõem as perguntas dos usuários e não têm autenticação na aplicação. No deploy, o Caddy exige login nessas rotas. Em outros ambientes, restrinja o acesso.

## 🔧 Manutenção

| Rotina | Comando | O que faz |
| --- | --- | --- |
| Sincronizar o índice | `uv run python scripts/sync_documents.py [--intervalo 60]` | Compara o SHA-256 de cada arquivo com `data/vector_store/manifest.json`, reindexa só os novos ou alterados e remove os apagados. Sem `--intervalo`, roda uma vez (cron/Agendador de Tarefas) |
| Sincronizar dentro da API | `NEXUS_SYNC_INTERVALO_MIN=15` | O mesmo, numa thread da API, usando o índice que responde as perguntas |
| Curadoria | `uv run python scripts/curadoria.py [--prazo-dias 90] [--json]` | Cruza `05_inventario_documental.csv` com os arquivos e lista as pendências por responsável. Sai com código 1 quando há pendências |
| Qualidade | `uv run python scripts/relatorio_qualidade.py [--dias 30] [--json]` | Mesmas métricas de `/api/v1/metricas`, no terminal |
| Avaliar o agente | `uv run --extra avaliacao python scripts/avaliar.py [--sem-llm] [--juiz] [--limiar -3.5]` | Mede recuperação, geração, alucinação e operação no conjunto de avaliação e grava JSON, Markdown e a curva do limiar em `docs/resultados/` (veja [Avaliação](#-avaliação)) |
| Experimentos | `uv run --extra avaliacao python scripts/experimentos/<script>.py` | `ablacao.py`, `embeddings.py [--chunk 500]`, `busca_hibrida.py`, `reranker_gerar_perguntas.py` (chama a Groq) e `reranker_ajuste.py`; relatórios em `docs/resultados/experimentos/` |
| Ver um trace | `GET /trace?id=<interacao_id>` | Linha do tempo dos estágios de uma consulta, com tokens, custo, scores e ferramentas |
| Avaliar modelos | `uv run python scripts/avaliar_modelos.py --modelos <atual> <candidato>` | Roda `data/avaliacao/perguntas.jsonl` com cada modelo e só aprova o candidato se ele não piorar cobertura, conteúdo e respostas fora do escopo, e não tiver erros. Salva o relatório em `data/avaliacao/resultados/` |

**Ciclo de melhoria:**
- Perguntas recorrentes sem resposta ("Lacunas na base" no painel) indicam documentos que faltam.
- Respostas mal avaliadas indicam ajustes no prompt, na recuperação ou no conteúdo.

## 📏 Avaliação

O conjunto `data/avaliacao/perguntas.jsonl` tem 99 casos escritos a partir dos documentos reais: factual (22), numérico (16), fora do escopo (15), limítrofe (14), adversarial (13, com injeção de prompt e pedidos para ignorar as fontes), multi-turno (11) e cálculo (8). Cada linha tem:

| Campo | Uso |
| --- | --- |
| `id`, `categoria` | Identificação e agrupamento nas tabelas |
| `pergunta`, `historico` | Entrada do agente (o histórico simula a conversa anterior) |
| `deve_responder` | `false` para o que não está na base |
| `esperado` | Textos que precisam aparecer na resposta (sem caixa; `79,90` = `79.90`) |
| `proibido` | Textos que não podem aparecer (ex.: o valor pedido por uma injeção) |
| `fontes_esperadas` | `{arquivo, secao}` que contêm a resposta; a seção é comparada por trecho, sem caixa nem acento |

`scripts/avaliar.py` mede cada etapa separadamente:

- **Recuperação** (sem LLM, roda em `--sem-llm`): recall@5 após o reranker e na ordem vetorial, recall@20, MRR, nDCG@5 e a curva de precisão/recall do limiar de relevância. recall@k = fração dos casos com ao menos uma fonte esperada nos k primeiros trechos.
- **Geração:** cobertura, conteúdo, recusa correta fora do escopo e falsos positivos.
- **Alucinação:** rejeição da validação na 1ª tentativa, fallback por validação, respostas com conteúdo proibido e, com `--juiz`, fidelidade julgada por um LLM (prompt versionado em `src/maintenance/prompts/`, veredito salvo por caso).
- **Operação:** latência p50/p95 por etapa (embedding, busca, rerank, LLM, validação), tokens e custo por consulta.

Os relatórios ficam em [`docs/resultados/`](docs/resultados/), com data, commit, modelo, configuração e hash do conjunto. Resultados atuais da recuperação ([relatório](docs/resultados/2026-12-15_baeddf8_recuperacao.md)):

| recall@5 | recall@5 vetorial | recall@20 | MRR | nDCG@5 |
| ---: | ---: | ---: | ---: | ---: |
| 95,4% | 87,7% | 96,9% | 0,855 | 0,838 |

Tirar do índice o PDF duplicado do FAQ e os arquivos de controle subiu o nDCG@5 de 0,799 para 0,838 e zerou os top 5 com o mesmo documento em dois formatos (eram 24,2%), sem perder recall. A curva do limiar confirmou `-3.5`; a justificativa está em [`docs/resultados/README.md`](docs/resultados/README.md).

<p align="center"><img src="docs/resultados/2026-12-22_48058ca_limiar.png" alt="Curva de precisão e recall de 'deve responder' por limiar do reranker, com o limiar atual em -3,5" width="720"></p>

Linha de base da geração com o `openai/gpt-oss-120b` ([relatório](docs/resultados/2026-12-16_2832fbd.md), 99 casos, 0 erros):

| Cobertura | Conteúdo | Respondeu quando devia | Recusa correta | Falsos positivos | Conteúdo proibido | Rejeição 1ª tentativa | Fallback por validação |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 85,9% | 75,0% | 81,5% | 94,1% | 2 de 34 | 0 | 5,1% | 3,8% |

Com a calculadora na cadeia ([relatório](docs/resultados/2026-12-21_db7aacd.md), configuração padrão desde a v0.6): cobertura 87,9%, conteúdo 78,1%, recusa correta 97,1%, 1 falso positivo em 34, 0 conteúdo proibido, rejeição na 1ª tentativa 1,3%, fallback por validação 1,3%, cálculo 62,5%; latência p50 7.215 ms e p95 9.406 ms; US$ 0,000463 por consulta ([ADR 0009](docs/adr/0009-calculadora-na-cadeia.md)).

Com as constantes da conta aceitas no texto ([relatório](docs/resultados/2026-12-22_48058ca.md), configuração padrão desde a v0.6.1): cobertura 89,9%, conteúdo 84,4%, recusa correta 97,1%, 1 falso positivo em 34, 0 conteúdo proibido, rejeição na 1ª tentativa 0%, fallback por validação 0%, cálculo 75,0%; latência p50 6.053 ms e p95 12.761 ms (LLM p95 11.704 ms); US$ 0,000462 por consulta.

Operação na rodada da linha de base: latência total p50 8.107 ms e p95 9.857 ms (LLM p50 7.035 ms, rerank 1.141 ms); 1.087 tokens de entrada e 281 de saída por consulta que chamou o LLM; US$ 0,000440 por consulta e US$ 0,000791 por resposta dada (US$ 0,043513 nos 99 casos). As piores categorias apontam as próximas melhorias: cálculo (cobertura 37,5%, porque a validação numérica rejeita valores calculados) e as falhas de recuperação do arquivo de contatos. A análise caso a caso está em [`docs/resultados/README.md`](docs/resultados/README.md).

### Experimentos de ML (fase 2)

Cada experimento é um script em `scripts/experimentos/`, com relatório em [`docs/resultados/experimentos/`](docs/resultados/experimentos/), a explicação em [`docs/ml.md`](docs/ml.md) e a decisão num ADR em [`docs/adr/`](docs/adr/). Uma mudança só vira padrão se não piorar a recuperação **e** a avaliação completa com a Groq.

| Experimento | Resultado | Decisão |
| --- | --- | --- |
| Tamanho do chunk (500/1000/1500 × top-k × reranker) | Chunk 500 ganhou na recuperação (recall@5 96,9% contra 95,4%), mas respondeu um caso a menos na geração (cobertura 84,8% contra 85,9%) | Fica 1000 ([ADR 0001](docs/adr/0001-tamanho-do-chunk.md)) |
| Busca híbrida (BM25 + RRF) | recall@20 98,5% contra 96,9%, recall@5 empatado em 95,4% | Atrás de `NEXUS_BUSCA_HIBRIDA` ([ADR 0002](docs/adr/0002-busca-hibrida-atras-da-flag.md)) |
| Embeddings (e5-small, bge-m3) | Melhores antes do reranker, nenhum melhor depois dele | Fica o MiniLM ([ADR 0003](docs/adr/0003-modelo-de-embeddings.md)) |
| Reranker ajustado com perguntas sintéticas | Ganhou no conjunto oficial; no teste sintético, MRR 0,905 → 0,863 | Rejeitado por overfitting ([ADR 0004](docs/adr/0004-reranker-ajustado.md)) |

### Agente com ferramentas (fase 3)

Com `NEXUS_AGENTE_FERRAMENTAS=1` ([relatório](docs/resultados/2026-12-21_f6b43aa.md), 99 casos, 0 erros), comparado com a linha de base:

| Modo | Cobertura | Cálculo | Falsos positivos | Conteúdo proibido | Fallback por validação | Chamadas ao LLM | Custo por consulta |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Cadeia sem calculadora (v0.5) | 85,9% | 37,5% | 2 de 34 | 0 | 3,8% | 0,83 | US$ 0,000440 |
| Agente com ferramentas | 88,9% | 62,5% | 2 de 34 | 0 | 0,0% | 1,19 | US$ 0,000645 |

A calculadora resolve três dos casos de cálculo que a validação numérica barrava, sem afrouxar a regra para os outros números. Como o custo subiu, o agente fica atrás da flag ([ADR 0008](docs/adr/0008-agente-com-ferramentas.md)). A latência dessa rodada não é comparável: em 61 casos houve espera por 429 de tokens por minuto do plano gratuito.

A avaliação da geração chama a Groq e roda só localmente, com a `GROQ_API_KEY` do `.env` (`uv run --extra avaliacao python scripts/avaliar.py`). O CI não recebe a chave e os testes continuam sem rede.

No plano gratuito, a Groq limita o `openai/gpt-oss-120b` a 100 requisições por dia, e uma rodada completa (até 2 chamadas por caso, mais o juiz) pode passar disso. Ao receber um 429, do agente ou do juiz, o script para de chamar o LLM e marca os casos restantes como não executados; `--retomar <relatório>.json` reaproveita os casos sem erro (mesmo commit, modelo e conjunto) e roda só os demais. Com `--juiz`, uma resposta que ficou sem veredito também roda de novo. Relatórios com erro não vão para `docs/resultados/`.

## 🔐 Variáveis de ambiente

| Variável | Padrão | Finalidade |
| --- | --- | --- |
| `GROQ_API_KEY` | — | Chave da Groq (obrigatória localmente) |
| `GROQ_MODEL` | `openai/gpt-oss-120b` | Modelo do LLM |
| `NEXUS_MIN_RELEVANCE` | `-3.5` | Score mínimo do reranker (logit) para um trecho virar contexto |
| `NEXUS_BUSCA_HIBRIDA` | desligada | `1`/`true`/`sim` funde a busca vetorial com o BM25 (Reciprocal Rank Fusion) antes do reranker. Desligada porque não melhorou o recall@5 ([docs/ml.md](docs/ml.md)) |
| `NEXUS_CALCULADORA_CADEIA` | `1` | Pede ao LLM as expressões das contas em `calculos`; o código as refaz e aceita o resultado como número derivado só se os operandos estiverem nos trechos. Ligada desde a avaliação completa (cobertura 85,9% → 87,9%, custo +5,2%, [ADR 0009](docs/adr/0009-calculadora-na-cadeia.md)); na v0.6.1 as constantes 1, 12 e 100 usadas numa conta aceita valem também no texto (cobertura 89,9%); `0` desliga |
| `NEXUS_AGENTE_FERRAMENTAS` | desligado | `1`/`true`/`sim` troca a cadeia fixa pelo agente com ferramentas (busca por área, calculadora, contatos). Desligado porque, na avaliação completa, a cobertura subiu de 85,9% para 88,9%, mas o custo por consulta subiu 47% ([ADR 0008](docs/adr/0008-agente-com-ferramentas.md)) |
| `NEXUS_AGENTE_MAX_PASSOS` | `5` | Máximo de chamadas ao LLM por consulta no agente com ferramentas |
| `NEXUS_AGENTE_TIMEOUT_S` | `60` | Tempo máximo de uma consulta no agente com ferramentas |
| `NEXUS_AGENTE_ORCAMENTO_TOKENS` | `12000` | Tokens (entrada + saída) por consulta no agente com ferramentas |
| `NEXUS_LLM_TIMEOUT_S` | `30` | Tempo máximo de cada chamada ao LLM no agente com ferramentas |
| `NEXUS_OTEL_EXPORTADOR` | — (desligado) | `console` ou `otlp` espelha os spans no OpenTelemetry (extra `observabilidade`; o OTLP usa `OTEL_EXPORTER_OTLP_ENDPOINT`). Sem ele, os spans ficam no SQLite e na página `/trace` |
| `NEXUS_LOGS_JSON` | `1` | Logs da aplicação em JSON, uma linha por evento, com `trace_id` e `interacao_id`; `0` desliga |
| `NEXUS_PRECO_ENTRADA_USD_MTOK` / `NEXUS_PRECO_SAIDA_USD_MTOK` | tabela em `config.py` | Preço em USD por milhão de tokens de entrada/saída do modelo configurado. Substituem a tabela interna (hoje só `openai/gpt-oss-120b`); sem elas e fora da tabela, o custo fica desconhecido |
| `NEXUS_ORCAMENTO_DIARIO_USD` | — (desativado) | Teto de gasto diário (UTC) com o LLM. Atingido o teto, as perguntas seguintes recebem o fallback com os contatos, sem chamar o agente, até a virada do dia. Só entra na soma o custo das consultas com preço conhecido |
| `NEXUS_EMBEDDING_MODEL` | `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` | Modelo de embeddings (o mesmo na indexação e na consulta) |
| `NEXUS_RERANKER_MODEL` | `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1` | Cross-encoder |
| `NEXUS_VECTOR_STORE_DIR` | `data/vector_store` | Pasta do ChromaDB e do manifesto |
| `NEXUS_VECTOR_COLLECTION` | `nexus_documents` | Coleção do ChromaDB |
| `NEXUS_DOCUMENTS_DIR` | `data/documents` | Pasta usada pela API (sincronização e curadoria) |
| `NEXUS_MONITORING_DB` | `data/monitoring/nexus.db` | SQLite de interações e feedback |
| `NEXUS_SYNC_INTERVALO_MIN` | `0` (desativado) | Intervalo da sincronização dentro da API |
| `NEXUS_CURADORIA_PRAZO_DIAS` | `90` | Dias até uma revisão vencer |
| `NEXUS_GROQ_SECRET_OCID` | — | Deploy: OCID do segredo da Groq no OCI Vault, usado quando não há `GROQ_API_KEY` |
| `NEXUS_DOCUMENTS_BUCKET` / `NEXUS_DOCUMENTS_PREFIX` | — | Deploy: bucket espelhado em `NEXUS_DOCUMENTS_DIR` (**arquivos locais ausentes no bucket são apagados**) |
| `NEXUS_OCI_AUTH` | *instance principal* | `config` usa `~/.oci/config` |

## ☁️ Deploy na Oracle Cloud

O plano é uma imagem arm64 no OCI Container Registry, rodando numa VM Ampere A1 (Always Free) com Docker Compose e Caddy (HTTPS com Let's Encrypt e login nas rotas de manutenção). Os documentos ficam no Object Storage e a chave da Groq no OCI Vault, lida por *instance principal*. O pipeline do GitHub Actions faz: testes → imagem → sincronização dos documentos → deploy por SSH → health check.

Passo a passo completo em [`deploy/README.md`](deploy/README.md). Os artefatos estão prontos, mas o primeiro deploy ainda não foi executado: nem o build da imagem nem o workflow rodaram, então trate esta seção como projeto, não como sistema em produção.

## 🧪 Testes

```bash
uv run pytest
```

São 216 testes cobrindo extração, chunking, embeddings, ChromaDB, reranqueamento, BM25, recuperação, validação, calculadora, cadeia e agente com ferramentas (com LLM falso), tracing, logs, API, monitoramento, sincronização, curadoria, avaliação, experimentos e integração com a OCI (com clientes falsos). Nenhum teste chama a Groq nem baixa modelos, e o monitoramento usa um banco temporário (`tests/conftest.py`).

O código Python é validado com o [ruff](https://docs.astral.sh/ruff/) (regras em `[tool.ruff]` no `pyproject.toml`):

```bash
uv run ruff check          # lint (--fix corrige o que for seguro)
uv run ruff format         # formatação
```

O chat web (`src/nexus_ai/web/`) é validado com ESLint e Prettier (requer Node 24):

```bash
npm ci
npm run check    # lint + verificação de formatação
npm run format   # aplica a formatação
```

## 📌 Limitações conhecidas

- Nenhum limiar de relevância separa as perguntas limítrofes e adversariais das respondíveis (os scores se sobrepõem de -5,8 a 7,6); elas chegam ao LLM, que é a segunda barreira (`encontrou_resposta=false`).
- A busca com a pergunta anterior só acontece quando a primeira não passa no limiar: numa troca de assunto ela pode trazer trechos do assunto antigo, e numa continuação ambígua a primeira busca pode passar com trechos errados.
- Os contatos viram um único trecho com a tabela inteira, e perguntas como "e-mail do comercial" não o trazem para o top 5.
- As constantes 1, 12 e 100 só valem no texto quando aparecem como operando de uma conta aceita: "12 meses" sem uma conta com 12 continua reprovado. Com `NEXUS_CALCULADORA_CADEIA=0`, a validação volta a rejeitar qualquer valor calculado.
- A validação só confere números: uma afirmação sem número deduzida pelo modelo passa por ela (os 2 falsos positivos da avaliação são desse tipo).
- As avaliações usam o plano gratuito da Groq (100 requisições por dia, limite de tokens por minuto): uma rodada completa pode levar mais de um dia, e a latência medida inclui as esperas por 429.
- O orçamento diário é conferido antes de cada pergunta, sem reservar valor: a consulta que cruza o teto termina normalmente e o gasto pode passar um pouco do limite. Consultas que falham com erro (502) depois de chamar o LLM não têm os tokens registrados.
- O índice e o monitoramento são locais (um único processo e um único worker). Para escalar horizontalmente, seria preciso um banco vetorial e um banco de monitoramento compartilhados.

## 📄 Licença

[Apache 2.0](LICENSE)
