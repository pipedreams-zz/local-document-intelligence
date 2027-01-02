from __future__ import annotations

import random
import time
from contextlib import contextmanager
from threading import Event, Thread

import httpx
from sqlalchemy import or_, select, update

from ldi.db import Control, Document, Job, Outbox


class LostLease(Exception):
    pass


class NeedsReview(Exception):
    pass


_MESSAGES = {
    "metadata_conflict": "Archivdaten wurden geändert. Unterschiede vor dem Abgleich prüfen.",
    "archive_check": "Übertragung unterbrochen. Archivstatus wird ohne neuen Upload abgeglichen.",
    "docling_models_not_configured": "Docling-Modelle nicht eingerichtet. OCR-Profil und Modellordner prüfen.",
    "docling_models_missing": "Docling-Modelle fehlen. Modelle bereitstellen und erneut starten.",
    "docling_failed": "Docling konnte die Datei nicht lesen. Modelle und PDF im OCR-Labor prüfen.",
    "empty_extraction": "Kein Text erkannt. Original und OCR-Profil prüfen.",
    "no_supported_fields": "Keine belegbaren Angaben. OCR-Text prüfen und Angaben ergänzen.",
    "context_budget": "Kontext zu klein. Modell und Kontextgröße prüfen.",
    "invalid_model_output": "Ungültige Modellantwort. Modell und Ausgabegrenze prüfen.",
    "classification_deadline": "Zeitlimit erreicht. Modelllast und Zeitlimit prüfen.",
    "embedding_passages_too_long": "Abschnitte zu lang. Serverkontext erhöhen und Index erneut berechnen.",
    "server_unavailable": "Dienst nicht erreichbar oder ausgelastet. Verbindung und Dienst prüfen.",
    "model_inactive": "Modell nicht verfügbar. Modell aktivieren und Modell-ID prüfen.",
    "access_denied": "Zugriff verweigert. Berechtigungen prüfen.",
    "request_rejected": "Dienst lehnt Anfrage ab. Konfiguration prüfen.",
    "attempts_exhausted": "Ausführung unterbrochen. Worker prüfen und erneut starten.",
    "configuration_changed_reprocess_required": "Konfiguration geändert. Dokument neu erkennen.",
    "apple_vision_failed": "Apple Vision fehlgeschlagen. OCR-Dienst und Original prüfen.",
    "missing_original": "Original fehlt. Dokumentablage prüfen.",
}


def job_info(job):
    """Feste Texte statt Serverantworten oder fremder Fehlerdetails."""
    code = (job.error or "").removeprefix("NeedsReview:")
    if job.state not in {"failed", "needs_review", "retry_wait"}:
        return None
    if code in {"ConnectError", "ReadTimeout", "ConnectTimeout", "EmbeddingUnavailable"}:
        code = "server_unavailable"
    fallback = (
        "Vorgang manuell prüfen. Vor Wiederholung den Zielzustand abgleichen."
        if job.state == "needs_review"
        else "Interner Fehler. Softwarestand prüfen und nach Korrektur neu starten."
    )
    text = _MESSAGES.get(code, fallback)
    if job.state == "retry_wait":
        text += " Automatischer neuer Versuch geplant."
    return text


def transient_code(error, stage):
    status = getattr(error, "status_code", None)
    if isinstance(error, httpx.HTTPStatusError):
        status = error.response.status_code
        if status in {400, 409, 422} and stage.startswith("classify"):
            text = error.response.text[:1000].lower()
            if any(word in text for word in ("not loaded", "not active", "no model", "model_not_found")):
                return "model_inactive"
    if isinstance(status, int):
        if status == 404 and (stage.startswith("classify") or stage.startswith("embed:")):
            return "model_inactive"
        if status in {408, 425, 429, 500, 502, 503, 504}:
            return "server_unavailable"
    if isinstance(error, (httpx.TransportError, ConnectionError, TimeoutError)):
        return "server_unavailable"
    if type(error).__name__ == "EmbeddingUnavailable":
        return "server_unavailable"
    return None


