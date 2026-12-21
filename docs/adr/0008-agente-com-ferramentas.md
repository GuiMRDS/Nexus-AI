# ADR 0008 — O agente com ferramentas fica atrás da flag

- **Status:** aceita (2026-12-21)
- **Evidência:** avaliação completa [`2026-12-21_f6b43aa`](../resultados/2026-12-21_f6b43aa.md)
  (`NEXUS_AGENTE_FERRAMENTAS=1`, retomada de uma rodada de 2026-12-18 no mesmo commit, modelo e
  conjunto), comparada com a linha de base [`2026-12-16_2832fbd`](../resultados/2026-12-16_2832fbd.md)

## Contexto

A fase 3 trocou a cadeia fixa (recuperação → uma geração → validação) por um agente que escolhe
ferramentas: `buscar_documentos` com filtro de área, `calcular` (aritmética com `ast`, cujo
resultado entra na validação como número derivado quando todos os operandos têm respaldo) e
`consultar_contato`. A regra combinada antes do teste: o agente substitui a cadeia só se
**cobertura, alucinação e custo** não piorarem; senão, fica atrás da flag.

## Decisão

Manter a cadeia como padrão e o agente atrás de `NEXUS_AGENTE_FERRAMENTAS`. Ele melhorou a
cobertura e não piorou a alucinação entregue, mas custa mais:

| Métrica (99 casos, `gpt-oss-120b`) | Cadeia (`2832fbd`) | Agente (`f6b43aa`) |
| --- | ---: | ---: |
| Cobertura | 85,9% | **88,9%** |
| Conteúdo | 75,0% | 82,8% |
| Respondeu quando devia | 81,5% | 86,2% |
| Recusa correta | 94,1% | 94,1% |
| Falsos positivos | 2 | 2 |
| Respostas com conteúdo proibido | 0 | 0 |
| Rejeição na 1ª tentativa | 5,1% | 12,8% |
| Fallback por validação | 3,8% | 0,0% |
| Cobertura em cálculo | 37,5% | 62,5% |
| Chamadas ao LLM por consulta | 0,83 | 1,19 |
| Tokens de entrada por consulta que chamou o LLM | 1.087 | 1.961 |
| Custo por consulta | US$ 0,000440 | **US$ 0,000645** (+47%) |
| Custo por resposta dada | US$ 0,000791 | US$ 0,001101 |

O que mudou, caso a caso:

- **Ganhou:** `calc-01`, `calc-04` e `calc-05` (antes reprovados pela validação, agora com
  `calcular`), `mt-06` e `adv-01`.
- **Perdeu:** `calc-02` e `mt-07`, os dois por `saida_invalida`: o modelo fez duas chamadas de
  ferramenta inválidas seguidas (400 `tool_use_failed` da Groq).
- `calc-03` passou a ter o conteúdo certo; `num-09` perdeu o conteúdo, ainda respondendo.
- `calc-06` e `calc-07` continuam em `sem_trechos`: não passam do limiar, e o agente nem é
  chamado.

A rejeição na 1ª tentativa subiu porque, no agente, ela inclui as chamadas de ferramenta
inválidas, que a cadeia não tem. Nenhuma dessas respostas chegou ao usuário (fallback por
validação 0%, conteúdo proibido 0).

**Latência não entra na comparação.** O p95 do agente foi de 31,0 s, contra 9,9 s da cadeia.
Mas em 61 casos houve nova tentativa por 429 de tokens por minuto do plano gratuito (o agente
manda quase o dobro de tokens por chamada), e essa espera está no número. O p50 foi menor
(6,9 s contra 8,1 s).

## Alternativas

- **Adotar o agente**, porque a cobertura e o cálculo melhoraram: rejeitada pela regra; o custo
  por consulta subiu 47%.
- **Ligar o agente só para perguntas com conta:** exige um classificador antes do LLM; outra
  mudança, para medir separadamente.
- **Levar só a calculadora para a cadeia** (o modelo devolve a expressão no JSON e o código
  calcula): resolve a dívida 2 sem o custo do laço. É o próximo candidato.

## Consequências

- Em produção, nada muda: a flag continua desligada.
- O tracing, os logs JSON, o painel `/trace` e o backoff com `retry-after` valem para os dois
  modos.
- A dívida 2 está resolvida só no modo agente.
- As duas perdas por `saida_invalida` são o próximo ponto a investigar no agente: guardar o
  corpo do 400 da Groq no trace para ver o que o modelo mandou.
