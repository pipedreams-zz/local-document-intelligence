"""Synthetische Embeddings prüfen Retrieval-Sicherheit; kein Qualitätsnachweis des Modells."""

from datetime import date

import pytest
from sqlalchemy import select

from ldi.db import Document, Evidence
from ldi.semantic import SemanticRetriever, normalize
from ldi.service import Service


class FakeEmbedding:
    identity = "synthetic-v1"

    def __init__(self):
        self.passages = 0

    def encode(self, texts, query=False):
        if not query:
            self.passages += len(texts)
        return [[1.0, 0.0] if query or "Beendigung" in t else [0.0, 1.0] for t in texts]


def source(id, text, generation=1):
    return dict(id=id, document_id="doc", generation=generation, text=text, page=1)


def test_semantic_paraphrase_cache_and_version(env):
    cfg, _ = env
    model = FakeEmbedding()
    search = SemanticRetriever(cfg, model)
    sources = [
        source("x", "Bananen kosten fünf Euro."),
        source("y", "Beendigung des Vertrags nach drei Monaten."),
    ]
    assert search.rank("Kündigungsfrist", sources)[0]["id"] == "y"
    assert model.passages == 2
    search.rank("Vertrag auflösen", sources)
    assert model.passages == 2
    sources[1]["generation"] = 2
    search.rank("Vertrag auflösen", sources)
    assert model.passages == 3
    model.identity = "synthetic-v2"
    search.rank("Vertrag auflösen", sources)
    assert model.passages == 5
    assert search.path.stat().st_mode & 0o777 == 0o600
    with pytest.raises(ValueError):
        normalize([float("nan")])


def test_filters_and_revocation_before_return(env, processed, principal, monkeypatch):
    cfg, sessions = env
    service = Service(cfg, sessions, None)
    service.review(processed, principal, 0, "accept", "synthetic")
    called = []

    def rank(self, query, sources, limit):
        called.extend(sources)
        return sources[:limit]

    monkeypatch.setattr(SemanticRetriever, "__init__", lambda *args: None)
    monkeypatch.setattr(SemanticRetriever, "rank", rank)
    assert service.semantic_search(principal, "sinngleiche Frage")
    with sessions.begin() as s:
        d = s.get(Document, processed)
        d.fields = {**d.fields, "document_date": "2026-01-01"}
    assert not service.semantic_search(principal, "x", date_from=date(2027, 1, 1))
    assert not service.semantic_search(principal, "x", document_id="missing")
    for field, value in [
        ("review_status", "pending"),
        ("domain", "forbidden"),
        ("active", False),
        ("generation", 99),
    ]:
        with sessions.begin() as s:
            d = s.get(Document, processed)
            old = getattr(d, field)
            setattr(d, field, value)
        called.clear()
        assert not service.semantic_search(principal, "x")
        assert not called
        with sessions.begin() as s:
            setattr(s.get(Document, processed), field, old)

    def revoke(self, query, sources, limit):
        with sessions.begin() as s:
            s.get(Document, processed).domain = "forbidden"
        return sources

    monkeypatch.setattr(SemanticRetriever, "rank", revoke)
    assert not service.semantic_search(principal, "x")


def test_best_chunk_reaches_answer(env, processed, principal, monkeypatch):
    from ldi.service import Answer

    cfg, sessions = env
    cfg.embedding_base = "http://127.0.0.1:9999/v1"
    cfg.embedding_model = "synthetic"
    service = Service(cfg, sessions, None)
    service.review(processed, principal, 0, "accept", "synthetic")
    with sessions.begin() as s:
        e = s.scalar(select(Evidence).where(Evidence.document_id == processed))
        text = "Nebensache. " * 300 + "Beendigung: Frist drei Monate."
        e.text = text
        e.details = {**e.details, "text": text}
    monkeypatch.setattr("ldi.semantic.Embedder", lambda cfg: FakeEmbedding())

    class Chat:
        def json(self, system, payload, schema):
            assert "Frist drei Monate" in payload["DATA"][0]["text"]
            return Answer(
                answer="Drei Monate", citations=[payload["DATA"][0]["id"]], insufficient=False
            )

    service.chat = Chat()
    result = service.ask(principal, "Kündigungsfrist")
    assert result["retrieval"] == "hybrid"
    assert result["sources"][0]["text"] == text


