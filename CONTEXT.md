# Nexus-AI — Contexto do Projeto

Documento de continuidade para sessões de desenvolvimento, revisões de código e ferramentas de IA. Descreve o funcionamento real do código, as decisões tomadas, o estado verificado e as pendências. O guia de uso fica no `README.md`, e o de deploy em `deploy/README.md`.

**Última revisão completa do código:** 2026-11-04. **Fase 1 (custo e avaliação):** 2026-12-15.

## 1. Visão geral

O Nexus-AI é um assistente RAG que responde perguntas sobre uma base documental local.

- O agente **só responde com base nos trechos recuperados**, cita as fontes a partir dos metadados e, quando a informação não existe, devolve um fallback com os contatos das áreas.
- A base de demonstração é a documentação de um SaaS fictício chamado **Nexus_IA** (planos, FAQ, produto, privacidade, termos de uso). Preços e contatos são demonstrativos (domínio `.example`).
- Projeto de portfólio, com foco em IA aplicada, arquitetura modular, testes e operação (monitoramento, curadoria, deploy).

Nomenclatura:
- **Nexus-AI** é o repositório/projeto.
- **Nexus_IA** é o produto fictício descrito pelos documentos e o nome do assistente na API e na interface.

## 2. Stack

| Item | Escolha |
| --- | --- |
| Python | `.python-version` = 3.13; `requires-python >= 3.11` |
| Dependências | `pyproject.toml` + `uv.lock` (uv). `requirements.txt` é **legado e desatualizado**: lista pacotes que não são usados (langchain-chroma, pandas, mistune etc.) e não deve ser a referência |
| API | FastAPI + Uvicorn; chat web em HTML/CSS/JS puros (`src/nexus_ai/web/`) |
| LLM | Groq via `langchain-groq`; agente criado com `langchain.agents.create_agent` (LangGraph por baixo, `InMemorySaver`), sem tools, com `response_format=ProviderStrategy(RespostaGerada, strict=True)` (saída estruturada nativa da Groq com decodificação restrita ao schema). Modelo padrão `openai/gpt-oss-120b`, `temperature=0` |
| Embeddings | `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`, normalizados |
| Reranker | `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1` (devolve logits, que podem ser negativos) |
| Banco vetorial | ChromaDB `PersistentClient`, coleção `nexus_documents`, espaço `cosine` |
| Monitoramento | SQLite da biblioteca padrão |
| PyTorch | Só CPU no Linux (índice `pytorch-cpu` em `[tool.uv.sources]`) |
| Extra opcional | `oci` (SDK da Oracle), usado só no deploy |

O pacote é instalado a partir de `src/` com os pacotes `nexus_ai`, `agents`, `processing` e `maintenance`. O pytest usa `pythonpath = ["src"]`. O script `nexus-ai` (`nexus_ai:main`) roda uma pergunta de teste do agente.

## 3. Estrutura e responsabilidades

```text
src/
├── processing/                 # ingestão e recuperação
│   ├── models.py               # ExtractedSection, ExtractedDocument, DocumentChunk
│   ├── extractors.py           # extract_document + SUPPORTED_EXTENSIONS
│   ├── cleaning.py             # clean_text, remove_repeated_edge_lines, clean_markdown
│   ├── chunking.py             # create_chunks / chunk_section
│   ├── metadata.py             # build_document_metadata
│   ├── pipeline.py             # processar_documento (extração → limpeza → chunks)
│   ├── storage.py              # salvar/carregar chunks em JSONL (inspeção; fora do fluxo principal)
│   ├── retrieval.py            # Retriever, RetrievedPassage, montar_contexto_vetorial
│   └── store/
│       ├── embeddings.py       # EmbeddingService (carregamento preguiçoso)
│       ├── reranker.py         # Reranker (cross-encoder, carregamento preguiçoso)
│       ├── vector_store.py     # VectorStore (ChromaDB): upsert, delete_by_source_path, search
│       ├── indexing.py         # index_document, index_directory, category_from_path
│       └── sync.py             # sync_directory (manifesto de hashes)
├── agents/
│   ├── agent.py                # executar_agente: recuperação → LLM → validação → fallback (abre o trace)
│   ├── agente_ferramentas.py   # laço com ferramentas (NEXUS_AGENTE_FERRAMENTAS): limites, backoff
│   ├── ferramentas.py          # schemas e implementação: buscar_documentos, calcular, consultar_contato, responder
│   ├── validation.py           # RespostaGerada, filtrar_por_relevancia, validar_resposta, numeros_derivados
│   ├── contacts.py             # lê a tabela de 07_contatos_areas.md
│   ├── formatting.py           # formatar_resposta por canal
│   └── document_search.py      # busca lexical antiga — NÃO usada pelo agente (mantida com testes)
├── nexus_ai/
│   ├── api.py                  # FastAPI: rotas, registro de interações, thread de sync
│   ├── config.py               # leitura de .env e variáveis (chave, modelo, limiar, sync, bucket)
│   ├── schemas.py              # AskRequest, Turno, AgentResponse, Fonte, FeedbackRequest
│   ├── monitoring.py           # MonitoringStore (SQLite): interações, feedback, métricas, traces
│   ├── tracing.py              # spans por estágio em memória + espelho opcional no OpenTelemetry
│   ├── logs.py                 # logs JSON com trace_id/interacao_id e máscara de dados sensíveis
│   ├── oci_cloud.py            # OCI Vault (segredo) e Object Storage (espelho do bucket)
│   └── web/                    # index.html, styles.css, app.js; trace.html/.css/.js (página /trace)
└── maintenance/
    ├── curadoria.py            # relatorio_curadoria (inventário × arquivos)
    ├── avaliacao.py            # métricas por etapa: recuperação, geração, alucinação, operação
    ├── juiz.py                 # LLM-juiz de fidelidade (opcional) + prompts/juiz_fidelidade_v1.md
    ├── relatorio_avaliacao.py  # JSON, Markdown e PNG em docs/resultados/
    ├── experimentos.py         # índices de experimento, ablação, recalibração do limiar
    └── treino_reranker.py      # perguntas sintéticas, pares com negativos difíceis, treino
scripts/                        # CLIs finas sobre os módulos acima
docs/resultados/                # relatórios de avaliação versionados + README com as decisões
docs/resultados/experimentos/   # relatórios dos experimentos da fase 2
docs/ml.md, docs/adr/           # conceitos e conclusões dos experimentos; decisões (ADRs)
data/treino_reranker/           # perguntas sintéticas, metadados da geração e pares do treino
tests/                          # testes (pytest; LLM, modelos e coleções falsos)
deploy/                         # compose.yaml, Caddyfile, cloud-init.yaml, .env.example, README
```

