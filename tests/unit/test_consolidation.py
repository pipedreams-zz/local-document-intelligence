from ldi.adapters.chat import Chat
from ldi.domain import ClaimDraft, Source
from ldi.jobs import NeedsReview
from ldi.taxonomy import Taxonomy


def classify(env, monkeypatch, variants, fail=False):
    cfg, _ = env
    chat = Chat(cfg.model_copy(update={"context_tokens": 65536}))
    sources = [
        Source(
            id=str(i),
            document_id="synthetic",
            sha256="d",
            generation=1,
            page=i + 1,
            element="text",
            text=" ".join(row.values()),
        )
        for i, row in enumerate(variants)
    ]
    monkeypatch.setattr(chat, "groups", lambda *_: [[dict(id=s.id, text=s.text)] for s in sources])

    def respond(system, payload, schema):
        if payload["stage"] == "consolidation":
            assert len(payload["variants"]["title"]) == 2
            if fail:
                raise NeedsReview("invalid_model_output")
            return schema(equivalent_fields=["title", "recipient_name", "summary", "amount"])
        i = payload["DATA"][0]["id"]
        return ClaimDraft(
            claims=[dict(field=k, value=v, source_ids=[i]) for k, v in variants[int(i)].items()]
        )

    monkeypatch.setattr(chat, "json", respond)
    return chat.classify(sources, Taxonomy(cfg.taxonomy))


def test_different_wording_keeps_evidence_and_protects_material_conflicts(env, monkeypatch):
    result = classify(
        env,
        monkeypatch,
        [
            dict(
                title="Vertrag zur Miete",
                recipient_name="Test A",
                summary="Laufzeit 3 Monate",
                amount="10.00 EUR",
            ),
            dict(
                title="Mietvertrag",
                recipient_name="Test B",
                summary="Laufzeit 6 Monate",
                amount="15.00 EUR",
            ),
            dict(title="Mietvertrag"),
        ],
    )
    assert result["conflicts"] == ["amount", "recipient_name", "summary"]
    info = result["consolidation"]
    assert info["equivalent"] == ["title"]
    assert info["alternatives"]["title"][1] == dict(value="Mietvertrag", source_ids=["1", "2"])
    assert result["fields"]["evidence"]["title"] == ["0"]
    assert info["alternatives"]["amount"][1]["source_ids"] == ["1"]


def test_placeholder_and_identical_values(env, monkeypatch):
    result = classify(
        env,
        monkeypatch,
        [
            dict(
                title="Test  Dokument",
                contract_reference="Vertrag Nr. [nicht ausgefüllt]",
                recipient_name="Test e.V.",
            ),
            dict(title="Test Dokument", recipient_name="Test e. V"),
        ],
    )
    assert result["conflicts"] == []
    assert result["fields"]["contract_reference"] is None
    assert result["fields"]["evidence"]["title"] == ["0", "1"]
    assert result["consolidation"]["status"] == "not_needed"


def test_invalid_response_cannot_drop_conflicts(env, monkeypatch):
    result = classify(env, monkeypatch, [dict(title="Angebot"), dict(title="Auftrag")], True)
    assert result["conflicts"] == ["title"]
    assert result["consolidation"]["status"] == "unavailable"


def test_synthetic_document_pairs(env, monkeypatch):
    cases = [
        ("Rechnung", "amount", "139.00 EUR", "139,00 EUR", []),
        ("Vertrag", "document_date", "2030-03-04", "04.03.2030", []),
        ("Bescheid", "due_date", "2030-05-04", "2030-05-05", ["due_date"]),
        ("Scan", "invoice_number", "AB-102", "AB-1O2", ["invoice_number"]),
        ("Tabelle", "net", "120.00 EUR", "1120.00 EUR", ["net"]),
    ]
    for title, field, first, second, expected in cases:
        variants = [{"title": title, field: value} for value in (first, second)]
        result = classify(env, monkeypatch, variants)
        assert result["conflicts"] == expected, title
        if not expected:
            assert set(result["fields"]["evidence"][field]) == {"0", "1"}, title
