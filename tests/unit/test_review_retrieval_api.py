import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from ldi.api import create_app
from ldi.config import Principal
from ldi.db import Document
from ldi.domain import Proposal
from ldi.jobs import NeedsReview
from ldi.service import Answer, Conflict, Forbidden, Service


def test_review_conflict_and_reprocess(env, processed, principal):
    cfg, sessions = env
    service = Service(cfg, sessions, None)
    service.review(processed, principal, 0, "accept", "verified")
    with pytest.raises(Conflict):
        service.review(processed, principal, 0, "accept", "stale")
    before = service.review_detail(processed, principal)["fields"]
    service.reindex(principal, processed)
    assert service.review_detail(processed, principal)["fields"] == before
    assert service.sources(processed, principal)
    assert service.search(principal, "Invoice") == []  # stale extraction hidden


def test_unreviewed_excluded_and_domains(env, processed, principal):
    cfg, sessions = env
    service = Service(cfg, sessions, None)
    assert service.search(principal, "Invoice") == []
    assert service.search(principal, "Invoice", include_unreviewed=True)
    service.review(processed, principal, 0, "accept", "verified")
    assert service.search(principal, "Invoice")[0]["page"] == 1
    denied = principal.model_copy(update={"domains": {"other"}})
    assert service.search(denied, "Invoice") == []
    with pytest.raises(Forbidden):
        service.sources(processed, denied)
    assert service.search(principal, "' OR 1=1 --") == []
    with sessions.begin() as s:
        s.get(Document, processed).active = False
    assert service.search(principal, "Invoice") == []


def test_invented_citation(env, processed, principal):
    cfg, sessions = env

    class BadChat:
        def json(self, *args):
            return Answer(answer="fake", citations=["invented"], insufficient=False)

    service = Service(cfg, sessions, BadChat())
    service.review(processed, principal, 0, "accept", "verified")
    with pytest.raises(NeedsReview):
        service.ask(principal, "Invoice")
    assert service.ask(principal, "not found")["insufficient"]


def test_unsupported_review(env, processed, principal):
    cfg, sessions = env
    service = Service(cfg, sessions, None)
    with pytest.raises(NeedsReview):
        service.review(processed, principal, 0, "correct", "bad", {"title": "unproven"})
    with pytest.raises(NeedsReview):
        service.review(processed, principal, 0, "correct", "bad", {"type": "invented"})


def test_api_auth_roles_limits(env, processed, principal):
    cfg, sessions = env
    reader = Principal(
        actor="reader", token=SecretStr("r" * 32), role="read", domains={"unclassified"}
    )
    cfg.principals = [principal, reader]
    client = TestClient(create_app(cfg, sessions), raise_server_exceptions=False)
    assert client.get("/v1/reviews").status_code == 401
    headers = {"Authorization": "Bearer " + "r" * 32}
    assert client.get("/v1/reviews", headers=headers).status_code == 403
    assert client.post("/v1/control/pause", headers=headers).status_code == 403
    assert (
        client.post(
            "/v1/reviews/" + processed,
            headers=headers,
            json={"revision": 0, "action": "accept", "reason": "test"},
        ).status_code
        == 403
    )
    assert client.post("/v1/ask", headers=headers, content=b"x" * 70000).status_code == 413
    response = client.post(
        "/v1/ask", headers=headers, json={"query": "x", "secret": "SHOULD_NOT_ECHO"}
    )
    assert response.status_code == 422 and "SHOULD_NOT_ECHO" not in response.text
    cfg.requests_per_minute = 1
    assert client.get("/v1/reviews", headers=headers).status_code == 429


def test_money():
    with pytest.raises(ValueError):
        Proposal(amount="10", net="8", tax="4", currency="EUR")
    with pytest.raises(ValueError):
        Proposal(amount="10")
    assert Proposal().document_date is None


def test_rights_revoked_during_answer(env, processed, principal):
    cfg, sessions = env

    class RevokingChat:
        def json(self, system, payload, schema):
            with sessions.begin() as s:
                s.get(Document, processed).active = False
            return Answer(
                answer="supported", citations=[payload["DATA"][0]["id"]], insufficient=False
            )

    service = Service(cfg, sessions, RevokingChat())
    service.review(processed, principal, 0, "accept", "verified")
    with pytest.raises(Forbidden):
        service.ask(principal, "Invoice")


