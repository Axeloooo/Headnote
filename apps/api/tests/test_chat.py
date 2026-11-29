import hashlib
import secrets
import uuid
from typing import Any

import pytest
from chromadb.api.types import Documents, EmbeddingFunction, Embeddings
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.rag import Retriever
from app.session import SESSION_HEADER


class KeywordEmbedding(EmbeddingFunction[Documents]):
    """Deterministic bag-of-words embedding so tests never hit the network."""

    def __init__(self) -> None:
        self._dim = 64

    def get_config(self) -> dict[str, Any]:
        return {"dim": self._dim}

    @staticmethod
    def build_from_config(config: dict[str, Any]) -> "KeywordEmbedding":
        return KeywordEmbedding()

    def __call__(self, input: Documents) -> Embeddings:  # noqa: A002
        vectors = []
        for text in input:
            vec = [0.0] * self._dim
            for word in text.lower().split():
                bucket = int(hashlib.md5(word.encode()).hexdigest(), 16) % self._dim
                vec[bucket] += 1.0
            vectors.append(vec)
        return vectors

    @staticmethod
    def name() -> str:
        return "keyword-test"


def session_headers() -> dict[str, str]:
    """A fresh anonymous session, as the web app makes one per browser."""
    return {SESSION_HEADER: secrets.token_hex(32)}


@pytest.fixture
def app(request, tmp_path):
    settings = Settings(database_url=f"sqlite:///{tmp_path / 'test.db'}")
    retriever = Retriever(
        collection_name=f"test-{request.node.name}",
        embedding_function=KeywordEmbedding(),
    )
    return create_app(settings=settings, retriever=retriever)


@pytest.fixture
def client(app):
    with TestClient(app, headers=session_headers()) as test_client:
        yield test_client


@pytest.fixture
def other_visitor(app):
    """A second browser talking to the same API."""
    with TestClient(app, headers=session_headers()) as test_client:
        yield test_client


def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}


def test_chat_creates_conversation_and_replies(client):
    response = client.post("/chat", json={"message": "hello there"})
    assert response.status_code == 200
    body = response.json()
    assert uuid.UUID(body["conversation_id"])  # random, not a sequential integer
    assert "hello there" in body["reply"]


def test_chat_continues_existing_conversation(client):
    first = client.post("/chat", json={"message": "first"}).json()
    second = client.post(
        "/chat",
        json={"conversation_id": first["conversation_id"], "message": "second"},
    ).json()
    assert second["conversation_id"] == first["conversation_id"]

    messages = client.get(f"/conversations/{first['conversation_id']}/messages").json()
    assert [m["role"] for m in messages] == ["user", "assistant", "user", "assistant"]
    assert [m["content"] for m in messages if m["role"] == "user"] == ["first", "second"]


def test_chat_uses_ingested_documents(client):
    client.post("/documents", json={"texts": ["Headnote stores conversations in SQLAlchemy"]})
    body = client.post("/chat", json={"message": "where are conversations stored"}).json()
    assert "with retrieved context" in body["reply"]


def test_unknown_conversation_returns_404(client):
    unknown = str(uuid.uuid4())
    response = client.post("/chat", json={"conversation_id": unknown, "message": "hi"})
    assert response.status_code == 404
    assert client.get(f"/conversations/{unknown}/messages").status_code == 404
    assert client.get("/conversations/1/messages").status_code == 404  # internal ids are not ids


def test_empty_message_is_rejected(client):
    assert client.post("/chat", json={"message": ""}).status_code == 422


def test_documents_are_listed_and_cited(client):
    added = client.post(
        "/documents",
        json={
            "documents": [
                {
                    "title": "Vendor contract",
                    "text": "Either party may terminate on sixty days notice.\n\nNo fee.",
                    "collection": "Contracts",
                    "kind": "pdf",
                }
            ]
        },
    )
    assert added.json() == {"added": 1}

    listing = client.get("/documents").json()
    assert [(d["title"], d["collection"], d["kind"], d["chunks"]) for d in listing] == [
        ("Vendor contract", "Contracts", "pdf", 1)
    ]

    body = client.post("/chat", json={"message": "terminate on sixty days notice"}).json()
    assert body["sources"][0]["document"] == "Vendor contract"
    assert body["sources"][0]["id"] == "s1"
    assert "sixty days" in body["sources"][0]["excerpt"]
    assert body["elapsed_ms"] >= 0


