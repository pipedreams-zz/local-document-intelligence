"""Synthetische Prüfungen, keine Aussage zur realen OCR-Qualität."""

from types import SimpleNamespace
from unittest.mock import patch

import pytest
from conftest import FakeChat, FakeExtractor
from pydantic import SecretStr
from sqlalchemy import select

from ldi.config import Principal
from ldi.db import Document, Job
from ldi.domain import Extraction, Source
from ldi.jobs import NeedsReview
from ldi.ocr_consensus import ProductionExtractor, numeric_tokens
from ldi.pipeline import Worker
from ldi.service import Conflict, Forbidden, Service


def result(doc, text, engine):
    return Extraction(
        sources=[
            Source(
                id=engine,
                document_id=doc.id,
                sha256=doc.sha256,
                generation=doc.generation,
                page=1,
                element=engine,
                text=text,
            )
        ],
        markdown=text,
        docling={},
    )


def test_dual_preserves_both_and_flags_difference(env, tmp_path):
    cfg, _ = env
    cfg = cfg.model_copy(update={"extraction_mode": "apple_paddle"})
    doc = SimpleNamespace(id="d", sha256="s", generation=1)

    class Adapter:
        def __init__(self, text):
            self.text = text

        def extract(self, *args):
            return result(doc, self.text, "same-id")

    output = ProductionExtractor(
        cfg, Adapter("Betrag 1.234,56 EUR"), Adapter("Betrag 999,99 EUR")
    ).extract(None, doc, tmp_path / "out")
    assert len({s.id for s in output.sources}) == 2
    assert [s.engine for s in output.sources] == ["apple", "paddle"]
    assert output.sources[0].text == "Betrag 1.234,56 EUR"
    assert output.docling["ocr_comparison"]["differences"][0]["apple_only"] == ["1234.56"]
    assert numeric_tokens("1.234,56") == numeric_tokens("1234.56")


def test_failed_secondary_keeps_primary(env, tmp_path):
    cfg, _ = env
    cfg = cfg.model_copy(update={"extraction_mode": "apple_paddle"})
    doc = SimpleNamespace(id="d", sha256="s", generation=1)

    class Primary:
        def extract(self, *args):
            return result(doc, "87,80 EUR", "a")

    class Failed:
        def extract(self, *args):
            raise NeedsReview("private text must not leak")

    output = ProductionExtractor(cfg, Primary(), Failed()).extract(None, doc, tmp_path / "out")
    assert output.sources[0].text == "87,80 EUR"
    assert output.docling["ocr_comparison"]["status"] == "incomplete"
    assert "private text" not in output.model_dump_json()


def test_docling_request_idempotent_authorized_and_preserves_review(env, processed, principal):
    cfg, sessions = env
    service = Service(cfg, sessions, FakeChat())
    reviewer = Principal(
        actor="review", token=SecretStr("r" * 32), role="review", domains=principal.domains
    )
    with sessions.begin() as s:
        doc = s.get(Document, processed)
        doc.fields = {"title": "Manuell bestätigt", "evidence": {}}
        doc.review_status = "approved"
        doc.revision = 4
        generation = doc.generation
    assert service.request_docling(reviewer, processed, generation)["state"] == "pending"
    service.request_docling(reviewer, processed, generation)
    with pytest.raises(Conflict):
        service.request_docling(reviewer, processed, generation + 1)
    with pytest.raises(Forbidden):
        service.request_docling(reviewer.model_copy(update={"role": "read"}), processed, generation)
    with pytest.raises(Forbidden):
        service.request_docling(
            reviewer.model_copy(update={"domains": set()}), processed, generation
        )
    with patch("ldi.pipeline.DoclingAdapter", return_value=FakeExtractor()):
        assert Worker(cfg, sessions, chat=FakeChat()).once()
    with sessions() as s:
        doc = s.get(Document, processed)
        assert doc.fields["title"] == "Manuell bestätigt"
        assert (doc.revision, doc.review_status, doc.generation) == (4, "approved", generation)
        jobs = list(
            s.scalars(select(Job).where(Job.document_id == processed, Job.stage == "ocr:docling"))
        )
        assert len(jobs) == 1 and jobs[0].state == "succeeded"
    detail = service.review_detail(processed, reviewer)
    assert detail["docling_check"]["secondary"]["fields"]["title"] == "Invoice"
    assert detail["fields"]["title"] == "Manuell bestätigt"
    sources = service.sources(processed, reviewer)
    assert any(s.get("engine") == "docling-check" for s in sources)


