# Comparação de modelos de embeddings

Gerado por `scripts/experimentos/embeddings.py` em 2026-12-16T15:17:37-03:00, commit `5a50eb2`, conjunto `perguntas.jsonl` (99 casos, sha256 `8153cb9753c9`). Dados completos no JSON de mesmo nome.

Chunks de 1000 caracteres; o reranker é o mesmo em todas as linhas. "Vetorial" = só a busca por embeddings, antes do reranker; recall@20 = alguma fonte esperada entre os 20 candidatos que vão para o reranker. Truncados = trechos com mais tokens que o limite do modelo, cujo final o modelo não lê. Limiar -3,5. Latência do embedding = p50 por consulta, em CPU.

| Modelo | Dim. | Máx. tokens | Truncados | Indexação (s) | Embedding (ms) | recall@5 vetorial | recall@20 | nDCG@5 vetorial | recall@5 | MRR | nDCG@5 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` | 384 | 128 | 7,8% | 16,2 | 17 | 87,7% | 96,9% | 0,625 | 95,4% | 0,855 | 0,838 |
| `intfloat/multilingual-e5-small` | 384 | 512 | 0,0% | 8,5 | 20 | 92,3% | 98,5% | 0,691 | 96,9% | 0,851 | 0,836 |
| `BAAI/bge-m3` | 1024 | 8192 | 0,0% | 30,2 | 170 | 93,8% | 98,5% | 0,778 | 92,3% | 0,842 | 0,813 |
| `consulta intfloat/multilingual-e5-small × índice sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` | 384 | 512 | — | — | 20 | 49,2% | 69,2% | 0,201 | 69,2% | 0,623 | 0,628 |
