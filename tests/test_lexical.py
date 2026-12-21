import pytest

from processing.lexical import BM25, rrf, tokenizar
from processing.retrieval import Retriever
from processing.store.vector_store import VectorStore


def test_tokenizar_remove_acentos_stopwords_e_pontuacao():
    assert tokenizar("Qual é o e-mail do Comercial?") == ["mail", "comercial"]


def test_bm25_prefere_termo_raro_e_satura_repeticao():
    docs = [
        "plano plano plano plano plano gratuito",
        "plano pro com exportação",
        "contato comercial: comercial@nexus-ia.example",
    ]
    bm25 = BM25(docs)

    assert bm25.ranking("e-mail do comercial", 5) == [2]
    # "plano" aparece em 2 de 3 documentos: vale menos que "gratuito", que é raro.
    assert bm25.idf["plano"] < bm25.idf["gratuito"]
    scores = bm25.pontuar("plano")
    assert scores[0] < 2 * scores[1]  # 5 repetições não valem 5 vezes mais


def test_bm25_sem_termos_em_comum_nao_ranqueia():
    assert BM25(["planos e preços"]).ranking("capital da Austrália", 5) == []


def test_rrf_soma_inversos_das_posicoes():
    fusao = dict(rrf([["a", "b", "c"], ["c", "a"]], k=60))
    assert fusao["a"] == pytest.approx(1 / 61 + 1 / 62)
    assert fusao["c"] == pytest.approx(1 / 63 + 1 / 61)
    assert list(fusao) == ["a", "c", "b"]


class Chunk:
    def __init__(self, text, metadata):
        self.text = text
        self.metadata = metadata


class FakeEmbeddingService:
    def encode_documents(self, texts):
        return [[1.0, 0.0] for _ in texts]

    def encode_query(self, query):
        return [1.0, 0.0]


class FakeCollection:
    """Busca vetorial falsa: devolve sempre a ordem de inserção."""

    def __init__(self):
        self.items = {}
        self.gets_completos = 0

    def upsert(self, ids, documents, metadatas, embeddings):
        for item_id, doc, meta in zip(ids, documents, metadatas, strict=True):
            self.items[item_id] = (doc, meta)

    def query(self, query_embeddings, n_results, where=None, include=None):
        itens = list(self.items.items())[:n_results]
        return {
            "ids": [[i for i, _ in itens]],
            "documents": [[d for _, (d, _) in itens]],
            "metadatas": [[m for _, (_, m) in itens]],
            "distances": [[0.1 for _ in itens]],
        }

    def get(self, ids=None, where=None, include=None):
        itens = [(i, v) for i, v in self.items.items() if ids is None or i in ids]
        if include:
            self.gets_completos += 1
        return {
            "ids": [i for i, _ in reversed(itens)],  # ordem diferente, como o Chroma pode devolver
            "documents": [d for _, (d, _) in reversed(itens)],
            "metadatas": [m for _, (_, m) in reversed(itens)],
        }


class FakeReranker:
    def score(self, query, passages):
        return [float("comercial" in p) for p in passages]


def _retriever(busca_hibrida):
    store = VectorStore(embedding_service=FakeEmbeddingService(), collection=FakeCollection())
    store.upsert_chunks(
        [Chunk(f"Trecho genérico {n}", {"source_file": f"g{n}.md"}) for n in range(3)]
        + [Chunk("Contato comercial: comercial@nexus-ia.example", {"source_file": "contatos.md"})]
    )
    return Retriever(vector_store=store, reranker=FakeReranker(), busca_hibrida=busca_hibrida)


def test_busca_hibrida_traz_trecho_que_a_vetorial_perde():
    # A busca vetorial falsa só devolve os 2 primeiros; o BM25 acha o contato.
    vetorial = _retriever(False).retrieve_detalhado(
        "e-mail do comercial", limit=1, candidate_limit=2
    )
    hibrida = _retriever(True).retrieve_detalhado("e-mail do comercial", limit=1, candidate_limit=2)

    assert vetorial.passages[0].source != "contatos.md"
    assert hibrida.passages[0].source == "contatos.md"
    assert len(hibrida.candidatos) == 2  # a fusão respeita o candidate_limit
    assert "lexical" in hibrida.tempos_ms


def test_indice_lexical_so_e_refeito_quando_a_colecao_muda():
    retriever = _retriever(True)
    colecao = retriever.vector_store.collection

    retriever.retrieve("comercial", limit=1, candidate_limit=2)
    retriever.retrieve("comercial", limit=1, candidate_limit=2)
    assert colecao.gets_completos == 1

    retriever.vector_store.upsert_chunks([Chunk("Novo trecho", {"source_file": "n.md"})])
    retriever.retrieve("comercial", limit=1, candidate_limit=2)
    assert colecao.gets_completos == 2