def test_classification_uses_all_engines_in_one_context():
    from ldi.ocr_consensus import classify_compared

    doc = SimpleNamespace(id="d", sha256="s", generation=1)
    a, b = result(doc, "Total 119 EUR", "a"), result(doc, "Net 90 Tax 19 Expenses 10", "b")
    a.sources[0].engine, b.sources[0].engine = "apple", "paddle"
    calls = []

    class Chat:
        def classify(self, sources, taxonomy):
            calls.append(sources)
            assert {s.engine for s in sources} == {"apple", "paddle"}
            return {
                "fields": {
                    "amount": "119",
                    "additional_expenses": "10",
                    "evidence": {"amount": ["a"], "additional_expenses": ["b"]},
                },
                "coverage": {"complete": True},
                "conflicts": [],
            }

    proposal = classify_compared(
        Chat(), Extraction(sources=a.sources + b.sources, markdown="", docling={}), None
    )
    assert len(calls) == 1
    assert proposal["fields"]["evidence"]["additional_expenses"] == ["b"]
    assert proposal["joint_ocr"]["engines"] == ["apple", "paddle"]
    assert proposal["conflicts"] == []


def test_joint_request_preserves_draft_and_manual_fields(env, processed, principal):
    cfg, sessions = env
    service = Service(cfg, sessions, FakeChat())
    detail = service.review_detail(processed, principal)
    service.save_draft(
        processed,
        principal,
        detail["revision"],
        detail["generation"],
        {"title": "Manueller Entwurf"},
        "Notiz",
    )
    detail = service.review_detail(processed, principal)
    with pytest.raises(Conflict):
        service.request_joint(principal, processed, detail["generation"] + 1)
    with pytest.raises(Forbidden):
        service.request_joint(
            principal.model_copy(update={"role": "read"}), processed, detail["generation"]
        )
    with pytest.raises(Forbidden):
        service.request_joint(
            principal.model_copy(update={"domains": set()}), processed, detail["generation"]
        )
    service.request_joint(principal, processed, detail["generation"])
    service.request_joint(principal, processed, detail["generation"])
    assert Worker(cfg, sessions, chat=FakeChat()).once()
    after = service.review_detail(processed, principal)
    assert after["draft"] == detail["draft"]
    assert after["fields"] == detail["fields"]
    assert after["revision"] == detail["revision"]
    assert after["proposal"]["joint_ocr"]["status"] == "completed"
    with sessions() as session:
        assert len(list(session.scalars(select(Job).where(Job.stage == "classify:joint")))) == 1


def test_stale_docling_result_cannot_commit(env, processed, principal):
    from ldi.db import Evidence
    from ldi.jobs import LostLease

    cfg, sessions = env
    service = Service(cfg, sessions, FakeChat())
    with sessions() as s:
        generation = s.get(Document, processed).generation
    service.request_docling(principal, processed, generation)
    worker = Worker(cfg, sessions, chat=FakeChat())
    job = worker.queue.claim(worker.owner)
    with sessions() as s:
        doc = s.get(Document, processed)

    class ReindexDuringOCR(FakeExtractor):
        def extract(self, *args):
            service.reindex(principal, processed)
            return super().extract(*args)

    with patch("ldi.pipeline.DoclingAdapter", return_value=ReindexDuringOCR()):
        with pytest.raises(LostLease):
            worker.docling_check(job, doc)
    with sessions() as s:
        assert not any(
            e.details.get("engine") == "docling-check" for e in s.scalars(select(Evidence))
        )