## 4. Fluxo de indexação

Arquivos envolvidos: `processing/pipeline.py`, `store/indexing.py` e `store/sync.py`.

1. **Descoberta:** `index_directory` / `sync_directory` usam `arquivos_indexaveis` (`indexing.py`): percorrem a pasta (recursiva por padrão), filtram por `SUPPORTED_EXTENSIONS` (`.pdf .docx .xlsx .xlsm .pptx .md .markdown .csv .json .html .htm .txt`) e descartam os padrões glob de `<raiz>/.nexusignore` (caminho relativo ou só o nome; `#` = comentário). Hoje ficam fora a cópia em PDF do FAQ, o inventário e o plano de coleta.
2. **Categoria:** `category_from_path` usa a primeira subpasta abaixo da raiz (`suporte`, `comercial`, `produto`, `privacidade-legal`). Arquivos na raiz ficam como `geral`.
3. **Extração** (`extractors.py`): cada formato vira uma lista de `ExtractedSection(text, location_type, location, section_title)`.

   | Formato | Como é dividido |
   | --- | --- |
   | PDF | Por página (`page`), com OCR (pytesseract + pdf2image, `por+eng`, 250 dpi) quando a página tem menos de 20 caracteres de texto e `enable_ocr=True`. Sem Tesseract/Poppler, o OCR falha com erro claro |
   | Markdown | Por título (`section`, com `section_title`) |
   | CSV | Um bloco `rows` com "Linha N — coluna: valor; …" |
   | XLSX | Por aba (`sheet`), uma linha por registro |
   | PPTX | Por slide (`slide`), incluindo tabelas e notas do apresentador |
   | DOCX | Por título (estilos Heading/Título), com tabelas em blocos `table` |
   | JSON | Achatado em caminhos |
   | HTML / TXT | Texto |

   Também são lidos autor e datas internas, quando o formato tem essas propriedades.
4. **Limpeza** (`cleaning.py`):
   - Em PDFs, remove as linhas repetidas no topo e no rodapé de metade ou mais das páginas.
   - Em todos os formatos, normaliza os espaços e remove as linhas que são só número de página.
   - O Markdown é convertido em texto legível.
5. **Chunking** (`chunking.py`):
   - Seções consecutivas com a mesma localização e o mesmo título são agrupadas, mas nunca cruzam página, slide ou aba.
   - Cortes de até 1000 caracteres (limite estrito), com 100 de sobreposição, preferindo quebras de parágrafo e de frase.
   - Metadados com `None` são removidos, porque o Chroma não os aceita.
6. **Metadados por chunk:**
   - origem: `source_file`, `source_path`, `file_type`, `category`;
   - datas: `file_created_at`, `file_modified_at`;
   - posição: `section_title`, `section_index`, `chunk_index`, `location_type`/`location` (e `page`/`slide`/`sheet`/`section`);
   - quando existirem: `document_author`, `document_created_at`, `document_modified_at`.
7. **Gravação** (`vector_store.py`):
   - `index_document` primeiro chama `delete_by_source_path`, para remover a versão antiga do arquivo.
   - Depois faz `upsert_chunks`, com o ID estável `sha256(source_path|chunk_index|texto)`.