def test_bare_texts_still_work_and_get_a_title(client):
    assert client.post("/documents", json={"texts": ["Plain note\nsecond line"]}).json() == {
        "added": 1
    }
    assert client.get("/documents").json()[0]["title"] == "Plain note"


def test_documents_request_must_not_be_empty(client):
    assert client.post("/documents", json={}).status_code == 422


def test_recent_conversations_are_listed_newest_first(client):
    client.post("/chat", json={"message": "first question"})
    client.post("/chat", json={"message": "second question"})
    titles = [c["title"] for c in client.get("/conversations").json()]
    assert titles == ["second question", "first question"]


def test_cors_is_off_by_default_and_opt_in(tmp_path):
    def build(name: str, origins: str):
        settings = Settings(database_url=f"sqlite:///{tmp_path / name}.db", cors_origins=origins)
        retriever = Retriever(collection_name=f"cors-{name}", embedding_function=KeywordEmbedding())
        return TestClient(create_app(settings=settings, retriever=retriever))

    headers = {"Origin": "https://app.example.com"}
    closed = build("closed", "").get("/health", headers=headers)
    assert "access-control-allow-origin" not in closed.headers
    opened = build("open", "https://app.example.com").get("/health", headers=headers)
    assert opened.headers["access-control-allow-origin"] == "https://app.example.com"


def test_requests_without_a_valid_session_are_rejected(app):
    routes = [("GET", "/conversations"), ("GET", "/documents"), ("POST", "/chat")]
    routes += [("POST", "/documents"), ("GET", f"/conversations/{uuid.uuid4()}/messages")]
    tokens = [None, "", "short", "x" * 129, "has spaces and is long enough to pass length"]
    with TestClient(app) as anonymous:
        assert anonymous.get("/health").status_code == 200
        for method, path in routes:
            for token in tokens:
                headers = {} if token is None else {SESSION_HEADER: token}
                response = anonymous.request(method, path, headers=headers, json={"message": "hi"})
                assert response.status_code == 401, (method, path, token)


def test_visitors_cannot_list_read_or_append_to_each_others_conversations(client, other_visitor):
    mine = client.post("/chat", json={"message": "my private question"}).json()
    conversation_id = mine["conversation_id"]

    assert other_visitor.get("/conversations").json() == []
    assert other_visitor.get(f"/conversations/{conversation_id}/messages").status_code == 404
    appended = other_visitor.post(
        "/chat", json={"conversation_id": conversation_id, "message": "planted"}
    )
    assert appended.status_code == 404

    # The owner still sees exactly their own conversation, untouched.
    assert [c["id"] for c in client.get("/conversations").json()] == [conversation_id]
    contents = [
        m["content"] for m in client.get(f"/conversations/{conversation_id}/messages").json()
    ]
    assert "planted" not in contents
    assert contents[0] == "my private question"


def test_uploaded_documents_are_private_to_their_session(client, other_visitor):
    client.post(
        "/documents",
        json={"documents": [{"title": "Secret memo", "text": "The launch codename is bluebird."}]},
    )
    assert [d["title"] for d in client.get("/documents").json()] == ["Secret memo"]
    assert other_visitor.get("/documents").json() == []

    question = {"message": "what is the launch codename bluebird"}
    assert client.post("/chat", json=question).json()["sources"][0]["document"] == "Secret memo"
    theirs = other_visitor.post("/chat", json=question).json()
    assert theirs["sources"] == []
    assert "with retrieved context" not in theirs["reply"]


def test_seeded_documents_are_shared_by_every_visitor(tmp_path):
    settings = Settings(database_url=f"sqlite:///{tmp_path / 'seed.db'}", seed_demo_documents=True)
    retriever = Retriever(collection_name="shared-seed", embedding_function=KeywordEmbedding())
    app = create_app(settings=settings, retriever=retriever)
    for _ in range(2):
        with TestClient(app, headers=session_headers()) as visitor:
            assert "What is Headnote" in {d["title"] for d in visitor.get("/documents").json()}
            body = visitor.post("/chat", json={"message": "what is headnote"}).json()
            assert body["sources"], "the seeded library is searchable by everyone"