def test_comparison_ignores_decimal_scale_and_tag_order():
    from ldi.ocr_consensus import same_value

    assert same_value("amount", "1234.00", "1234.0")
    assert same_value("tags", ["a", "b"], ["b", "a"])
    assert not same_value("invoice_number", "001", "1")


def test_secondary_safe_reason_is_preserved(env, tmp_path):
    cfg, _ = env
    cfg = cfg.model_copy(update={"extraction_mode": "apple_paddle"})
    doc = SimpleNamespace(id="d", sha256="s", generation=1)

    class Primary:
        def extract(self, *args):
            return result(doc, "87,80 EUR", "a")

    class Failed:
        def extract(self, *args):
            raise NeedsReview("paddle_repetition_loop")

    output = ProductionExtractor(cfg, Primary(), Failed()).extract(None, doc, tmp_path / "out")
    assert output.docling["ocr_comparison"]["error"] == "paddle_repetition_loop"
    assert output.sources[0].text == "87,80 EUR"


def test_pages_without_text_reach_review_proposal():
    from ldi.ocr_consensus import classify_compared

    doc = SimpleNamespace(id="d", sha256="s", generation=1)
    extraction = result(doc, "87,80 EUR", "a")
    extraction.docling = {"apple": {"pages": [{"page": 1}, {"page": 2, "status": "no_text"}]}}
    proposal = classify_compared(FakeChat(), extraction, {})
    assert proposal["ocr_pages_without_text"] == [2]


def test_docling_page_mapping_does_not_abort_classification():
    from ldi.ocr_consensus import classify_compared

    doc = SimpleNamespace(id="d", sha256="s", generation=1)
    extraction = result(doc, "87,80 EUR", "a")
    # Struktur von DoclingDocument.export_to_dict(): Objekt nach Seitennummer, keine Liste.
    extraction.docling = {
        "schema_name": "DoclingDocument",
        "pages": {"1": {"size": {"width": 595.0, "height": 842.0}, "page_no": 1}},
    }
    proposal = classify_compared(FakeChat(), extraction, {})
    assert proposal["ocr_pages_without_text"] == []
    assert proposal["joint_ocr"]["engines"] == ["docling"]


def test_joint_rejects_artifact_from_other_generation(env, processed, principal):
    import json

    from ldi.db import Artifact
    from ldi.intake import digest

    cfg, sessions = env
    service = Service(cfg, sessions, FakeChat())
    before = service.review_detail(processed, principal)
    with sessions.begin() as s:
        artifact = s.scalar(
            select(Artifact).where(Artifact.document_id == processed, Artifact.kind == "provenance")
        )
        path = cfg.data_root / artifact.relative_path
        data = json.loads(path.read_text())
        data["sources"][0]["generation"] += 1
        path.write_text(json.dumps(data))
        artifact.sha256 = digest(path)
    service.request_joint(principal, processed, before["generation"])
    assert Worker(cfg, sessions, chat=FakeChat()).once()
    after = service.review_detail(processed, principal)
    assert after["proposal"] == before["proposal"]
    assert (
        next(j for j in after["jobs"] if j["stage"] == "classify:joint")["state"] == "needs_review"
    )


def test_joint_recheck_does_not_reopen_rejected_review(env, processed, principal):
    cfg, sessions = env
    service = Service(cfg, sessions, FakeChat())
    service.review(processed, principal, 0, "reject", "Synthetische Ablehnung")
    before = service.review_detail(processed, principal)
    service.request_joint(principal, processed, before["generation"])
    assert Worker(cfg, sessions, chat=FakeChat()).once()
    after = service.review_detail(processed, principal)
    assert after["review_status"] == "rejected"
    assert after["revision"] == before["revision"]
    assert after["fields"] == before["fields"]
