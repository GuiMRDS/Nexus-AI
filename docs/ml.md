# Fundamentos de ML aplicados ao Nexus-AI

O que cada experimento da fase 2 testou, o conceito por trás e a conclusão. Os números vêm dos
relatórios em [`docs/resultados/experimentos/`](resultados/experimentos/); as decisões ficam em
[`docs/adr/`](adr/). Todos os experimentos usam os 99 casos de `data/avaliacao/perguntas.jsonl`,
rodam em CPU e não chamam a Groq.

## Métricas de recuperação

- **recall@k:** fração dos casos com fonte esperada em que **alguma** fonte esperada aparece entre
  os k primeiros trechos. É um *hit rate*: basta um trecho certo.
- **MRR** (*mean reciprocal rank*): média de 1/posição do primeiro trecho certo. Premia achar cedo.
- **nDCG@5:** compara a ordem dos 5 primeiros com a ordem ideal (todos os trechos certos no topo),
  com relevância binária. Quanto mais trechos certos existem, maior o ideal: por isso o nDCG cai
  quando o chunk diminui e a mesma resposta passa a ocupar mais trechos.
- **"vetorial"** é a métrica antes do reranker; sem o prefixo, é a lista final que vai ao LLM.

## 1. Ablação: tamanho do chunk, top-k e reranker

`scripts/experimentos/ablacao.py` → [`ablacao_2026-12-16_b6ed1b1`](resultados/experimentos/ablacao_2026-12-16_b6ed1b1.md)

**Conceito.** O chunk é a unidade que o buscador devolve e que o LLM lê. Chunk grande carrega
contexto, mas dilui o assunto num vetor só e gasta tokens; chunk pequeno é preciso, mas pode
cortar a resposta ao meio. O top-k define quantos trechos vão ao LLM. O reranker (cross-encoder)
lê pergunta e trecho juntos e reordena os 20 candidatos da busca vetorial.

**O que foi testado.** Chunks de 500, 1000 e 1500 caracteres × k = 3, 5, 8 × com e sem reranker,
medindo recall@k, tokens de contexto (tokenizer do gpt-oss), custo e latência.

**Conclusões.**
- O reranker vale o custo: sem ele, o recall@5 cai de 7 a 8 pontos e os tokens por consulta sobem
  cerca de 50%, porque sem limiar todos os k trechos vão ao LLM.
- 1000 e 1500 são quase iguais (64 e 63 trechos): a maior seção dos documentos tem 1088
  caracteres, então quase nenhuma é cortada com 1000.
- 500 é o melhor na recuperação com k = 5: recall@5 96,9% contra 95,4%, menos tokens e
  latência menor (o reranker lê textos mais curtos).
- Mas a recuperação não é o produto: na avaliação completa com a Groq, o chunk 500 respondeu
  um caso a menos (cobertura 84,8% contra 85,9%; perdeu `calc-02` e `calc-03`, ganhou `adv-01`)
  e a troca foi desfeita (ADR 0001). Melhorar uma etapa não garante melhorar o sistema.

## 2. Embeddings: similaridade de cosseno e o mesmo modelo dos dois lados

`scripts/experimentos/embeddings.py` → [`embeddings_2026-12-16_5a50eb2`](resultados/experimentos/embeddings_2026-12-16_5a50eb2.md) e [`embeddings_chunk500_2026-12-16_dee379f`](resultados/experimentos/embeddings_chunk500_2026-12-16_dee379f.md)

**Similaridade de cosseno.** Um embedding é um vetor; textos de sentido parecido ficam em direções
parecidas. O cosseno mede o ângulo entre dois vetores: `cos(a, b) = a·b / (|a|·|b|)`, de -1
(opostos) a 1 (mesma direção), sem depender do tamanho dos vetores.

**Normalização.** O `EmbeddingService` gera vetores com norma 1 (`normalize_embeddings=True`).
Com norma 1, o cosseno vira o produto escalar, mais barato, e a distância de cosseno do Chroma
(`hnsw:space = cosine`, distância = 1 − cosseno) fica comparável entre consultas.

**Por que o modelo da indexação e o da consulta precisam ser o mesmo.** Cada modelo aprende o seu
próprio espaço: a dimensão 17 do MiniLM não significa nada para o e5, mesmo quando os dois têm 384
dimensões e o código roda sem erro. O experimento tem uma linha de controle que consulta com o
e5-small um índice feito com o MiniLM: o recall@5 da busca vetorial cai de 87,7% para **49,2%**. Por isso a troca de modelo exige reindexar
tudo, e o `EmbeddingService` aplica os prefixos `query: ` e `passage: ` que o e5 espera.

