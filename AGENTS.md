# AGENTS.md — Nexus-AI

Assistente RAG em Python: responde perguntas **só** com base nos trechos recuperados de `data/documents/`, cita as fontes a partir dos metadados e, sem informação, devolve fallback com os contatos das áreas. Projeto de portfólio; código, docs, commits e mensagens ao usuário em **português**.

## Onde está o contexto

- `CONTEXT.md` — leia antes de mexer em arquitetura, fluxo do agente, recuperação, deploy ou variáveis de ambiente. Traz o fluxo real de indexação e consulta, as decisões, a calibração do limiar, as dívidas conhecidas e as próximas etapas.
- `README.md` — uso, endpoints e rotinas de manutenção.
- `deploy/README.md` — leia antes de tocar em `Dockerfile`, `deploy/` ou `.github/workflows/deploy.yml`.

O repositório é a fonte da verdade; esses documentos podem estar atrás do código. Quando a arquitetura ou o comportamento mudar, atualize `CONTEXT.md` e `README.md` na mesma mudança.

## Comandos

```bash
uv sync                                              # dependências (pyproject.toml + uv.lock)
uv run pytest                                        # suíte completa
uv run pytest tests/test_agent.py -q                 # um arquivo
uv run python scripts/index_documents.py --no-ocr    # indexa data/documents
uv run uvicorn nexus_ai.api:app --port 8000          # API + chat web
uv run --extra avaliacao python scripts/avaliar.py --sem-llm  # avaliação da recuperação (sem Groq)
uv run ruff check --fix && uv run ruff format        # lint + formatação do Python
npm ci && npm run check                              # ESLint + Prettier do chat web
npm run format                                       # aplica o Prettier
```

Dependências vêm do `pyproject.toml`/`uv.lock`; o `requirements.txt` é legado. Adicione pacotes com `uv add`.

## Mapa

- `src/processing/` — extração, limpeza, chunking, recuperação; `store/` tem embeddings, ChromaDB, reranker, indexação e sync.
- `src/agents/` — `agent.py` (`executar_agente`: recuperação → LLM → validação → fallback), `validation.py`, `contacts.py`, `formatting.py`.
- `src/nexus_ai/` — API FastAPI, `config.py` (todas as variáveis de ambiente), schemas, monitoramento SQLite, OCI, chat web sem build em `web/`.
- `src/maintenance/` — curadoria e avaliação de modelos. `scripts/` são CLIs finas sobre esses módulos.
- Código morto mantido com testes: `agents/document_search.py`, `processing/storage.py`.

## Invariantes

- **Fontes vêm dos metadados dos trechos**, nunca do texto gerado pelo modelo.
- Recuperação, geração e validação ficam separadas. A validação é determinística (citações `[Documento N]` válidas, todo número da resposta presente nos trechos ou na pergunta) e permite **uma** nova geração antes do fallback.
- Sem trecho acima de `NEXUS_MIN_RELEVANCE`, o agente responde o fallback **sem chamar o LLM**.
- Imports de LangChain/LangGraph ficam **dentro** de `get_agent()`: no Windows de desenvolvimento o Smart App Control bloqueia a DLL do `ormsgpack`, e import no topo do módulo quebra a suíte. Modelos e agente carregam sob demanda (`lru_cache`).
- Números publicados no README saem de relatórios gerados por `scripts/avaliar.py` e commitados em `docs/resultados/`; nunca escreva números à mão.
- Testes usam LLM, modelos e coleções falsos: nunca chamam a Groq nem baixam modelos. Mantenha assim em testes novos.
- A API roda com **um único worker** (modelos em memória, thread de sync compartilha o `VectorStore`).
- `data/` é localizado por `Path(__file__).parents[2]`; o container roda a partir de `/app/src` sem instalar o pacote.
- Variável de ambiente nova ou renomeada: atualize `config.py`, `README.md`, `CONTEXT.md`, `deploy/compose.yaml` e `deploy/.env.example` juntos.
- Segredos (`GROQ_API_KEY`, OCIDs) ficam no `.env` ou no OCI Vault, fora do código e da documentação.

## Como trabalhar

- Inspecione o código existente antes de criar ou substituir componentes; prefira mudanças pequenas, cobertas por teste, mantendo a stack atual (ChromaDB, sentence-transformers, Groq via LangChain, FastAPI).
- Só declare testes aprovados depois de rodar `uv run pytest` e ler o resultado. Antes de concluir, rode `uv run ruff check` e `uv run ruff format --check` (Python) e, ao mexer em `src/nexus_ai/web/`, `npm run check`: o CI barra o deploy se o lint ou a formatação falharem. Regras do ruff em `[tool.ruff]` no `pyproject.toml`.
- Commits em português no formato `tipo: descrição` (`feat`, `fix`, `ci`, `docs`, `refactor`, `test`).
- O build da imagem e o deploy na OCI nunca rodaram e não há Docker nem OCI CLI na máquina de desenvolvimento: valide mudanças de deploy com `tests/test_oci_cloud.py` e leitura cuidadosa.
