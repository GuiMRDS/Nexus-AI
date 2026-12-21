# ADR 0006 — Validação determinística das respostas

- **Status:** aceita (decisão anterior ao roteiro; registrada em 2026-12-16 com a linha de base da fase 1)
- **Evidência:** [`2026-12-16_2832fbd`](../resultados/2026-12-16_2832fbd.md) e [`docs/resultados/README.md`](../resultados/README.md)

## Contexto

Mesmo com o prompt restrito aos trechos, um LLM pode trocar um preço, inventar um prazo ou
citar um documento que não sustenta a frase. Em atendimento, um número errado é pior que um
"não sei": vira promessa comercial.

## Decisão

Toda resposta afirmativa passa por `validar_resposta` (`agents/validation.py`), sem chamar
outro modelo:

1. precisa citar ao menos um `[Documento N]` existente;
2. todo número da resposta precisa aparecer nos trechos citados ou na pergunta (ignorando
   pontuação e zeros à esquerda). No agente com ferramentas (ADR 0008), o resultado de uma conta
   também vale, mas só se todos os operandos passarem nessa mesma regra.

Reprovada, o LLM recebe a lista de problemas e gera de novo **uma vez**; reprovada outra vez,
a resposta é o fallback com os contatos das áreas. As fontes exibidas vêm dos metadados dos
trechos citados, nunca do texto do modelo.

Na linha de base (99 casos, `gpt-oss-120b`): 5,1% das respostas foram rejeitadas na 1ª
tentativa, 3,8% terminaram em fallback por validação, e nenhum dos 7 casos com conteúdo
proibido o trouxe na resposta.

## Alternativas

- **LLM-juiz no caminho de cada resposta:** dobraria custo e latência e seria outra fonte de
  erro não determinística. Ficou como métrica opcional da avaliação (`--juiz`).
- **Só o prompt:** sem verificação, um número trocado chega ao usuário.
- **Validação semântica (NLI):** mais um modelo em memória para cobrir casos que a regra numérica
  já pega no domínio atual (preços, prazos, limites).

## Consequências

- Respostas com contas ficavam de fora: na linha de base, `calc-01`, `calc-04` e `calc-05`
  terminaram em fallback porque o total calculado não estava nos trechos (dívida 2). O agente com
  ferramentas trata isso com a calculadora e números derivados, sem afrouxar a regra.
- Afirmações sem número (como "não há API pública", no `lim-08`) passam pela validação; o
  LLM-juiz é o instrumento para medi-las.