8. **Sincronização incremental** (`sync.py`):
   - O `manifest.json` em `NEXUS_VECTOR_STORE_DIR` guarda o SHA-256 de cada arquivo.
   - Os arquivos novos ou alterados são reindexados, e os apagados são removidos do índice.
   - Se um arquivo falhar, a entrada antiga continua no manifesto e ele é tentado de novo na próxima execução.
   - Entradas de outras pastas no mesmo manifesto não são tocadas.
   - Um arquivo que entra no `.nexusignore` some da descoberta e é removido do índice como se tivesse sido apagado. Isso depende do manifesto: num índice criado só por `index_directory`, é preciso recriar o índice.
   - `source_path` e as chaves do manifesto são caminhos **absolutos**. Mover o repositório faz o sync tratar tudo como novo e duplicar os trechos (aconteceu em 2026-12-15, quando a pasta ganhou o nível `IA\`). No container o caminho é fixo (`/app/data`).

Última indexação registrada (2026-12-15): 6 arquivos, 64 chunks e 0 erros (os 5 de conteúdo mais os contatos). Antes do `.nexusignore` eram 9 arquivos e 88 chunks.

## 5. Fluxo de consulta (agente)

Função: `executar_agente(pergunta, historico)` em `src/agents/agent.py`.

1. **Recuperação** (`_recuperar`):
   - Chama `Retriever.retrieve(pergunta, limit=5, candidate_limit=20)`: embedding da pergunta, 20 vizinhos no Chroma (aceita filtro `where`), reranqueamento e top 5.
   - Com `NEXUS_BUSCA_HIBRIDA`, os 20 vizinhos são fundidos com os 20 primeiros do BM25 (`processing/lexical.py`, índice refeito quando os IDs da coleção mudam) por Reciprocal Rank Fusion (k = 60), e os 20 primeiros da fusão vão para o reranker.
   - Aplica `filtrar_por_relevancia` com `NEXUS_MIN_RELEVANCE` (padrão `-3.5`).
   - Se nada passar do limiar **e** houver histórico, tenta de novo com `"<pergunta anterior> <pergunta atual>"`. Isso cobre perguntas de continuação sem puxar o assunto antigo quando o usuário muda de tema.
2. **Sem trechos relevantes:** responde com `resposta_sem_informacao()` **sem chamar o LLM**.
3. **Geração** (`_gerar`):
   - O prompt de sistema (em `get_agent`, com cache por processo) restringe o modelo aos trechos, proíbe conhecimento externo e pede que valores sejam preservados.
   - A mensagem do usuário traz a conversa anterior (marcada como "não é fonte"), a pergunta e os trechos numerados `[Documento N]`, montados por `montar_contexto_vetorial` com arquivo, seção, localização, área e data.
   - A saída é `RespostaGerada { resposta, encontrou_resposta, documentos_citados }`, pedida em modo strict: o schema tem todos os campos em `required`, sem `default` e com `additionalProperties: false` (`_schema_estrito` em `validation.py`).
   - Saída fora do formato (`StructuredOutputError` do LangChain, detectado pelo nome da classe, ou JSON que não valida) vira `SaidaInvalida` e conta como problema da 1ª tentativa, com a mensagem `PROBLEMA_FORMATO`. Outros erros do LLM continuam subindo (502 na API).
4. **Validação** (`validar_resposta`, determinística):
   - Uma resposta afirmativa precisa citar números `N` válidos.
   - Todo número da resposta precisa aparecer nos trechos citados, na pergunta atual ou no resultado de uma conta aceita pela calculadora (ver abaixo). A comparação ignora `.` e `,` e zeros à esquerda, e referências "Documento N" não contam.
   - Se houver problemas (de validação ou de formato), o LLM gera de novo **uma vez**, recebendo a lista de problemas.
5. **Fallback:** acontece se a nova geração falhar de novo (motivo `validacao`, ou `saida_invalida` se o formato veio errado) ou se `encontrou_resposta=false`. A resposta é "Não encontrei essa informação nos documentos disponíveis.", seguida de um aviso de possível fora de escopo e da lista de contatos de `data/documents/07_contatos_areas.md` (`carregar_contatos`).
6. **Fontes:** montadas pelo código a partir dos metadados dos trechos citados, sem duplicatas: `arquivo`, `secao`, `localizacao` ("página 2", "linhas 2-5"…), `area` e `atualizado_em` (AAAA-MM-DD de `file_modified_at`).
7. **API:** registra a interação (com `trace_id` e os spans), adiciona `resposta_formatada` (`formatting.py`: `chat` = Markdown com "**Fontes**"; `email` = saudação e assinatura; `texto` = sem Markdown) e o `interacao_id`.

**Calculadora na cadeia** (`NEXUS_CALCULADORA_CADEIA`, ligada por padrão desde 2026-12-21, ADR 0009): o schema vira `RespostaComCalculos`, com `calculos: list[str]` (obrigatório no modo strict, vazio se não houve conta), e o prompt pede a expressão de cada valor calculado. Em `_validar`, `calculos_da_resposta` refaz cada expressão com `ferramentas.calcular` e passa os resultados a `validar_resposta` como números derivados, com a mesma regra do agente (operandos nos trechos citados, na pergunta, em outra conta aceita ou 1/12/100). Uma expressão recusada pela calculadora só é apontada na nova tentativa quando a validação já falhou. As contas aparecem em `Diagnostico.ferramentas` como `calcular`. Desde a v0.6.1 (2026-12-22, `48058ca`), as constantes 1, 12 e 100 usadas como operando de uma conta aceita também valem no texto ("79,90 × 12 meses"); soltas, sem conta, continuam sem respaldo (`CONSTANTES_CALCULO` em `validation.py`).

**Agente com ferramentas** (`NEXUS_AGENTE_FERRAMENTAS`, desligado por padrão; `agents/agente_ferramentas.py`):
- Os passos 1 e 2 são os mesmos: sem trecho acima do limiar, fallback sem chamar o LLM.
- Depois, o `ChatGroq` com `bind_tools(..., tool_choice="required")` chama uma ferramenta por passo: `buscar_documentos(consulta, area?)` (o mesmo `Retriever`, com `where={"category": area}` e o mesmo limiar; os trechos novos continuam a numeração `[Documento N]`), `calcular(expressao)` (aritmética com `ast`, só números e `+ - * / **`, porcentagem vira `/100`, sem `eval`), `consultar_contato(area)` (a linha de `07_contatos_areas.md` vira um trecho citável) e `responder(...)` (mesmo schema de `RespostaGerada`).
- `responder` passa pela mesma `validar_resposta`, com um acréscimo: o resultado de uma conta vira **número derivado** permitido só se todos os operandos têm respaldo nos trechos citados, na pergunta, em outra conta aceita ou nas constantes 1, 12 e 100 (`numeros_derivados`). Números fora disso continuam reprovando (dívida 2). Reprovada, o agente recebe os problemas como resultado da ferramenta e tem uma nova chance; reprovada de novo, fallback.
- Uma chamada de ferramenta inválida (400 `tool_use_failed` da Groq: nome inexistente ou JSON quebrado) conta como falha de formato: uma nova chance com a lista de nomes válidos e, na segunda, fallback `saida_invalida`.
- Limites por consulta: `NEXUS_AGENTE_MAX_PASSOS` chamadas ao LLM, `NEXUS_AGENTE_TIMEOUT_S` no total, `NEXUS_LLM_TIMEOUT_S` por chamada e `NEXUS_AGENTE_ORCAMENTO_TOKENS`. Estourou, fallback com `limite_passos`, `tempo_esgotado` ou `orcamento_tokens`.
- 429, 5xx, timeout e falha de conexão da Groq ganham até 3 tentativas com backoff exponencial (1 s, 2 s, com até 25% de jitter, ou o `retry-after` da resposta se for maior) dentro do prazo total; o cliente da Groq fica com `max_retries=0`. Erros permanentes sobem (502 na API).

**Tracing** (`nexus_ai/tracing.py`): `executar_agente` abre um trace com o span raiz `consulta`; há spans `recuperacao` (com `embedding`, `busca`, `lexical`, `rerank` medidos no `Retriever`; atributos: candidatos, score máximo, quinto score, quantos acima do limiar), `llm` (tokens, custo, tentativas, ferramentas pedidas), `ferramenta.<nome>` e `validacao` (aprovada, problemas). Os spans ficam em `Diagnostico.spans`, o `trace_id` volta no JSON e ambos vão para o SQLite. Com `NEXUS_OTEL_EXPORTADOR=console|otlp`, cada span também vira um span do OpenTelemetry com o mesmo `trace_id`.

Modelos e agente são carregados sob demanda, com `lru_cache` em `get_agent` e `get_retriever`. A API importa o agente só na primeira pergunta, então os testes da API não carregam modelos.

**Calibração do limiar** (2026-12-15, 99 casos, modelos reais; detalhes em `docs/resultados/README.md`):
- score máximo das perguntas que devem ser respondidas: -5,83 a 10,92; das que não devem: -6,98 a 7,58. Limítrofes e adversariais usam o vocabulário do domínio, então nenhum limiar as separa;
- `-3.5` foi mantido por ser o joelho da curva (precisão 76,9%, recall 92,3%, F1 0,839). Subir para -3,0 barra 1 caso válido para barrar só 2 indevidos; baixar para -6,0 manda 13 indevidos a mais ao LLM. Baixar só com a avaliação completa provando que os falsos positivos não pioram.

## 6. API e interface

Rotas (`src/nexus_ai/api.py`; a versão do FastAPI vem de `nexus_ai.__version__`):

| Rota | Comportamento |
| --- | --- |
| `GET /` | `web/index.html`. Os estáticos ficam em `/static` |
| `GET /health` | `{"status":"ok","service":"nexus-ai","version":"…"}` (`nexus_ai.__version__`, mostrada na barra lateral do chat). Não toca no LLM |
| `POST /api/v1/perguntar` | `AskRequest`: `pergunta` 1–4000 caracteres, com espaços removidos; `canal`; `historico` truncado para os 3 últimos `Turno`. `ValueError` vira **503** (configuração) e as demais exceções viram **502**. Erros também são registrados. Com `NEXUS_ORCAMENTO_DIARIO_USD` atingido (`custo_do_dia` ≥ teto), responde `resposta_sem_informacao("orcamento")` sem executar o agente; um valor inválido na variável vira 503 e uma falha ao ler o SQLite é logada e ignorada |
| `POST /api/v1/feedback` | `positivo`/`negativo` e `motivo` opcional (até 500). Responde 204, ou 404 se a interação não existir. Reenviar substitui o feedback anterior |
| `GET /api/v1/metricas?dias=` | `MonitoringStore.metricas`, com `dias` entre 1 e 365 |
| `GET /api/v1/curadoria` | `relatorio_curadoria(NEXUS_DOCUMENTS_DIR)` |
| `GET /api/v1/interacoes/{id}/trace` | `MonitoringStore.obter_trace`: pergunta, latência, tokens, custo, `trace_id` e o trace gravado (modo, tentativas, spans, ferramentas). 404 se a interação não existe |
| `GET /trace?id=` | `web/trace.html`: cartões de resumo, linha do tempo dos spans com os atributos no hover, tabela de ferramentas e tabela dos spans |

Monitoramento (`monitoring.py`):
- Tabelas `interacoes` (pergunta, resposta, encontrou/usou_rag, fontes em JSON, latência, modelo, canal, erro) e `feedback`.
- As métricas calculam total, respondidas, sem resposta, erros, taxa sem resposta, latência média/p95, feedback, série por dia, perguntas recorrentes sem resposta e respostas mal avaliadas.
- Custo: `api._registrar` grava, a partir do `Diagnostico` da resposta, tokens de entrada/saída, chamadas ao LLM, motivo do fallback e `custo_usd = config.calcular_custo_usd(...)` (preço da tabela `PRECOS_GROQ_USD_MTOK` ou de `NEXUS_PRECO_*_USD_MTOK`; `NULL` quando o preço é desconhecido ou inválido). As métricas trazem um bloco `custo` (total, médio, por resposta, tokens médios, bloqueadas por orçamento, economia estimada com os fallbacks sem LLM).
- Trace: colunas `trace_id` e `trace` (JSON com modo, tentativas ao LLM, spans e ferramentas).
- Falhas de registro são apenas logadas e nunca derrubam a resposta.
- Logs (`logs.py`): com `NEXUS_LOGS_JSON` (padrão ligado), o logger `nexus_ai` escreve uma linha JSON por evento com `trace_id` e `interacao_id`. Cada consulta gera o evento `consulta` (canal, tamanho da pergunta, latência, modo, motivo do fallback, tokens, ferramentas). A pergunta não vai para o log, e `mascarar` troca a chave da Groq, OCIDs, e-mails, CPFs e números de cartão por `[removido]`.

Thread de sincronização: com `NEXUS_SYNC_INTERVALO_MIN > 0`, o `lifespan` inicia uma thread daemon que, a cada intervalo:
1. espelha o bucket da OCI, se `NEXUS_DOCUMENTS_BUCKET` estiver definido;
2. roda `sync_directory` com o **mesmo** `VectorStore` do `Retriever`.

Interface (`web/`):
- Usa `sessionStorage` para guardar a conversa e envia as 3 últimas trocas respondidas como `historico`.
- Mostra o selo "Agente de IA · não é uma pessoa" e as fontes de cada resposta.
- Cada resposta tem um link "Trace" para `/trace?id=<interacao_id>`.
- Tem 👍/👎 com motivos rápidos e comentário, painel de qualidade (indicadores, custo do LLM a partir do bloco `custo` das métricas, volume, lacunas, curadoria), tema claro/escuro e layout para celular.
- O CSS cita referências visuais (AETHEREAL, VITALIS, Monotone, KINETIC/ONYX) de uma pasta `design-system/` que **não está versionada no repositório**.
- Validação manual de 2026-10-28: screenshots nos temas claro e escuro, em 1440px e 390px.

## 7. Manutenção

- `maintenance/curadoria.py`: cruza `05_inventario_documental.csv` (colunas `document_id`, `source_path` com `;` para vários arquivos, `last_reviewed` em DD/MM/AAAA ou ISO, `curation_status`, `owner_role`…) com os arquivos indexáveis. Aponta:
  - revisão vencida (`NEXUS_CURADORIA_PRAZO_DIAS`, padrão 90);
  - status diferente de "Aprovado…";
  - arquivo alterado depois da revisão;
  - arquivo ausente;
  - arquivo sem inventário (os do `.nexusignore` não contam, porque não estão no índice; ainda contam para conferir se um registro tem arquivo).
- `maintenance/avaliacao.py`:
  - `data/avaliacao/perguntas.jsonl`: 99 casos com `id`, `categoria` (7: factual, numerico, calculo, multi_turno, fora_do_escopo, limitrofe, adversarial), `pergunta`, `deve_responder`, `esperado`, `proibido`, `fontes_esperadas` (`{arquivo, secao}`) e `historico`; linhas com `//` são ignoradas;
  - **recuperação** (`avaliar_recuperacao`, sem LLM): reproduz `_recuperar` do agente com um `Buscador` (`buscar_no_indice` no real, fake nos testes) e mede recall@5 (reranker e ordem vetorial), recall@20, MRR, nDCG@5 (ideal sobre os 20 candidatos) e top 5 com o mesmo documento em dois formatos. `score_decisao` = maior score entre a busca da pergunta e a busca com histórico; `curva_limiar` usa esse valor;
  - **geração** (`avaliar`): cobertura, conteúdo, recusa correta, falsos positivos, `proibido`, e do `Diagnostico`: rejeição na 1ª tentativa, fallback por validação, tokens, custo e tempos por etapa (p50/p95). `juiz` opcional (`maintenance/juiz.py`, prompt versionado com hash no relatório); falha do juiz não interrompe;
  - ao receber um 429 (limite do provedor, no agente ou no juiz), `avaliar` para de chamar o LLM e marca os casos restantes com erro; `anteriores` (`--retomar <json>`) reaproveita os casos sem erro (com juiz, só as respostas que já têm veredito) de um relatório do mesmo commit, modelo e conjunto (o relatório registra `retomado_de`). No plano gratuito da Groq, o `gpt-oss-120b` tem 100 requisições por dia;
  - `usando_modelo` troca `GROQ_MODEL` temporariamente e limpa o cache do agente;
  - `candidato_aprovado` exige cobertura e conteúdo maiores ou iguais aos da referência, falsos positivos menores ou iguais e zero erros.
- `maintenance/relatorio_avaliacao.py`: grava `docs/resultados/AAAA-MM-DD_<commit>[_recuperacao].{json,md}` e `_limiar.png` (matplotlib, extra `avaliacao`). O commit leva `-sujo` se houver alterações não commitadas.
- Scripts: `index_documents.py`, `sync_documents.py` (`--intervalo`), `curadoria.py` (sai com 1 se houver pendências), `relatorio_qualidade.py`, `avaliar.py` (`--sem-llm`, `--juiz`, `--modelo`, `--limiar`, `--rotulo`), `avaliar_modelos.py` (comparação de modelos; salva em `data/avaliacao/resultados/`, fora do Git).
- A avaliação com o LLM roda só localmente (chave no `.env`); por decisão do mantenedor, a chave da Groq não vai para o GitHub Actions.
- Experimentos (`maintenance/experimentos.py`, `scripts/experimentos/`, extra `avaliacao`; nenhum chama a Groq, exceto a geração de perguntas sintéticas): `construir_indice` indexa os documentos numa coleção nova em `data/experimentos/` (fora do Git) com o modelo e o chunk pedidos; `ablacao.py`, `embeddings.py` (`--chunk`), `busca_hibrida.py`, `reranker_gerar_perguntas.py` (qwen, prompt `prompts/gerar_perguntas_v1.md`, descarta perguntas com cosseno ≥ 0,85 contra a avaliação) e `reranker_ajuste.py` (pares com até 4 negativos difíceis, divisão 70/15/15 por trecho, treino BCE num laço de PyTorch, pesos em `data/modelos/`, fora do Git). O laço é manual porque o `CrossEncoderTrainer` exige o pacote `datasets`, que importa o pandas, cuja DLL o Smart App Control bloqueia nesta máquina.

## 8. Configuração (variáveis de ambiente)

O `.env` é carregado em `nexus_ai/config.py` com `load_dotenv()`.

| Variável | Padrão | Onde é lida |
| --- | --- | --- |
| `GROQ_API_KEY` | — | `config.get_groq_api_key` (tem prioridade sobre o Vault) |
| `GROQ_MODEL` | `openai/gpt-oss-120b` | `config.get_groq_model` |
| `NEXUS_PRECO_ENTRADA_USD_MTOK` / `NEXUS_PRECO_SAIDA_USD_MTOK` | tabela `PRECOS_GROQ_USD_MTOK` | `config.get_precos_usd_mtok` → `calcular_custo_usd` (cada uma substitui só o seu lado da tabela; as duas juntas valem para qualquer modelo) |
| `NEXUS_ORCAMENTO_DIARIO_USD` | — (desativado; zero também desativa) | `config.get_orcamento_diario_usd` → `api._orcamento_esgotado` |
| `NEXUS_MIN_RELEVANCE` | `-3.5` | `config.get_min_relevance` |
| `NEXUS_BUSCA_HIBRIDA` | desligada | `config.get_busca_hibrida` → `agent.get_retriever` → `Retriever(busca_hibrida=...)` |
| `NEXUS_CALCULADORA_CADEIA` | ligada (`0` desliga) | `config.get_calculadora_cadeia` → `agent.esquema_resposta` (schema `RespostaComCalculos`) e `agent._validar` (`calculos_da_resposta`) |
| `NEXUS_AGENTE_FERRAMENTAS` | desligado | `config.get_agente_ferramentas` → `agent.executar_agente` (escolhe a cadeia ou `agente_ferramentas`) |
| `NEXUS_AGENTE_MAX_PASSOS` / `NEXUS_AGENTE_TIMEOUT_S` / `NEXUS_AGENTE_ORCAMENTO_TOKENS` | `5` / `60` / `12000` | `config.get_agente_*` → `agente_ferramentas.executar_agente_ferramentas` |
| `NEXUS_LLM_TIMEOUT_S` | `30` | `config.get_llm_timeout_s` → `agente_ferramentas.get_llm_ferramentas` (timeout do `ChatGroq`) |
| `NEXUS_OTEL_EXPORTADOR` | — | `config.get_otel_exportador` → `tracing._tracer_otel` (`console` ou `otlp`; OTLP lê `OTEL_EXPORTER_OTLP_ENDPOINT`) |
| `NEXUS_LOGS_JSON` | `1` | `config.get_logs_json` → `logs.configurar_logs` |
| `NEXUS_SYNC_INTERVALO_MIN` | `0` | `config.get_sync_interval_minutes` |
| `NEXUS_DOCUMENTS_DIR` | `data/documents` | `api.py` |
| `NEXUS_DOCUMENTS_BUCKET` / `NEXUS_DOCUMENTS_PREFIX` | — | `config.get_documents_bucket` |
| `NEXUS_GROQ_SECRET_OCID` | — | `config.get_groq_api_key` → `oci_cloud.ler_segredo` |
| `NEXUS_OCI_AUTH` | *instance principal* | `oci_cloud._auth` (`config` = `~/.oci/config`) |
| `NEXUS_EMBEDDING_MODEL` | MiniLM multilíngue | `store/embeddings.py` |
| `NEXUS_RERANKER_MODEL` | mmarco cross-encoder | `store/reranker.py` |
| `NEXUS_VECTOR_STORE_DIR` | `data/vector_store` | `store/vector_store.py` (também é a pasta do manifesto) |
| `NEXUS_VECTOR_COLLECTION` | `nexus_documents` | `store/vector_store.py` |
| `NEXUS_MONITORING_DB` | `data/monitoring/nexus.db` | `monitoring.py` |
| `NEXUS_CURADORIA_PRAZO_DIAS` | `90` | `maintenance/curadoria.py` |

Observações:
- `contacts.py`, `curadoria.py` (padrão) e `avaliacao.py` localizam `data/` a partir da raiz do projeto (`Path(__file__).parents[2]`). Por isso o container roda o código a partir de `/app/src`, sem instalá-lo.
- A chave da Groq nunca deve ir para o código, o Git ou a documentação.

## 9. Deploy (OCI)

Guia completo em `deploy/README.md`. Resumo:

- **Imagem** (`Dockerfile`):
  - `python:3.13-slim` com Tesseract (por) e Poppler;
  - `uv sync --frozen --no-dev --extra oci --extra observabilidade`;
  - os dois modelos são baixados no build, com `HF_HUB_OFFLINE=1` em runtime;
  - usuário `nexus`, volume `/app/data`, HEALTHCHECK em `/health`;
  - **um único worker**, porque os modelos ficam em memória e a thread de sync compartilha o índice.
- **Infraestrutura:**
  - VM `VM.Standard.A1.Flex` (Always Free) com `deploy/compose.yaml`;
  - Caddy com HTTPS e `basic_auth` em `/api/v1/metricas*`, `/api/v1/curadoria*`, `/api/v1/interacoes*`, `/trace*`, `/docs*`, `/redoc*` e `/openapi.json`;
  - `cloud-init.yaml` instala o Docker e libera as portas 80/443 no iptables.
- **Segredos e documentos:**
  - a chave da Groq fica no OCI Vault e é lida por *instance principal*;
  - os documentos ficam no Object Storage e `baixar_documentos` os espelha por MD5;
  - um bucket vazio não apaga a pasta local, e objetos fora da pasta são ignorados.
- **CI/CD** (`.github/workflows/deploy.yml`):
  - em pull request roda os testes e os linters: `ruff check` + `ruff format --check` no job de testes e, no job `lint`, `npm run lint` + `npm run format:check` (ESLint e Prettier só em `src/nexus_ai/web/`);
  - na `main`: testes e lint → imagem arm64 no OCIR (runner ARM nativo) + `oci os object sync --delete` dos documentos → deploy por SSH (troca a tag em `.env`, `compose pull`/`up`) → health check com 30 tentativas.
- **Estado:** os artefatos foram escritos e testados com fakes (`tests/test_oci_cloud.py`), mas **o build e o deploy nunca foram executados**. Não há Docker nem OCI CLI na máquina de desenvolvimento.

Ponto de atenção: o `.nexusignore` precisa chegar ao bucket pelo `oci os object sync` do CI para que a API também deixe o PDF do FAQ e os arquivos de controle fora do índice. Confirmar no primeiro deploy que o arquivo aparece no bucket (`oci os object list`).

Ponto de atenção: em produção, o painel de qualidade do chat chama `/api/v1/metricas` e `/api/v1/curadoria`, que o Caddy protege. O navegador vai pedir o login de manutenção para abrir o painel. Isso é esperado, mas vale confirmar a experiência no primeiro deploy.

## 10. Testes

```powershell
uv run pytest
```

São 218 testes em 22 arquivos:

| Arquivo | Testes |
| --- | ---: |
| ferramentas | 26 |
| api | 23 |
| agente_ferramentas | 18 |
| config | 18 |
| agent | 17 |
| avaliacao | 17 |
| observabilidade | 12 |
| retrieval | 9 |
| validation | 9 |
| oci_cloud | 8 |
| treino_reranker | 8 |
| contacts_formatting | 7 |
| maintenance | 7 |
| sync | 7 |
| lexical | 6 |
| processing | 6 |
| embeddings | 5 |
| experimentos | 4 |
| document_search | 3 |
| indexing | 3 |
| reranker | 3 |
| vector_store | 2 |

Eles usam modelos, coleções e LLM falsos, e nenhum chama a Groq ou baixa modelos. `tests/conftest.py` aponta `NEXUS_MONITORING_DB` para uma pasta temporária.

Histórico de execuções:
- **2026-10-29:** 93/93 passaram.
- **2026-11-04, máquina Windows de desenvolvimento:** a política de Controle de Aplicativo do Windows (Smart App Control/WDAC) bloqueia a DLL do `ormsgpack`, uma dependência do LangGraph (`ImportError: DLL load failed while importing ormsgpack`).
  - Antes da correção, isso quebrava `tests/test_agent.py` e `test_maintenance.py::test_usando_modelo_restaura_variavel`, porque `agents/agent.py` importava LangChain/LangGraph no topo do módulo.
  - Correção: esses imports passaram para dentro de `get_agent()`. Agora **93/93 passam**.
  - O bloqueio continua no ambiente: a API real não consegue chamar o LLM nessa máquina até a DLL ser liberada (ou o Smart App Control desativado), ou até o projeto rodar no WSL/Docker.
- **2026-12-15:** 130/130 passaram. O `ormsgpack` voltou a importar nesta máquina, então o agente real e a avaliação completa rodam localmente.
- **2026-12-22:** 218/218 passaram.

Validações manuais (2026-10-28, com os modelos reais e a Groq):
- Perguntas cobertas foram respondidas com as fontes corretas: limites do Gratuito, preço do Pro, prazo de suporte, contato comercial e dados pessoais coletados.
- Perguntas fora do escopo caíram no fallback: férias, imposto de renda, capital da Austrália.
- O contexto funcionou: "E quantos membros ele permite?", depois de uma pergunta sobre o Empresarial, foi respondida com "Até 100 membros".
- Latência: cerca de 20 s na primeira pergunta e cerca de 2 s nas seguintes.

## 11. Estado atual

### Implementado e verificado
- Pipeline de extração, limpeza e chunking para 12 extensões, com OCR.
- Indexação vetorial (ChromaDB) com categoria pela pasta e substituição dos trechos antigos.
- Recuperação com reranqueamento e limiar de relevância.
- Agente com saída estruturada, validação de citações e números, uma nova tentativa, fallback com contatos, fontes vindas dos metadados e uso do histórico.
- API, chat web, feedback, métricas e curadoria.
- Sincronização incremental (script ou thread), relatório de qualidade e avaliação de modelos.
- Rastreamento de tokens e custo por consulta, orçamento diário (fase 1.1).
- Avaliação por etapa com 99 casos; linha de base da recuperação e calibração do limiar em `docs/resultados/` (recall@5 95,4%, MRR 0,855, nDCG@5 0,838).
- Linha de base da geração (2026-12-16, `2832fbd`, `gpt-oss-120b`): cobertura 85,9%, conteúdo 75,0%, recusa correta 94,1%, 2 falsos positivos em 34, 0 respostas com conteúdo proibido, 0 erros; US$ 0,000440 por consulta.
- Experimentos da fase 2 (2026-12-16/17; `scripts/experimentos/`, `docs/ml.md`, ADRs 0001–0004): ablação de chunk/top-k/reranker, comparação de embeddings, busca híbrida (atrás de `NEXUS_BUSCA_HIBRIDA`) e ajuste fino do reranker. Nenhuma mudança virou padrão: o chunk 500 perdeu 1 caso na avaliação completa (cobertura 84,8% × 85,9%), o reranker ajustado piorou no teste sintético, e os embeddings e a busca híbrida não melhoraram o recall@5 final.
- Agente com ferramentas, tracing (span por estágio, `trace_id` no SQLite, painel `/trace`, OpenTelemetry opcional) e logs JSON mascarados (fase 3). Avaliação completa do agente (2026-12-21, `f6b43aa`, ADR 0008): cobertura 88,9% (cálculo 62,5%), 2 falsos positivos, 0 proibidos, fallback por validação 0%, mas US$ 0,000645 por consulta (+47%); fica atrás de `NEXUS_AGENTE_FERRAMENTAS`.
- Calculadora na cadeia padrão (2026-12-21, `db7aacd`, ADR 0009): cobertura 87,9%, cálculo 62,5%, 1 falso positivo em 34, 0 proibidos, fallback por validação 1,3%, US$ 0,000463 por consulta (+5,2%).
- Constantes de conta aceita valem no texto (2026-12-22, `48058ca`, v0.6.1): cobertura 89,9%, cálculo 75,0% (`calc-02` recuperado), 1 falso positivo em 34, 0 proibidos, fallback por validação 0%, US$ 0,000462 por consulta.
- Artefatos de deploy na OCI e CI/CD.

### Ainda não executado
- Build da imagem e deploy na OCI.

### Problemas e dívidas conhecidos
1. ~~Limiar calibrado com poucas perguntas.~~ Recalibrado com 99 casos em 2026-12-15 (mantido em -3,5). Na geração, 5 dos 12 casos que deviam ser respondidos e não foram caíram em `sem_trechos` (na v0.6.1, 5 dos 9: `fat-08`, `fat-10`, `calc-06`, `calc-07`, `adv-13`); baixar o limiar só deve ser feito se `--limiar -6` provar que não aumenta os falsos positivos.
2. A validação numérica rejeita respostas corretas que fazem cálculos (diferenças, totais). Medido em 2026-12-16: cálculo tem cobertura de 37,5% e rejeição na 1ª tentativa de 66,7% (`calc-01`, `calc-04`, `calc-05` caem no fallback por validação; em `calc-02` e `calc-03` o modelo desiste do total). ~~Resolvida~~ em 2026-12-21: no modo agente (`calcular`, ADR 0008) e na cadeia padrão (`calculos` no JSON, refeitos pelo código, ADR 0009), com cálculo em 62,5%. Em 2026-12-22 (`48058ca`) as constantes 1, 12 e 100 usadas numa conta aceita passaram a valer no texto, recuperando `calc-02` (cálculo 75,0%); restam `calc-06` e `calc-07`, que são de recuperação.
3. ~~FAQ indexado em PDF e Markdown.~~ Resolvido com `.nexusignore` (fica o Markdown): nDCG@5 de 0,799 para 0,838 e top 5 duplicado de 24,2% para 0%.
4. `/api/v1/metricas`, `/api/v1/curadoria`, `/api/v1/interacoes/{id}/trace` e `/trace` não têm autenticação na aplicação; só o Caddy protege essas rotas no deploy.
5. ~~Arquivos de controle indexados.~~ Resolvido com `.nexusignore`: "integração com o Google Drive?" caiu de score 5,78 para -0,14.
6. `requirements.txt` está desatualizado em relação ao `pyproject.toml`.
7. `src/agents/document_search.py` e `src/processing/storage.py` não fazem parte do fluxo principal.
8. ~~Versões da API e do pacote divergentes.~~ Resolvido: `nexus_ai.__version__` é a única fonte (o `pyproject.toml` lê com `dynamic`, a API usa no FastAPI), com teste; releases marcadas com tags `vX.Y.Z`.
9. ~~As mensagens de commit são genéricas (`#`).~~ Desde a fase 1 os commits seguem Conventional Commits em português e cada versão tem tag e entrada no `CHANGELOG.md`; o histórico anterior continua genérico.
10. O orçamento diário é conferido antes de cada pergunta, sem reservar valor: a consulta que cruza o teto termina e o gasto pode passar um pouco do limite. Consultas que falham com erro (502) depois de chamar o LLM perdem o `Diagnostico`, então seus tokens e custo não são registrados.
11. `source_path` absoluto no índice e no manifesto: mover a pasta do projeto duplica os trechos na sincronização.
12. A busca com histórico só roda quando a primeira falha: na troca de assunto (`mt-10`) ela traz o assunto antigo para o LLM; numa continuação ambígua (`mt-07`) a primeira passa com trechos errados.
13. `07_contatos_areas.md` vira um trecho com a tabela inteira; "e-mail do comercial" e "contato de Produto" não o trazem para o top 5 (`fat-08`, `fat-10`).
14. ~~Saída estruturada inválida vira 502.~~ O `gpt-oss-120b` devolveu o próprio JSON Schema em 3 de 64 casos (2026-12-15: `fat-03`, `mt-01`, `mt-04`) porque o LangChain usava a saída nativa sem `strict`. Corrigido com `strict=True` e, como segunda camada, tratando a saída inválida como falha de geração (nova tentativa, depois fallback `saida_invalida`). Confirmado em 2026-12-16 (`2832fbd`): 0 erros em 99 casos; `fat-03` e `mt-01` respondem certo e `mt-04` termina em fallback (`modelo_sem_resposta`, com a fonte certa no top 5), não mais em 502.
15. Falsos positivos da geração (2 de 34 na linha de base; 1 de 34 desde a v0.6, só `lim-10`): em `lim-08` o modelo afirma que "não há API pública", deduzindo das limitações do protótipo, e em `lim-10` responde sobre reembolso de despesas de viagem com a regra de reembolso do produto. Os dois têm respaldo numérico, então a validação determinística não os pega; o LLM-juiz (`--juiz`) é o candidato para medi-los.

### Próximas etapas sugeridas
1. Comparar `--limiar -6` com a v0.6.1 (`48058ca`) e rodar a primeira avaliação com `--juiz`: 5 dos 9 casos não respondidos são `sem_trechos`, e os outros 4 (`fat-12`, `mt-04`, `mt-06`, `adv-06`) são `modelo_sem_resposta` com a fonte certa no top 5.
2. Atacar as dívidas 12 e 13 (busca com histórico, chunking da tabela de contatos) medindo com `avaliar.py --sem-llm`.
3. Executar o primeiro deploy na OCI seguindo `deploy/README.md`.
4. Bot de Teams/Slack usando `canal: "texto"`, se fizer sentido.

## 12. Diretrizes para evolução

- Inspecionar o código existente antes de criar, mover ou substituir componentes. Este documento é uma referência, e o repositório é a fonte da verdade.
- Preservar o que funciona e preferir mudanças pequenas, verificáveis e cobertas por testes.
- Manter a extração em `extractors.py`, sem fragmentá-la sem necessidade.
- Não introduzir outro banco vetorial, framework de RAG ou serviço de infraestrutura sem necessidade concreta ou pedido explícito.
- Manter a recuperação, a geração e a validação como responsabilidades separadas.
- As fontes devem sempre vir dos metadados, nunca do texto do modelo.
- Não renomear variáveis de ambiente sem atualizar todos os pontos de uso, a documentação, o `compose.yaml` e o `.env.example`.
- Não declarar testes aprovados sem executar a suíte e conferir o resultado.
- Atualizar o `README.md` e este documento quando a arquitetura ou o comportamento mudarem.
