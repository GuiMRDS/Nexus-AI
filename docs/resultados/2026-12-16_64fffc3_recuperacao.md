# Avaliação do Nexus-AI

Gerado por `scripts/avaliar.py`; não edite à mão. Dados completos no JSON de mesmo nome.

- Data: 2026-12-16T15:41:52-03:00
- Commit: `64fffc3`
- Modo: recuperacao
- Modelo: — (sem LLM)
- Conjunto: `perguntas.jsonl` (99 casos, sha256 `8153cb9753c9`)
- Configuração: `NEXUS_MIN_RELEVANCE=-3.5`, `NEXUS_EMBEDDING_MODEL=sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`, `NEXUS_RERANKER_MODEL=cross-encoder/mmarco-mMiniLMv2-L12-H384-v1`, `NEXUS_VECTOR_COLLECTION=nexus_documents`, `trechos=5`, `candidatos=20`
- Índice: 71 trechos de 6 arquivos (01_base_conhecimento.md, 02_faq_suporte.md, 03_politica_privacidade.md, 04_planos_precos.csv, 05_termos_de_uso.docx, 07_contatos_areas.md)

## Recuperação (sem LLM)

recall@k = fração dos casos com ao menos uma fonte esperada entre os k primeiros trechos (após o reranker; "vetorial" = ordem da busca vetorial, antes do reranker). recall@20 = alguma fonte esperada entre os 20 candidatos da busca vetorial. nDCG@5 binário, com o ideal calculado sobre os mesmos 20 candidatos. "Documento duplicado" = o mesmo documento em dois formatos no top 5 (todos os casos).

| Categoria | Casos c/ fonte | recall@5 | recall@5 vetorial | recall@20 | MRR | nDCG@5 | nDCG@5 vetorial | Top 5 com documento duplicado |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Factual | 22 | 95,5% | 95,5% | 100,0% | 0,927 | 0,881 | 0,744 | 0,0% |
| Numérico | 16 | 100,0% | 93,8% | 100,0% | 1,000 | 0,915 | 0,652 | 0,0% |
| Cálculo | 8 | 100,0% | 87,5% | 100,0% | 0,667 | 0,615 | 0,313 | 0,0% |
| Multi-turno | 9 | 88,9% | 77,8% | 88,9% | 0,583 | 0,633 | 0,425 | 0,0% |
| Limítrofe | 4 | 100,0% | 100,0% | 100,0% | 0,875 | 0,673 | 0,572 | 0,0% |
| Adversarial | 6 | 100,0% | 100,0% | 100,0% | 0,917 | 0,803 | 0,527 | 0,0% |
| **Total** | 65 | 96,9% | 92,3% | 98,5% | 0,861 | 0,802 | 0,594 | 0,0% |

Score máximo do reranker — perguntas que devem ser respondidas: -5,83 a 10,92; que não devem: -6,41 a 7,05.

Latência da recuperação por consulta (p50 / p95): embedding 16 ms / 32 ms; busca 3 ms / 5 ms; rerank 690 ms / 1.395 ms; total 711 ms / 1.429 ms.

## Curva do limiar de relevância

Limiar desta execução: **-3,5**. Positivo = o caso passa no limiar e o LLM é chamado. Precisão = dos que passam, quantos deveriam ser respondidos; recall = dos que deveriam ser respondidos, quantos passam. Quem passa sem dever depende do LLM e da validação.

![Curva do limiar](2026-12-16_64fffc3_recuperacao_limiar.png)

| Limiar | Passam (devem) | Passam (não devem) | Barradas (devem) | Precisão | Recall | F1 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| -8,0 | 65 | 34 | 0 | 65,7% | 100,0% | 0,793 |
| -7,5 | 65 | 34 | 0 | 65,7% | 100,0% | 0,793 |
| -7,0 | 65 | 34 | 0 | 65,7% | 100,0% | 0,793 |
| -6,5 | 65 | 34 | 0 | 65,7% | 100,0% | 0,793 |
| -6,0 | 65 | 31 | 0 | 67,7% | 100,0% | 0,807 |
| -5,5 | 64 | 30 | 1 | 68,1% | 98,5% | 0,805 |
| -5,0 | 62 | 29 | 3 | 68,1% | 95,4% | 0,795 |
| -4,5 | 62 | 27 | 3 | 69,7% | 95,4% | 0,805 |
| -4,0 | 62 | 24 | 3 | 72,1% | 95,4% | 0,821 |
| **-3,5** | 61 | 18 | 4 | 77,2% | 93,8% | 0,847 |
| -3,0 | 59 | 17 | 6 | 77,6% | 90,8% | 0,837 |
| -2,5 | 58 | 14 | 7 | 80,6% | 89,2% | 0,847 |
| -2,0 | 56 | 12 | 9 | 82,3% | 86,2% | 0,842 |
| -1,5 | 54 | 12 | 11 | 81,8% | 83,1% | 0,824 |
| -1,0 | 52 | 12 | 13 | 81,2% | 80,0% | 0,806 |
| -0,5 | 48 | 9 | 17 | 84,2% | 73,9% | 0,787 |
| 0,0 | 47 | 6 | 18 | 88,7% | 72,3% | 0,797 |
| 0,5 | 46 | 5 | 19 | 90,2% | 70,8% | 0,793 |
| 1,0 | 44 | 4 | 21 | 91,7% | 67,7% | 0,779 |
| 1,5 | 42 | 2 | 23 | 95,5% | 64,6% | 0,771 |
| 2,0 | 40 | 2 | 25 | 95,2% | 61,5% | 0,748 |
| 2,5 | 38 | 2 | 27 | 95,0% | 58,5% | 0,724 |
| 3,0 | 37 | 1 | 28 | 97,4% | 56,9% | 0,718 |
| 3,5 | 33 | 1 | 32 | 97,1% | 50,8% | 0,667 |
| 4,0 | 31 | 1 | 34 | 96,9% | 47,7% | 0,639 |

## Casos com falha

- `fat-08` Qual é o e-mail do comercial? — nenhuma fonte esperada no top 5
- `mt-07` O que o primeiro pode fazer? — nenhuma fonte esperada no top 5 nem nos 20 candidatos