**Truncagem.** O MiniLM lê no máximo 128 tokens; com chunks de 1000 caracteres, 7,8% dos trechos
passam disso e o final deles fica fora do vetor (5,6% com chunk 500). O e5-small lê 512 e o
bge-m3, 8192.

**O que foi testado.** MiniLM, `multilingual-e5-small` e `bge-m3`, com o mesmo reranker.

**Conclusão.** Os concorrentes recuperam mais **antes** do reranker (recall@5 vetorial 92,3% e
93,8% contra 87,7%), mas depois dele nenhum vence o MiniLM pela regra combinada: o reranker já
corrige a ordem dos 20 candidatos, e o bge-m3 é 10 vezes mais lento. O MiniLM fica (ADR 0003).

## 3. Busca híbrida: BM25 e Reciprocal Rank Fusion

`scripts/experimentos/busca_hibrida.py` → [`busca_hibrida_2026-12-16_b6ed1b1`](resultados/experimentos/busca_hibrida_2026-12-16_b6ed1b1.md)

**BM25.** Busca lexical clássica (`processing/lexical.py`). Cada termo da consulta soma pontos
quando aparece no trecho:

```
idf(t)   = ln(1 + (N − n_t + 0,5) / (n_t + 0,5))
score(t) = idf(t) · f · (k1 + 1) / (f + k1 · (1 − b + b · |d| / média|d|))
```

`N` é o número de trechos, `n_t` em quantos o termo aparece, `f` quantas vezes aparece no trecho
e `|d|` o tamanho do trecho. O IDF dá peso a termos raros (um e-mail, um nome de plano); `k1 = 1,5`
satura a repetição; `b = 0,75` desconta trechos longos. Texto sem acento, minúsculo e sem
stopwords em português.

**RRF.** As duas listas têm escalas incompatíveis (distância de cosseno contra pontos de BM25).
A Reciprocal Rank Fusion usa só as posições: `score(d) = Σ 1 / (60 + posição_d)`. Quem aparece bem
nas duas listas sobe, e nenhuma calibração é necessária.

**O que foi testado.** Vetorial contra híbrida (vetorial + BM25 com RRF), mesmo índice e mesmo
reranker, alternando a ordem por caso para não favorecer nenhuma na latência.

**Conclusão.** A híbrida põe mais casos entre os 20 candidatos (recall@20 98,5% contra 96,9%) e
melhora MRR e nDCG@5, mas o recall@5 empata em 95,4%. Pela regra combinada antes do teste, ela
fica atrás da flag `NEXUS_BUSCA_HIBRIDA` (ADR 0002). O BM25 com a fusão custa 1,5 ms no p95.

## 4. Reranker ajustado com perguntas sintéticas

`scripts/experimentos/reranker_gerar_perguntas.py` e `reranker_ajuste.py` → [`reranker_ajuste_chunk500_2026-12-16_33ed73a`](resultados/experimentos/reranker_ajuste_chunk500_2026-12-16_33ed73a.md)

**Conceito.** O cross-encoder recebe `[pergunta] [SEP] [trecho]` e devolve um logit de relevância.
Ajustá-lo é treinar uma classificação binária (BCE): 1 para o trecho que responde, 0 para os
negativos. Negativos **difíceis** (trechos que o pipeline atual coloca no topo mas não respondem)
ensinam mais que negativos aleatórios, que o modelo já sabe recusar.

**Divisão e risco de overfitting.** Com uma base pequena (71 trechos), a forma de dividir decide o
que se mede. Dividir por pergunta põe perguntas do mesmo trecho no treino e no teste: o modelo
decora o trecho e o teste sobe. Aqui a divisão é **por trecho**, estratificada por arquivo
(70/15/15, semente 42): o teste só tem trechos que o modelo nunca viu. Validação escolhe a época;
teste fica guardado para a decisão. Os dados vêm de outro LLM (`qwen3.8-27b`), e perguntas parecidas
com as da avaliação (cosseno ≥ 0,85) foram descartadas para a avaliação oficial continuar
independente.

**O que foi testado.** 124 perguntas, 95 pares de treino com até 4 negativos, 2 épocas em CPU.

**Conclusão.** A validação foi de 0,790 para 0,911, mas o teste sintético caiu de 0,905 para 0,863.
No conjunto oficial o ajustado ganhou (recall@5 98,5% contra 96,9%), mas lá o limiar foi
recalibrado com os próprios casos oficiais. É o retrato do overfitting numa base pequena, e o
reranker original continua (ADR 0004).
