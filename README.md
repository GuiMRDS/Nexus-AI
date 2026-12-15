# Nexus-AI

Assistente de IA que responde perguntas sobre uma base de documentos usando **RAG** (*Retrieval-Augmented Generation*). Ele só responde com base nos documentos indexados, sempre cita as fontes e, quando não encontra a informação, diz isso e indica a área responsável.

A base de demonstração é a documentação de um SaaS fictício chamado **Nexus_IA**: planos e preços, FAQ de suporte, funcionalidades, política de privacidade e termos de uso. Todos os valores e contatos são demonstrativos.

> Projeto de portfólio com foco em IA aplicada, arquitetura modular e boas práticas: testes automatizados, controle de alucinação, monitoramento e deploy em nuvem.

## ✨ Funcionalidades

- **Ingestão de vários formatos:** PDF (com OCR para páginas escaneadas), DOCX, XLSX/XLSM, PPTX, Markdown, CSV, JSON, HTML e TXT.
- **Busca semântica multilíngue:** embeddings com `paraphrase-multilingual-MiniLM-L12-v2` no ChromaDB.
- **Reranqueamento:** os 20 candidatos da busca vetorial são reordenados por um cross-encoder (`mmarco-mMiniLMv2-L12-H384-v1`), e os 5 melhores viram contexto.
- **Controle de alucinação:**
  - limiar mínimo de relevância;
  - saída estruturada do LLM;
  - validação determinística das citações e dos números (preços, prazos, limites);
  - uma nova tentativa quando a validação falha, e depois fallback.
- **Fontes rastreáveis:** arquivo, seção, página/linhas, área e data de atualização vêm dos metadados reais, nunca do texto do modelo.
- **Conversa com contexto:** perguntas de continuação ("e quantos membros ele permite?") usam os últimos 3 turnos.
- **Formatação por canal:** `chat` (Markdown), `email` ou `texto` (Teams/Slack).
- **Chat web** sem build:
  - indicação clara de que o interlocutor é um agente de IA;
  - fontes de cada resposta;
  - feedback 👍/👎 com motivos;
  - tema claro/escuro e painel de qualidade.
- **Manutenção contínua:** sincronização incremental do índice, curadoria de documentos, métricas de qualidade e avaliação comparativa de modelos.
- **Deploy na Oracle Cloud:** Docker arm64, VM Always Free, Caddy (HTTPS), OCI Vault, Object Storage e CI/CD com GitHub Actions.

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
        │                                    LLM na Groq (saída estruturada)
        ▼                                                   │
 embeddings + metadados ──▶ ChromaDB                        ▼
                                             validação de citações e números
                                              ├─ falhou → gera de novo 1× → fallback
                                              └─ ok → fontes dos metadados + formatação
```

## 🛠️ Tecnologias

| Camada | Tecnologia |
| --- | --- |
| Linguagem e ambiente | Python 3.13 (mínimo 3.11), [uv](https://docs.astral.sh/uv/) |
| API e interface | FastAPI, Uvicorn, HTML/CSS/JS puros |
| LLM | Groq via LangChain (`create_agent` + `langchain-groq`), modelo padrão `openai/gpt-oss-120b` |
| Recuperação | Sentence Transformers (embeddings e cross-encoder), ChromaDB |
| Extração | pypdf, pytesseract + pdf2image, python-docx, openpyxl, python-pptx, BeautifulSoup |
| Dados e validação | Pydantic, SQLite (monitoramento) |
| Testes | pytest, httpx |
| Infraestrutura | Docker, Docker Compose, Caddy, Oracle Cloud (OCIR, Compute A1, Vault, Object Storage), GitHub Actions |

## 📁 Estrutura

```text
Nexus-AI/
├── data/
│   ├── documents/              # base de conhecimento (subpasta = área/categoria)
│   │   ├── comercial/          # 04_planos_precos.csv
│   │   ├── privacidade-legal/  # 03_politica_privacidade.md, 05_termos_de_uso.docx
│   │   ├── produto/            # 01_base_conhecimento.md
│   │   ├── suporte/            # 02_faq_suporte.md e .pdf
│   │   ├── 05_inventario_documental.csv   # usado pela curadoria
│   │   ├── 06_plano_coleta_organizacao.md
│   │   └── 07_contatos_areas.md           # usado no fallback
│   ├── avaliacao/perguntas.jsonl          # conjunto de avaliação de modelos
│   ├── vector_store/           # índice ChromaDB + manifest.json (gerado, fora do Git)
│   └── monitoring/nexus.db     # interações e feedback (gerado, fora do Git)
├── src/
│   ├── agents/                 # agente, validação, contatos, formatação
│   ├── nexus_ai/               # API, config, schemas, monitoramento, OCI, chat web
│   ├── processing/             # extração, limpeza, chunking, recuperação
│   │   └── store/              # embeddings, ChromaDB, reranker, indexação, sync
│   └── maintenance/            # curadoria e avaliação de modelos
├── scripts/                    # CLIs de indexação, sync, curadoria, qualidade, avaliação
├── tests/                      # 108 testes (pytest)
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

