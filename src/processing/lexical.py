"""Busca lexical (BM25) e fusão de rankings (Reciprocal Rank Fusion).

A busca vetorial encontra trechos com o mesmo *sentido* da pergunta, mas pode
perder termos exatos e raros ("comercial", um e-mail, um nome de plano). O BM25
pontua pelos termos em comum, pesando os raros mais que os frequentes. A busca
híbrida (`NEXUS_BUSCA_HIBRIDA`) combina os dois rankings com o RRF antes do
reranqueamento. Explicação e medições em `docs/ml.md`.
"""

from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter
from collections.abc import Iterable, Sequence

STOP_WORDS = {
    "a", "as", "o", "os", "um", "uma", "uns", "umas", "de", "da", "do", "das", "dos",
    "e", "ou", "em", "no", "na", "nos", "nas", "para", "por", "com", "sem", "sobre",
    "qual", "quais", "como", "que", "quanto", "quantos", "quantas", "me", "seu", "sua",
    "seus", "suas", "eu", "voce", "voces", "ao", "aos", "ser", "tem", "ter", "pode",
    "posso", "sao", "mais", "menos", "se", "meu", "minha", "meus", "minhas", "esse",
    "essa", "isso", "este", "esta", "isto", "ele", "ela", "eles", "elas", "nao", "sim",
}  # fmt: skip


def normalizar(texto: str) -> str:
    """Minúsculas, sem acentos e só letras e dígitos separados por espaço."""
    texto = unicodedata.normalize("NFKD", texto.casefold())
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", texto).strip()


def tokenizar(texto: str) -> list[str]:
    """Termos para o BM25: normalizados, sem stopwords e com mais de 1 caractere."""
    return [t for t in normalizar(texto).split() if len(t) > 1 and t not in STOP_WORDS]


class BM25:
    """Okapi BM25 sobre uma lista fixa de documentos.

    score(q, d) = Σ_t idf(t) · f(t,d)·(k1+1) / (f(t,d) + k1·(1 - b + b·|d|/avgdl))

    - idf(t) = ln(1 + (N - n_t + 0,5) / (n_t + 0,5)): termos raros pesam mais;
    - k1 satura a frequência (o 10º "plano" vale pouco mais que o 2º);
    - b normaliza pelo tamanho, para trechos longos não ganharem só por terem mais palavras.
    """

    def __init__(self, documentos: Sequence[str], k1: float = 1.5, b: float = 0.75) -> None:
        self.k1 = k1
        self.b = b
        self.termos = [Counter(tokenizar(doc)) for doc in documentos]
        self.tamanhos = [sum(t.values()) for t in self.termos]
        self.n = len(documentos)
        self.media = (sum(self.tamanhos) / self.n) if self.n else 0.0
        frequencia_doc = Counter(termo for t in self.termos for termo in t)
        self.idf = {
            termo: math.log(1 + (self.n - n_t + 0.5) / (n_t + 0.5))
            for termo, n_t in frequencia_doc.items()
        }

    def pontuar(self, consulta: str) -> list[float]:
        termos = set(tokenizar(consulta))
        scores = []
        for freq, tamanho in zip(self.termos, self.tamanhos, strict=True):
            total = 0.0
            for termo in termos:
                f = freq.get(termo)
                if not f:
                    continue
                norma = 1 - self.b + self.b * (tamanho / self.media if self.media else 0.0)
                total += self.idf[termo] * f * (self.k1 + 1) / (f + self.k1 * norma)
            scores.append(total)
        return scores

    def ranking(self, consulta: str, limite: int) -> list[int]:
        """Índices dos documentos com score > 0, do mais para o menos relevante."""
        scores = self.pontuar(consulta)
        ordem = sorted((i for i, s in enumerate(scores) if s > 0), key=lambda i: -scores[i])
        return ordem[:limite]


def rrf(rankings: Iterable[Sequence[str]], k: int = 60) -> list[tuple[str, float]]:
    """Reciprocal Rank Fusion: score(d) = Σ 1 / (k + posição de d em cada ranking).

    Usa só as posições, não os scores, então combina rankings com escalas
    incomparáveis (distância de cosseno e BM25). k = 60 é o valor do artigo
    original (Cormack et al., 2009) e amortece a diferença entre as primeiras posições.
    """
    fusao: dict[str, float] = {}
    for ranking in rankings:
        for posicao, item in enumerate(ranking, start=1):
            fusao[item] = fusao.get(item, 0.0) + 1 / (k + posicao)
    return sorted(fusao.items(), key=lambda par: (-par[1], par[0]))
