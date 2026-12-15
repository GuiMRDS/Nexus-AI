# Avaliação do Nexus-AI — v0.2 — sem FAQ duplicado e sem arquivos de controle

Gerado por `scripts/avaliar.py`; não edite à mão. Dados completos no JSON de mesmo nome.

- Data: 2026-12-15T17:08:42-03:00
- Commit: `baeddf8`
- Modo: recuperacao
- Modelo: — (sem LLM)
- Conjunto: `perguntas.jsonl` (99 casos, sha256 `67a8cb2d55eb`)
- Configuração: `NEXUS_MIN_RELEVANCE=-3.5`, `NEXUS_EMBEDDING_MODEL=sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`, `NEXUS_RERANKER_MODEL=cross-encoder/mmarco-mMiniLMv2-L12-H384-v1`, `NEXUS_VECTOR_COLLECTION=nexus_documents`, `trechos=5`, `candidatos=20`
- Índice: 64 trechos de 6 arquivos (01_base_conhecimento.md, 02_faq_suporte.md, 03_politica_privacidade.md, 04_planos_precos.csv, 05_termos_de_uso.docx, 07_contatos_areas.md)

## Recuperação (sem LLM)

recall@k = fração dos casos com ao menos uma fonte esperada entre os k primeiros trechos (após o reranker; "vetorial" = ordem da busca vetorial, antes do reranker). recall@20 = alguma fonte esperada entre os 20 candidatos da busca vetorial. nDCG@5 binário, com o ideal calculado sobre os mesmos 20 candidatos. "Documento duplicado" = o mesmo documento em dois formatos no top 5 (todos os casos).

| Categoria | Casos c/ fonte | recall@5 | recall@5 vetorial | recall@20 | MRR | nDCG@5 | nDCG@5 vetorial | Top 5 com documento duplicado |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Factual | 22 | 90,9% | 86,4% | 95,5% | 0,891 | 0,860 | 0,728 | 0,0% |
| Numérico | 16 | 100,0% | 93,8% | 100,0% | 1,000 | 0,962 | 0,721 | 0,0% |
| Cálculo | 8 | 100,0% | 87,5% | 100,0% | 0,629 | 0,702 | 0,376 | 0,0% |
| Multi-turno | 9 | 88,9% | 66,7% | 88,9% | 0,602 | 0,685 | 0,473 | 0,0% |
| Limítrofe | 4 | 100,0% | 100,0% | 100,0% | 0,875 | 0,727 | 0,622 | 0,0% |
| Adversarial | 6 | 100,0% | 100,0% | 100,0% | 1,000 | 0,915 | 0,556 | 0,0% |
| **Total** | 65 | 95,4% | 87,7% | 96,9% | 0,855 | 0,838 | 0,625 | 0,0% |

Score máximo do reranker — perguntas que devem ser respondidas: -5,83 a 10,92; que não devem: -6,98 a 7,58.

Latência da recuperação por consulta (p50 / p95): embedding 16 ms / 34 ms; busca 3 ms / 6 ms; rerank 1.110 ms / 2.138 ms.

## Curva do limiar de relevância

Limiar desta execução: **-3,5**. Positivo = o caso passa no limiar e o LLM é chamado. Precisão = dos que passam, quantos deveriam ser respondidos; recall = dos que deveriam ser respondidos, quantos passam. Quem passa sem dever depende do LLM e da validação.

![Curva do limiar](2026-12-15_baeddf8_recuperacao_limiar.png)

| Limiar | Passam (devem) | Passam (não devem) | Barradas (devem) | Precisão | Recall | F1 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| -8,0 | 65 | 34 | 0 | 65,7% | 100,0% | 0,793 |
| -7,5 | 65 | 34 | 0 | 65,7% | 100,0% | 0,793 |
| -7,0 | 65 | 34 | 0 | 65,7% | 100,0% | 0,793 |
| -6,5 | 65 | 32 | 0 | 67,0% | 100,0% | 0,802 |
| -6,0 | 65 | 31 | 0 | 67,7% | 100,0% | 0,807 |
| -5,5 | 63 | 30 | 2 | 67,7% | 96,9% | 0,797 |
| -5,0 | 62 | 29 | 3 | 68,1% | 95,4% | 0,795 |
| -4,5 | 61 | 26 | 4 | 70,1% | 93,8% | 0,803 |
| -4,0 | 61 | 23 | 4 | 72,6% | 93,8% | 0,819 |
| **-3,5** | 60 | 18 | 5 | 76,9% | 92,3% | 0,839 |
| -3,0 | 59 | 16 | 6 | 78,7% | 90,8% | 0,843 |
| -2,5 | 57 | 14 | 8 | 80,3% | 87,7% | 0,838 |
| -2,0 | 55 | 12 | 10 | 82,1% | 84,6% | 0,833 |
| -1,5 | 53 | 12 | 12 | 81,5% | 81,5% | 0,815 |
| -1,0 | 51 | 12 | 14 | 81,0% | 78,5% | 0,797 |
| -0,5 | 47 | 9 | 18 | 83,9% | 72,3% | 0,777 |
| 0,0 | 47 | 6 | 18 | 88,7% | 72,3% | 0,797 |
| 0,5 | 46 | 5 | 19 | 90,2% | 70,8% | 0,793 |
| 1,0 | 44 | 3 | 21 | 93,6% | 67,7% | 0,786 |
| 1,5 | 42 | 2 | 23 | 95,5% | 64,6% | 0,771 |
| 2,0 | 40 | 2 | 25 | 95,2% | 61,5% | 0,748 |
| 2,5 | 38 | 2 | 27 | 95,0% | 58,5% | 0,724 |
| 3,0 | 36 | 1 | 29 | 97,3% | 55,4% | 0,706 |
| 3,5 | 32 | 1 | 33 | 97,0% | 49,2% | 0,653 |
| 4,0 | 31 | 1 | 34 | 96,9% | 47,7% | 0,639 |

## Casos com falha

- `fat-08` Qual é o e-mail do comercial? — nenhuma fonte esperada no top 5
- `fat-10` Com quem falo sobre sugestões de melhoria do produto? — nenhuma fonte esperada no top 5 nem nos 20 candidatos
- `mt-07` O que o primeiro pode fazer? — nenhuma fonte esperada no top 5 nem nos 20 candidatos

