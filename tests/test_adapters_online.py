from types import SimpleNamespace as NS

import pytest

from sentifox.adapters.llm_client import LLMClient
from sentifox.adapters.rag.vector_store import VectorStore, build_collection_name
from sentifox.core.errors import EmbeddingValidationError, LLMNotConfiguredError, VectorValidationError


def client(items):
    return LLMClient(client=NS(embeddings=NS(create=lambda **kw: NS(data=items))), retry_delay=0)


@pytest.mark.parametrize("items", [[], [{"index": 0, "embedding": [0, 0]}],
    [{"index": 0, "embedding": [float("nan"), 1]}],
    [{"index": "bad", "embedding": [1, 2]}], [{"embedding": [1, 2]}]])
def test_invalid_embeddings_are_typed(items):
    with pytest.raises(EmbeddingValidationError):
        client(items).embeddings(["one"])


def test_embedding_order_and_dimension():
    llm = client([{"index": 1, "embedding": [2, 3]}, {"index": 0, "embedding": [1, 2]}])
    assert llm.embeddings(["one", "two"]) == [[1, 2], [2, 3]]
    with pytest.raises(EmbeddingValidationError):
        llm.embeddings(["one", "two"], expected_dim=3)


def test_missing_chat_credentials_keep_typed_error(monkeypatch):
    with pytest.raises(LLMNotConfiguredError):
        LLMClient(api_key="").chat_completion([])


def test_provider_and_collection_identity_are_not_truncated():
    assert LLMClient(base_url="https://a.test").provider != LLMClient(base_url="https://b.test").provider
    prefix = "a" * 40
    assert build_collection_name(provider=prefix + "x", model="a") != build_collection_name(provider=prefix + "y", model="a")
    assert build_collection_name(model="m", dimension=2) != build_collection_name(model="m", dimension=3)


class Collection:
    def __init__(self):
        self.writes = []
    def get(self, **kw):
        return {"ids": []}
    def add(self, **kw):
        self.writes.append(kw)


@pytest.mark.parametrize("vectors", [[[0, 0]], [[float("inf"), 1]], [[1, 2], [3]]])
def test_failed_batch_has_no_writes(vectors):
    collection = Collection()
    store = VectorStore(collection=collection, dimension=2)
    with pytest.raises(VectorValidationError):
        store.add_documents([str(i) for i in range(len(vectors))], ["doc"] * len(vectors), vectors)
    assert collection.writes == []


def test_vector_store_does_not_trigger_default_model():
    store = VectorStore(collection=Collection(), dimension=2)
    with pytest.raises(VectorValidationError):
        store.add_documents(["one"], ["doc"])
    with pytest.raises(VectorValidationError):
        store.query(query_texts=["doc"])


def test_document_batch_failure_never_opens_store(monkeypatch):
    from sentifox.adapters.rag import document_processor as processor
    monkeypatch.setattr(processor, "get_llm_client", lambda: NS(embeddings=lambda docs: [[0, 0]], provider="fake", embedding_model="fake"))
    monkeypatch.setattr(processor, "get_vector_store", lambda **kw: pytest.fail("invalid embeddings reached store"))
    with pytest.raises(VectorValidationError):
        processor.sync_posts_to_vector_store([{"post_id": "one", "content": "text"}])


@pytest.mark.parametrize("error", [TimeoutError("request timed out"), RuntimeError("429 RateLimit")])
def test_chat_failures_raise_and_never_return_error_text(error):
    from sentifox.core.errors import LLMRequestError
    def fail(**kw):
        raise error
    llm = LLMClient(client=NS(chat=NS(completions=NS(create=fail))))
    with pytest.raises(LLMRequestError):
        llm.chat_completion([{"role": "user", "content": "test"}])


@pytest.mark.parametrize("content", ["not JSON", "[]", "null", "123"])
def test_malformed_json_is_a_typed_failure(content):
    from sentifox.core.errors import LLMResponseError
    llm = LLMClient(client=NS(chat=NS(completions=NS(create=lambda **kw: NS(choices=[NS(message=NS(content=content))])))))
    with pytest.raises(LLMResponseError):
        llm.generate_json([])


def test_embedding_rate_limit_retries_bounded_then_fails_without_fake_vectors():
    from sentifox.core.errors import LLMRequestError
    attempts = []
    def fail(**kw):
        attempts.append(kw)
        raise RuntimeError("429 RateLimit")
    llm = LLMClient(client=NS(embeddings=NS(create=fail)), max_retries=2, retry_delay=0)
    with pytest.raises(LLMRequestError):
        llm.embeddings(["one"])
    assert len(attempts) == 3
