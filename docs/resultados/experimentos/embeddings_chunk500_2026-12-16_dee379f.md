# Comparação de modelos de embeddings

Gerado por `scripts/experimentos/embeddings.py` em 2026-12-16T15:23:10-03:00, commit `dee379f`, conjunto `perguntas.jsonl` (99 casos, sha256 `8153cb9753c9`). Dados completos no JSON de mesmo nome.

Chunks de 500 caracteres; o reranker é o mesmo em todas as linhas. "Vetorial" = só a busca por embeddings, antes do reranker; recall@20 = alguma fonte esperada entre os 20 candidatos que vão para o reranker. Truncados = trechos com mais tokens que o limite do modelo, cujo final o modelo não lê. Limiar -3,5. Latência do embedding = p50 por consulta, em CPU.

| Modelo | Dim. | Máx. tokens | Truncados | Indexação (s) | Embedding (ms) | recall@5 vetorial | recall@20 | nDCG@5 vetorial | recall@5 | MRR | nDCG@5 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` | 384 | 128 | 5,6% | 16,8 | 19 | 92,3% | 98,5% | 0,594 | 96,9% | 0,861 | 0,802 |
| `intfloat/multilingual-e5-small` | 384 | 512 | 0,0% | 9,3 | 21 | 92,3% | 98,5% | 0,658 | 95,4% | 0,843 | 0,789 |
| `consulta intfloat/multilingual-e5-small × índice sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` | 384 | 512 | — | — | 18 | 52,3% | 73,9% | 0,196 | 69,2% | 0,633 | 0,587 |