A primeira subpasta vira a categoria do documento (`suporte`, `comercial`, `produto`, `privacidade-legal`); arquivos na raiz ficam como `geral`. Reindexar um arquivo substitui os trechos antigos dele. Com a base atual, a indexação gera 9 arquivos e 88 trechos.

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
  "interacao_id": "3f2c..."
}
```

### Endpoints

| Método | Rota | Descrição |
| --- | --- | --- |
| `GET` | `/` | Chat web |
| `GET` | `/health` | Health check (não chama o LLM) |
| `POST` | `/api/v1/perguntar` | `pergunta`, `canal` (`chat`/`email`/`texto`), `historico` (só os 3 últimos turnos são usados). Devolve a resposta, as fontes e o `interacao_id` |
| `POST` | `/api/v1/feedback` | `interacao_id`, `avaliacao` (`positivo`/`negativo`), `motivo` opcional. Responde 204, ou 404 se a interação não existir |
| `GET` | `/api/v1/metricas?dias=30` | Taxa de perguntas sem resposta, feedback, latência média/p95, lacunas da base e respostas mal avaliadas |
| `GET` | `/api/v1/curadoria` | Documentos com revisão vencida, em rascunho, alterados após a revisão ou sem inventário |

Erros de configuração (ex.: sem chave da Groq) devolvem `503`, e falhas do provedor de IA devolvem `502`, sem detalhes internos. Os dois casos ficam registrados no monitoramento.

> ⚠️ `/api/v1/metricas` e `/api/v1/curadoria` expõem as perguntas dos usuários e não têm autenticação na aplicação. No deploy, o Caddy exige login nessas rotas. Em outros ambientes, restrinja o acesso.

## 🔧 Manutenção

| Rotina | Comando | O que faz |
| --- | --- | --- |
| Sincronizar o índice | `uv run python scripts/sync_documents.py [--intervalo 60]` | Compara o SHA-256 de cada arquivo com `data/vector_store/manifest.json`, reindexa só os novos ou alterados e remove os apagados. Sem `--intervalo`, roda uma vez (cron/Agendador de Tarefas) |
| Sincronizar dentro da API | `NEXUS_SYNC_INTERVALO_MIN=15` | O mesmo, numa thread da API, usando o índice que responde as perguntas |
| Curadoria | `uv run python scripts/curadoria.py [--prazo-dias 90] [--json]` | Cruza `05_inventario_documental.csv` com os arquivos e lista as pendências por responsável. Sai com código 1 quando há pendências |
| Qualidade | `uv run python scripts/relatorio_qualidade.py [--dias 30] [--json]` | Mesmas métricas de `/api/v1/metricas`, no terminal |
| Avaliar modelos | `uv run python scripts/avaliar_modelos.py --modelos <atual> <candidato>` | Roda `data/avaliacao/perguntas.jsonl` (15 casos) com cada modelo e só aprova o candidato se ele não piorar cobertura, conteúdo e respostas fora do escopo, e não tiver erros. Salva o relatório em `data/avaliacao/resultados/` |

**Ciclo de melhoria:**
- Perguntas recorrentes sem resposta ("Lacunas na base" no painel) indicam documentos que faltam.
- Respostas mal avaliadas indicam ajustes no prompt, na recuperação ou no conteúdo.

## 🔐 Variáveis de ambiente

| Variável | Padrão | Finalidade |
| --- | --- | --- |
| `GROQ_API_KEY` | — | Chave da Groq (obrigatória localmente) |
| `GROQ_MODEL` | `openai/gpt-oss-120b` | Modelo do LLM |
| `NEXUS_MIN_RELEVANCE` | `-3.5` | Score mínimo do reranker (logit) para um trecho virar contexto |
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

Imagem arm64 no OCI Container Registry, rodando numa VM Ampere A1 (Always Free) com Docker Compose e Caddy (HTTPS com Let's Encrypt e login nas rotas de manutenção). Os documentos ficam no Object Storage e a chave da Groq no OCI Vault, lida por *instance principal*. O pipeline do GitHub Actions faz: testes → imagem → sincronização dos documentos → deploy por SSH → health check.

Passo a passo completo em [`deploy/README.md`](deploy/README.md). Os artefatos estão prontos, mas o primeiro deploy ainda não foi executado.

## 🧪 Testes

```bash
uv run pytest
```

São 108 testes cobrindo extração, chunking, embeddings, ChromaDB, reranqueamento, recuperação, validação, agente (com LLM falso), API, monitoramento, sincronização, curadoria, avaliação e integração com a OCI (com clientes falsos). Nenhum teste chama a Groq nem baixa modelos, e o monitoramento usa um banco temporário (`tests/conftest.py`).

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

- O limiar de relevância foi calibrado com poucas perguntas. Perguntas no limite chegam ao LLM, que é a segunda barreira (`encontrou_resposta=false`).
- A validação numérica pode rejeitar respostas corretas que façam cálculos (ex.: a diferença entre dois preços).
- O FAQ está indexado em PDF e em Markdown, o que duplica as fontes.
- O orçamento diário é conferido antes de cada pergunta, sem reservar valor: a consulta que cruza o teto termina normalmente e o gasto pode passar um pouco do limite. Consultas que falham com erro (502) depois de chamar o LLM não têm os tokens registrados.
- O índice e o monitoramento são locais (um único processo e um único worker). Para escalar horizontalmente, seria preciso um banco vetorial e um banco de monitoramento compartilhados.

## 📄 Licença

[MIT](LICENSE)