def test_reprocess_keeps_archive_recovery_job(env, processed, principal):
    from sqlalchemy import select

    from ldi.db import Job

    cfg, sessions = env
    cfg.paperless_enabled = True
    Service(cfg, sessions, None).reindex(principal, processed)
    with sessions() as s:
        stages = set(
            s.scalars(select(Job.stage).where(Job.document_id == processed, Job.generation == 2))
        )
        assert stages == {"extract", "archive"}


def test_natural_question_and_exact_totals(env, processed, principal):
    cfg, sessions = env

    class CitingChat:
        def json(self, system, payload, schema):
            return Answer(answer="10 EUR", citations=[payload["DATA"][0]["id"]], insufficient=False)

    service = Service(cfg, sessions, CitingChat())
    source_id = service.sources(processed, principal)[0]["id"]
    service.review(
        processed,
        principal,
        0,
        "correct",
        "checked",
        {
            "amount": "10.00",
            "currency": "EUR",
            "evidence": {"amount": [source_id], "currency": [source_id]},
        },
    )
    assert service.ask(principal, "How much is the Invoice?")["answer"] == "10 EUR"
    totals = service.totals(principal, "EUR")
    assert totals["sum"] == "10.00" and totals["included"] == 1
    assert totals["excluded"] == 0
    assert (
        service.totals(principal.model_copy(update={"domains": {"forbidden"}}), "EUR")["included"]
        == 0
    )


def test_additional_expenses_require_consistent_total():
    p = Proposal(amount="119", net="90", tax="19", additional_expenses="10", currency="EUR")
    assert str(p.additional_expenses) == "10"
    with pytest.raises(ValueError):
        Proposal(amount="118", net="90", tax="19", additional_expenses="10", currency="EUR")
    for value in ("NaN", "Infinity", "-Infinity"):
        with pytest.raises(ValueError):
            Proposal(additional_expenses=value, currency="EUR")
    with pytest.raises(ValueError):
        Proposal(additional_expenses="10")


def test_review_expenses_error_and_evidence(env, processed, principal):
    cfg, sessions = env
    cfg.principals = [principal]
    client = TestClient(create_app(cfg, sessions), raise_server_exceptions=False)
    headers = {"Authorization": "Bearer " + principal.token.get_secret_value()}
    service = Service(cfg, sessions, None)
    fields = service.review_detail(processed, principal)["proposal"]["fields"]
    fields.update(amount="119", net="90", tax="19", additional_expenses="10", currency="EUR")
    evidence = service.sources(processed, principal)[0]["id"]
    for key in ("amount", "net", "tax", "currency"):
        fields.setdefault("evidence", {})[key] = [evidence]
    body = {"revision": 0, "action": "correct", "reason": "Synthetische Prüfung", "fields": fields}
    assert client.post("/v1/reviews/" + processed, headers=headers, json=body).status_code == 422
    fields["evidence"]["additional_expenses"] = [evidence]
    fields["amount"] = "118"
    response = client.post("/v1/reviews/" + processed, headers=headers, json=body)
    assert response.status_code == 422
    assert response.json()["error"] == "inconsistent_amounts"
    fields["amount"] = "119"
    assert client.post("/v1/reviews/" + processed, headers=headers, json=body).status_code == 200
    assert service.review_detail(processed, principal)["fields"]["additional_expenses"] == "10"


@pytest.mark.parametrize("value", ["€", "Euro", "eur", " EUR "])
def test_review_currency_aliases_and_safe_field_errors(env, processed, principal, value):
    from ldi.review_ui import create_review_app

    cfg, sessions = env
    cfg.principals = [principal]
    principal.role = "review"
    client = TestClient(create_review_app(cfg, sessions, "test", principal), base_url="http://localhost")
    headers = {"X-LDI-Review-Session": "test"}
    url = "/backend/v1/reviews/" + processed
    source = Service(cfg, sessions, None).sources(processed, principal)[0]["id"]
    fields = {"amount": "10", "evidence": {"amount": [source]}}
    body = {"revision": 0, "action": "correct", "reason": "Test", "fields": fields}

    def check(code, field):
        response = client.post(url, headers=headers, json=body)
        assert response.status_code == 422
        assert response.json() == {"error": code, "field": field}

    check("missing_currency", "currency")
    fields["currency"] = value
    check("missing_evidence", "currency")
    fields["evidence"]["currency"] = [source]
    fields["due_date"] = "2030-02-31"
    check("invalid_date", "due_date")
    del fields["due_date"]
    fields["title"] = "x" * 301
    check("invalid_values", "title")
    del fields["title"]
    assert client.post(url, headers=headers, json=body).status_code == 200
    assert Service(cfg, sessions, None).review_detail(processed, principal)["fields"]["currency"] == "EUR"