_SAFE_CODES = {
    "apple_ocr_endpoint_changed_reconcile_required",
    "apple_ocr_failed_review_required",
    "apple_ocr_invalid_state",
    "apple_ocr_pending_reconcile_required",
    "apple_ocr_result_too_large",
    "apple_ocr_source_mismatch",
    "apple_ocr_unknown_outcome_reconcile_required",
    "apple_vision_failed",
    "apple_vision_invalid_sources",
    "apple_vision_unavailable",
    "archive_disabled",
    "archive_hash_mismatch",
    "archive_not_linked",
    "archived_taxonomy_entry",
    "artifact_corrupt",
    "catalogue_ambiguous",
    "catalogue_mapping_missing",
    "catalogue_name_too_long",
    "catalogue_outcome_unknown",
    "catalogue_scan_limit",
    "classification_deadline",
    "configuration_changed_reprocess_required",
    "conflict_requires_correction",
    "context_budget",
    "custom_field_type_mismatch",
    "docling_failed",
    "docling_models_missing",
    "docling_models_not_configured",
    "domain_change_requires_separate_operator_workflow",
    "download_limit",
    "embedding_passages_too_long",
    "empty_extraction",
    "evidence",
    "granite_empty_page",
    "granite_failed",
    "granite_models_missing",
    "hybrid_source_identity_mismatch",
    "invalid_citation",
    "invalid_model_output",
    "metadata_conflict",
    "metadata_conflict_custom_fields",
    "metadata_conflict_tags",
    "missing_artifact",
    "missing_original",
    "no_proposal_to_accept",
    "no_supported_fields",
    "no_unique_original_match",
    "ocr_provenance_mismatch",
    "original_missing_or_corrupt",
    "outbox_state",
    "paddle_block_timeout",
    "paddle_cancelled",
    "paddle_empty_page",
    "paddle_failed_or_incomplete",
    "paddle_invalid_page",
    "paddle_invalid_sources",
    "paddle_mlx_start_failed",
    "paddle_models_missing",
    "paddle_output_truncated",
    "paddle_repetition_loop",
    "paperless_amount_precision",
    "paperless_permission_denied",
    "paperless_title_too_long",
    "processing_in_progress",
    "provenance_mismatch",
    "reconcile_deadline",
    "reconcile_scan_limit",
    "review_changed_during_sync",
    "stale_review",
    "task_deadline",
    "task_failed_or_unknown",
    "task_missing_or_ambiguous",
    "task_without_document",
    "unknown_catalogue_value",
    "unknown_stage",
    "unsupported_ocr_engine",
    "validation_requires_correction",
}


