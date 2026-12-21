"""Geração de embeddings para documentos e consultas do Nexus_IA."""

from __future__ import annotations

import os
from typing import Any

DEFAULT_MODEL_NAME = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"

# Prefixos (consulta, documento) que alguns modelos exigem por terem sido
# treinados assim. Sem eles, o e5 perde qualidade de forma silenciosa.
PREFIXOS: dict[str, tuple[str, str]] = {
    "intfloat/multilingual-e5-small": ("query: ", "passage: "),
    "intfloat/multilingual-e5-base": ("query: ", "passage: "),
    "intfloat/multilingual-e5-large": ("query: ", "passage: "),
}


class EmbeddingService:
    """Carrega um modelo multilíngue e gera embeddings normalizados."""

    def __init__(
        self,
        model_name: str | None = None,
        model: Any | None = None,
    ) -> None:
        self.model_name = model_name or os.getenv("NEXUS_EMBEDDING_MODEL") or DEFAULT_MODEL_NAME
        self._model = model
        self.prefixo_consulta, self.prefixo_documento = PREFIXOS.get(self.model_name, ("", ""))

    def _get_model(self) -> Any:
        """Carrega o modelo somente quando necessário."""
        if self._model is None:
            try:
                from sentence_transformers import SentenceTransformer
            except ImportError as exc:
                raise RuntimeError("Instale a dependência sentence-transformers.") from exc

            self._model = SentenceTransformer(self.model_name)

        return self._model

    def _encode(self, texts: list[str]) -> list[list[float]]:
        """Converte uma lista de textos em vetores numéricos."""
        if not texts:
            return []

        model = self._get_model()

        vectors = model.encode(
            texts,
            normalize_embeddings=True,
            convert_to_numpy=True,
            show_progress_bar=False,
        )

        # Aceita tanto arrays NumPy quanto listas Python.
        if hasattr(vectors, "tolist"):
            vectors = vectors.tolist()

        return vectors

    def encode_documents(
        self,
        texts: list[str],
    ) -> list[list[float]]:
        """Gera embeddings para os chunks dos documentos."""
        return self._encode([f"{self.prefixo_documento}{text}" for text in texts])

    def encode_query(self, query: str) -> list[float]:
        """Gera o embedding de uma consulta."""
        query = query.strip()

        if not query:
            raise ValueError("A consulta não pode estar vazia.")

        return self._encode([f"{self.prefixo_consulta}{query}"])[0]
