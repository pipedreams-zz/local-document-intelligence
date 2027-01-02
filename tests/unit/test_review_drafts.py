"""Zwischenstände bleiben von Freigabe und Synchronisierung getrennt (synthetisch)."""

from conftest import FakeChat, FakeExtractor
from sqlalchemy import select

from ldi.db import Document, Job, Outbox, ReviewDraft
from ldi.pipeline import Worker
from ldi.service import Service
from tests.unit.test_review_ui import browser


def detail(client, headers, doc):
    return client.get("/backend/v1/reviews/" + doc, headers=headers).json()


def test_save_incomplete_reload_reprocess_preserves_draft_and_sources(env, processed):
    cfg, sessions = env
    client, headers = browser(env)
    before = detail(client, headers, processed)
    source = client.get("/backend/v1/documents/" + processed + "/sources", headers=headers).json()[
        0
    ]["id"]
    body = {
        "revision": before["revision"],
        "generation": before["generation"],
        "fields": {"title": "Zwischenstand", "amount": "12,", "evidence": {"title": [source]}},
        "reason": "Datum noch offen",
    }
    path = "/backend/v1/reviews/" + processed
    assert client.put(path + "/draft", headers=headers, json=body).status_code == 200
    saved = detail(client, headers, processed)
    assert saved["draft"]["fields"] == body["fields"] and saved["draft"]["reason"] == body["reason"]
    assert saved["review_status"] == "pending" and saved["fields"] == {}
    assert client.put(path + "/draft", headers=headers, json=body).status_code == 409
    version = {k: saved[k] for k in ["revision", "generation"]}
    assert client.post(path + "/reprocess", headers=headers, json=version).status_code == 200
    assert client.post(path + "/reprocess", headers=headers, json=version).status_code == 409
    worker = Worker(cfg, sessions, FakeExtractor(), FakeChat())
    assert worker.once() and worker.once()
    after = detail(client, headers, processed)
    assert after["draft"] == saved["draft"]
    assert after["generation"] == saved["generation"] + 1
    assert source in [
        s["id"]
        for s in client.get(
            "/backend/v1/documents/" + processed + "/sources", headers=headers
        ).json()
    ]
    with sessions() as s:
        assert not list(s.scalars(select(Outbox)))
        assert not any(j.stage.startswith("sync:") for j in s.scalars(select(Job)))


def test_draft_does_not_replace_approved_fields_and_requires_valid_final_review(
    env, processed, principal
):
    cfg, sessions = env
    svc = Service(cfg, sessions, FakeChat())
    svc.review(processed, principal, 0, "accept", "Original geprüft")
    client, headers = browser(env)
    row = detail(client, headers, processed)
    path = "/backend/v1/reviews/" + processed
    body = {
        "revision": row["revision"],
        "generation": row["generation"],
        "fields": {"title": "Noch ohne Beleg"},
        "reason": "Unfertig",
    }
    assert client.put(path + "/draft", headers=headers, json=body).status_code == 200
    row = detail(client, headers, processed)
    assert row["fields"]["title"] == "Invoice" and row["review_status"] == "pending"
    final = {
        "revision": row["revision"],
        "generation": row["generation"],
        "action": "correct",
        "reason": "Fertig",
        "fields": body["fields"],
    }
    assert client.post(path, headers=headers, json=final).status_code == 422
    final["fields"] = {**row["fields"], "title": "Jetzt geprüft"}
    assert client.post(path, headers=headers, json=final).status_code == 200
    assert detail(client, headers, processed)["draft"] is None
    assert detail(client, headers, processed)["fields"]["title"] == "Jetzt geprüft"


def test_draft_access_values_and_stale_generation(env, processed):
    client, headers = browser(env)
    row = detail(client, headers, processed)
    body = {
        "revision": row["revision"],
        "generation": row["generation"],
        "fields": {"title": "Entwurf"},
    }
    path = "/backend/v1/reviews/" + processed
    assert client.put(path + "/draft", json=body).status_code == 401
    assert (
        client.put(path + "/draft", headers=headers, json={**body, "generation": 999}).status_code
        == 409
    )
    assert (
        client.put(
            path + "/draft", headers=headers, json={**body, "fields": {"unexpected": "x"}}
        ).status_code
        == 422
    )
    assert (
        client.put(
            path + "/draft",
            headers=headers,
            json={**body, "fields": {"evidence": {"title": ["foreign"]}}},
        ).status_code
        == 422
    )
    assert (
        client.put(
            path + "/draft", headers=headers, json={**body, "fields": {"domain": "private"}}
        ).status_code
        == 404
    )
    cfg, sessions = env
    with sessions.begin() as s:
        s.get(Document, processed).domain = "private"
    assert (
        client.post(
            path + "/reprocess",
            headers=headers,
            json={k: body[k] for k in ["revision", "generation"]},
        ).status_code
        == 404
    )
    assert client.put(path + "/draft", headers=headers, json=body).status_code == 404
    with sessions() as s:
        assert s.get(ReviewDraft, processed) is None


def test_resolution_saved_only_for_matching_proposal(env, processed):
    _, sessions = env
    client, headers = browser(env)
    path = "/backend/v1/reviews/" + processed
    source = client.get("/backend/v1/documents/" + processed + "/sources", headers=headers).json()[
        0
    ]["id"]
    with sessions.begin() as s:
        doc = s.get(Document, processed)
        doc.proposal = {
            **doc.proposal,
            "conflicts": ["type"],
            "consolidation": {
                "alternatives": {
                    "type": [
                        {"value": "contract", "source_ids": [source]},
                        {"value": "invoice", "source_ids": [source]},
                    ]
                }
            },
        }
    before = detail(client, headers, processed)
    body = {
        "generation": before["generation"],
        "revision": before["revision"],
        "fields": {"type": "contract", "evidence": {"type": [source]}},
        "resolved": ["type", "amount"],
    }
    assert client.put(path + "/draft", headers=headers, json=body).status_code == 200
    saved = detail(client, headers, processed)
    assert saved["draft"]["resolved"] == ["type"]
    assert saved["review_status"] == "pending"
    with sessions.begin() as s:
        doc = s.get(Document, processed)
        doc.proposal = {**doc.proposal, "new_analysis": True}
    assert detail(client, headers, processed)["draft"]["resolved"] == []
    body["revision"] = saved["revision"]
    body["fields"]["type"] = "other"
    assert client.put(path + "/draft", headers=headers, json=body).status_code == 200
    assert detail(client, headers, processed)["draft"]["resolved"] == []