class Queue:
    def __init__(self, sessions, lease_seconds=90, max_attempts=5, clock=time.time):
        self.sessions, self.lease_seconds, self.max_attempts, self.clock = (
            sessions,
            lease_seconds,
            max_attempts,
            clock,
        )

    def claim(self, owner):
        now = self.clock()
        with self.sessions.begin() as s:
            paused = s.get(Control, "paused")
            if paused and paused.value.get("enabled"):
                return None
            candidate = s.scalar(
                select(Job)
                .join(Document)
                .where(
                    Document.active.is_(True),
                    Job.generation == Document.generation,
                    Job.attempts < self.max_attempts,
                    or_(
                        (Job.state.in_(["pending", "retry_wait"])) & (Job.available <= now),
                        (Job.state == "running") & (Job.lease_until <= now),
                    ),
                )
                .order_by(Job.stage.like("embed:%"), Job.available, Job.created)
                .with_for_update(skip_locked=True)
                .limit(1)
            )
            if candidate is None:
                # Expose exhausted crash-recovery jobs instead of leaving them silently running.
                s.execute(
                    update(Job)
                    .where(
                        Job.attempts >= self.max_attempts,
                        Job.state == "running",
                        Job.lease_until <= now,
                    )
                    .values(state="failed", error="attempts_exhausted")
                )
                return None
            result = s.execute(
                update(Job)
                .where(Job.id == candidate.id, Job.fence == candidate.fence)
                .values(
                    state="running",
                    owner=owner,
                    lease_until=now + self.lease_seconds,
                    fence=candidate.fence + 1,
                    attempts=candidate.attempts + 1,
                )
            )
            if result.rowcount != 1:
                return None
            s.refresh(candidate)
            return candidate

    def guard(self, s, job):
        current = s.scalar(select(Job).where(Job.id == job.id).with_for_update())
        doc = s.scalar(select(Document).where(Document.id == job.document_id).with_for_update())
        if (
            current is None
            or doc is None
            or current.state != "running"
            or current.owner != job.owner
            or current.fence != job.fence
            or current.lease_until <= self.clock()
            or doc.generation != job.generation
            or not doc.active
        ):
            raise LostLease()
        return current, doc

    def heartbeat(self, job):
        with self.sessions.begin() as s:
            current, _ = self.guard(s, job)
            current.lease_until = self.clock() + self.lease_seconds

    @contextmanager
    def keepalive(self, job):
        stopped = Event()

        def beat():
            while not stopped.wait(self.lease_seconds / 3):
                try:
                    self.heartbeat(job)
                except Exception:
                    return

        thread = Thread(target=beat, daemon=True)
        thread.start()
        try:
            yield
        finally:
            stopped.set()
            thread.join(timeout=2)

    def finish(self, job, mutation=lambda s, d: None, next_stages=()):
        with self.sessions.begin() as s:
            current, doc = self.guard(s, job)
            mutation(s, doc)
            current.state = "succeeded"
            current.error = None
            current.owner = None
            for stage in next_stages:
                if not s.scalar(
                    select(Job.id).where(
                        Job.document_id == doc.id,
                        Job.generation == doc.generation,
                        Job.stage == stage,
                    )
                ):
                    s.add(Job(document_id=doc.id, generation=doc.generation, stage=stage))

    def fail(self, job, error):
        with self.sessions.begin() as s:
            current, _ = self.guard(s, job)
            temporary = transient_code(error, current.stage)
            current.owner = None
            if isinstance(error, NeedsReview):
                reason = error.args[0] if error.args else None
                current.error = "NeedsReview"
                if isinstance(reason, str) and reason.startswith("metadata_conflict_"):
                    reason = "metadata_conflict"
                if isinstance(reason, str) and reason in _SAFE_CODES:
                    current.error += ":" + reason
                current.state = "needs_review"
                return
            # Nach einem Abbruch nur den bestehenden Outbox-Vorgang abgleichen.
            if (
                current.stage == "archive"
                and not temporary
                and current.error != "archive_check"
                and s.scalar(
                    select(Outbox.id).where(
                        Outbox.document_id == current.document_id,
                        Outbox.kind == "upload",
                        Outbox.state.in_(["polling", "outcome_unknown"]),
                    )
                )
            ):
                temporary = "archive_check"
            current.error = temporary or "internal_error"
            if type(error).__name__ == "EmbeddingUnauthorized":
                current.error = "access_denied"
            if type(error).__name__ == "EmbeddingRejected" and not temporary:
                current.error = "request_rejected"
            if isinstance(error, httpx.HTTPStatusError) and not temporary:
                current.error = (
                    "access_denied" if error.response.status_code in {401, 403} else "request_rejected"
                )
            if not temporary or current.attempts >= self.max_attempts:
                current.state = "failed"
                return
            current.state = "retry_wait"
            delays = (60, 300, 900, 3600)
            delay = delays[min(current.attempts - 1, len(delays) - 1)]
            current.available = self.clock() + delay + random.random()
