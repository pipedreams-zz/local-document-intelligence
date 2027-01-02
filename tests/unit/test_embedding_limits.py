"""Paketgrenzen mit einem nachgebildeten Server, der wie llama.cpp nach Token ablehnt."""

import json
import re

import httpx
import pytest
from sqlalchemy import select

from ldi.db import Evidence, Job
from ldi.pipeline import Worker
from ldi.precompute import backfill
from ldi.semantic import (
    Embedder,
    EmbeddingRejected,
    EmbeddingTooLarge,
    EmbeddingUnauthorized,
    EmbeddingUnavailable,
    SemanticRetriever,
)
from ldi.service import Service

PROSE = "Der Auftraggeber bestätigt die Lieferung der bestellten Ware. " * 19
NUMBERS = "1047,35 2210,90 3385,15 4471,60 " * 37


def tokens(text):
    """Grobe Näherung: Ziffern und Satzzeichen zählen einzeln, Wörter zu vier Zeichen."""
    words = re.findall(r"[^\W\d_]+", text)
    return len(re.findall(r"[\d.,|]", text)) + sum(1 + len(w) // 4 for w in words)


class Server:
    def __init__(self, monkeypatch, context):
        self.context, self.sizes = context, []
        monkeypatch.setattr(httpx.HTTPTransport, "handle_request", self.handle)

    def handle(self, request):
        inputs = json.loads(request.read())["input"]
        self.sizes.append(len(inputs))
        if sum(map(tokens, inputs)) > self.context:
            error = {"error": {"code": 500, "message": "Context size has been exceeded."}}
            return httpx.Response(500, json=error)
        data = [{"index": i, "embedding": [1.0, 0.5]} for i in range(len(inputs))]
        return httpx.Response(200, json={"data": data})


@pytest.fixture
def endpoint(env):
    cfg, sessions = env
    cfg.embedding_base, cfg.embedding_model = "http://localhost/v1", "synthetic"
    return cfg, sessions


def source(number, text):
    return dict(id=str(number), document_id="doc", generation=1, text=text[:1000], page=1)


def test_numeric_batches_are_divided(endpoint, monkeypatch):
    cfg, _ = endpoint
    server = Server(monkeypatch, 6000)
    search = SemanticRetriever(cfg)
    prose = [source(i, f"{i} {PROSE}") for i in range(16)]
    search.precompute(prose, lambda: True, lambda n: None)
    assert server.sizes == [16]  # Fließtext passt unverändert in ein Paket
    server.sizes.clear()
    created = []
    numbers = [source(100 + i, f"{i} {NUMBERS}") for i in range(16)]
    search.precompute(numbers, lambda: True, created.append)
    assert server.sizes[0] == 16 and 1 < server.sizes[-1] < 16
    assert created == [16] and search.count_too_long(numbers) == 0
    questions = [source(200 + i, f"{i} {NUMBERS}") for i in range(16)]
    assert search.rank("Betrag", questions)  # dieselbe Teilung bei Fragen


def test_single_long_passage_does_not_block_others(endpoint, monkeypatch):
    cfg, _ = endpoint
    server = Server(monkeypatch, 500)
    search = SemanticRetriever(cfg)
    sources = [source(0, "Sonderposten " + NUMBERS)] + [source(i, f"Text {i}") for i in range(1, 6)]
    created = []
    assert search.precompute(sources, lambda: True, created.append)
    assert created == [5] and search.count_too_long(sources) == 1
    server.sizes.clear()
    assert "0" in {hit["id"] for hit in search.rank("Sonderposten", sources)}
    assert server.sizes == [1]  # nur die Frage, kein erneuter Versuch
    server.context = 10000
    search.precompute(sources, lambda: True, created.append)
    assert created == [5, 1] and search.count_too_long(sources) == 0


def test_worker_and_backfill_report_long_passage(endpoint, processed, principal, monkeypatch):
    cfg, sessions = endpoint
    cfg.principals = [principal]
    with sessions.begin() as s:
        row = s.scalars(select(Evidence).filter_by(document_id=processed)).first()
        row.details = {**row.details, "text": PROSE[:990] + " " * 10 + NUMBERS[:1000]}
    server = Server(monkeypatch, 500)
    Service(cfg, sessions, None).review(processed, principal, 0, "accept", "synthetic")
    worker = Worker(cfg, sessions)
    assert worker.once()

    def job():
        with sessions() as s:
            return s.scalars(select(Job).where(Job.stage.like("embed:%"))).one()

    assert (job().state, job().error) == (
        "needs_review",
        "NeedsReview:embedding_passages_too_long",
    )
    output = []
    backfill(cfg, sessions, output.append)
    assert output[-1]["too_long"] == 1 and output[-1]["skipped"] == 0
    server.context = 10000
    Service(cfg, sessions, None).retry(principal, job().id)
    assert worker.once()
    assert (job().state, job().error) == ("succeeded", None)


@pytest.mark.parametrize(
    ("status", "body", "expected"),
    [
        (401, "", EmbeddingUnauthorized),
        (403, "", EmbeddingUnauthorized),
        (413, "", EmbeddingTooLarge),
        (400, "This model's maximum context length is 512 tokens", EmbeddingTooLarge),
        (500, "input is too large to process. increase the physical batch size", EmbeddingTooLarge),
        (400, "unknown model", EmbeddingRejected),
        (404, "model not found", EmbeddingRejected),
        (429, "rate limit exceeded", EmbeddingRejected),
        (503, "Loading model", EmbeddingRejected),
    ],
)
def test_errors_are_distinct(endpoint, monkeypatch, status, body, expected):
    cfg, _ = endpoint
    monkeypatch.setattr(
        httpx.HTTPTransport, "handle_request", lambda *a: httpx.Response(status, text=body)
    )
    with pytest.raises(EmbeddingUnavailable) as error:
        Embedder(cfg).encode(["Text"])
    assert type(error.value) is expected
    assert not body or body not in str(error.value)