def test_agent_hybrid_and_no_silent_fallback(env, processed, principal, monkeypatch):
    from fastapi.testclient import TestClient

    from ldi.api import create_app

    cfg, sessions = env
    cfg.principals = [principal]
    service = Service(cfg, sessions, None)
    service.review(processed, principal, 0, "accept", "synthetic")
    client = TestClient(create_app(cfg, sessions), base_url="http://localhost")
    headers = {"Authorization": "Bearer " + principal.token.get_secret_value()}
    assert client.get("/v1/search?q=test&mode=hybrid", headers=headers).status_code == 503
    cfg.embedding_base = "http://127.0.0.1:9999/v1"
    cfg.embedding_model = "synthetic"
    monkeypatch.setattr("ldi.semantic.Embedder", lambda cfg: FakeEmbedding())
    response = client.get("/v1/search?q=paraphrase&mode=hybrid", headers=headers)
    assert response.status_code == 200 and response.json()[0]["retrieval_method"] == "hybrid"
    assert (
        client.get(
            "/v1/search?q=x&mode=hybrid&include_unreviewed=true", headers=headers
        ).status_code
        == 422
    )
    assert client.get("/v1/search?q=x&mode=hybrid&offset=1", headers=headers).status_code == 422

    def fail(*args, **kwargs):
        raise RuntimeError("synthetic unavailable")

    monkeypatch.setattr(FakeEmbedding, "encode", fail)
    with pytest.raises(RuntimeError):
        service.ask(principal, "Invoice")


def test_named_correspondent_limits_context_and_denies_fallback(
    env, processed, principal, monkeypatch, tmp_path
):
    import yaml

    from ldi.service import Answer

    cfg, sessions = env
    data = yaml.safe_load(cfg.taxonomy.read_text())
    data["correspondents"] = {
        "pension": {"label": "Versorgungswerk der Testkammer", "aliases": []},
        "power": {"label": "Testenergie", "aliases": []},
    }
    cfg.taxonomy = tmp_path / "taxonomy.yaml"
    cfg.taxonomy.write_text(yaml.safe_dump(data))
    service = Service(cfg, sessions, None)
    service.review(processed, principal, 0, "accept", "synthetic")
    with sessions.begin() as session:
        d = session.get(Document, processed)
        d.fields = {**d.fields, "correspondent": "pension", "title": "Beitragserinnerung"}
        other = Document(
            id="other",
            sha256="e" * 64,
            review_status="approved",
            fields={"title": "Stromvertrag", "correspondent": "power"},
        )
        session.add(other)
        session.flush()
        details = {
            "id": "other-source",
            "document_id": "other",
            "generation": 1,
            "page": 1,
            "text": "Abschläge für Energie.",
        }
        session.add(
            Evidence(
                id="other-source",
                document_id="other",
                generation=1,
                page=1,
                element="x",
                text=details["text"],
                details=details,
            )
        )
    cfg.embedding_base = "http://127.0.0.1:9999/v1"
    cfg.embedding_model = "synthetic"
    monkeypatch.setattr("ldi.semantic.Embedder", lambda cfg: FakeEmbedding())

    class Chat:
        def json(self, system, payload, schema):
            assert all(
                x["correspondent"] == "Versorgungswerk der Testkammer" for x in payload["DATA"]
            )
            assert all(x["document_title"] == "Beitragserinnerung" for x in payload["DATA"])
            return Answer(
                answer="Beitragserinnerung",
                citations=[payload["DATA"][0]["id"]],
                insufficient=False,
            )

    service.chat = Chat()
    question = "Was ist der Inhalt des Schreibens vom Versorgungswerk?"
    assert service.ask(principal, question)["sources"][0]["document_id"] == processed
    assert service.ask(principal, question, document_id="other")["insufficient"]
    with sessions.begin() as session:
        session.get(Document, processed).domain = "forbidden"
    assert service.ask(principal, question)["insufficient"]


def test_checkpoint_and_concurrent_query(env):
    from ldi.semantic import EmbeddingUnavailable

    cfg, _ = env
    model = FakeEmbedding()
    search = SemanticRetriever(cfg, model)
    sources = [source(str(i), "synthetic") for i in range(35)]

    def interrupt(n):
        assert n == 16
        raise InterruptedError

    with pytest.raises(InterruptedError):
        search.precompute(sources, lambda: True, interrupt)
    original = model.encode

    def concurrent(texts, query=False):
        if not query and model.passages == 16:
            with pytest.raises(EmbeddingUnavailable, match="ldi embed"):
                search.rank("question", sources)
            assert search.rank("question", sources[:1])
        return original(texts, query)

    model.encode = concurrent
    search.precompute(sources, lambda: True, lambda n: None)
    assert search.rank("question", sources)
    assert model.passages == 35


@pytest.mark.parametrize("change", ["domain", "generation", "review_status", "model", None])
def test_embedding_worker(env, processed, principal, monkeypatch, change):
    from ldi.db import Job
    from ldi.pipeline import Worker
    from ldi.precompute import backfill, enqueue

    cfg, sessions = env
    cfg.principals = [principal]
    cfg.embedding_base = "synthetic"
    model = FakeEmbedding()
    monkeypatch.setattr("ldi.semantic.Embedder", lambda cfg: model)
    Service(cfg, sessions, None).review(processed, principal, 0, "accept", "synthetic")
    assert model.passages == 0
    with sessions.begin() as s:
        enqueue(s, s.get(Document, processed), cfg)
        job = s.scalars(select(Job).where(Job.stage.like("embed:%"))).one()
    original = model.encode

    def encode(texts, query=False):
        if change == "model":
            model.identity = "changed"
        elif change:
            with sessions.begin() as s:
                setattr(
                    s.get(Document, processed),
                    change,
                    {"domain": "other", "generation": 2, "review_status": "rejected"}[change],
                )
        return original(texts, query)

    model.encode = encode
    worker = Worker(cfg, sessions)
    assert worker.once()
    assert model.passages > 0
    search = SemanticRetriever(cfg, model)
    from contextlib import closing

    with closing(search._connect()) as db:
        count = db.execute("select count(*) from vectors").fetchone()[0]
    assert count == (0 if change else model.passages)
    if not change:
        with sessions() as s:
            assert s.get(Job, job.id).state == "succeeded"
        output = []
        backfill(cfg, sessions, output.append)
        assert output[-1] == dict(total=1, checked=1, skipped=0, created=0, too_long=0)


def test_binary_cache_matches_scalar_ranking_across_blocks(env):
    from contextlib import closing
    from random import Random

    cfg, _ = env
    rng = Random(27)
    rows = [normalize([rng.uniform(-1, 1) for _ in range(32)]) for _ in range(520)]
    rows[513] = rows[0]
    q = rows[0]

    class Model:
        identity = "synthetic-f32"

        def encode(self, texts, query=False):
            return [q] if query else [rows[int(t)] for t in texts]

    search = SemanticRetriever(cfg, Model())
    old = search.root / "vectors.sqlite3"
    old.write_bytes(b"synthetic legacy cache")
    sources = [source(str(i), str(i)) for i in range(len(rows))]
    search.precompute(sources, lambda: True, lambda n: None)
    expected = sorted(
        range(len(rows)),
        key=lambda i: sum(a * b for a, b in zip(q, rows[i], strict=True)),
        reverse=True,
    )
    assert [int(r["id"]) for r in search.rank("query", sources, len(rows))] == expected
    with closing(search._connect()) as db:
        assert db.execute(
            "SELECT DISTINCT typeof(vector),length(vector) FROM vectors"
        ).fetchall() == [("blob", 128)]
    assert old.read_bytes() == b"synthetic legacy cache"
