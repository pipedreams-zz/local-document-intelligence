"""Persistente, lokale Modellvergleiche ohne Änderung von Dokumentvorschlägen."""

from __future__ import annotations

import threading
import time
from uuid import uuid4

import httpx
from filelock import FileLock, Timeout
from sqlalchemy import select

from ldi.adapters.chat import Chat
from ldi.db import Audit, Control, Evidence
from ldi.domain import Proposal, Source, Taxonomy
from ldi.service import Conflict, Forbidden, Service
from ldi.tls import remote_tls

FIELDS = [k for k in Proposal.model_fields if k not in {"domain", "evidence"}]


class ModelLab:
    def __init__(self, cfg, sessions, principal):
        self.cfg, self.sessions, self.principal = cfg, sessions, principal
        self.service = Service(cfg, sessions, None)
        self.threads = []

    def models(self):
        with httpx.Client(
            timeout=20, verify=remote_tls(self.cfg), trust_env=False, follow_redirects=False
        ) as client:
            r = client.get(
                self.cfg.chat_base + "/models",
                headers={"Authorization": "Bearer " + self.cfg.chat_token.get_secret_value()}
                if self.cfg.chat_token.get_secret_value()
                else {},
            )
            r.raise_for_status()
            return [m["id"] for m in r.json()["data"] if isinstance(m.get("id"), str)]

    def start(self, document_id, models):
        if (
            not 1 <= len(models) <= 5
            or len(set(models)) != len(models)
            or not set(models) <= set(self.models())
        ):
            raise ValueError("Ungültige Modellauswahl")
        self.cfg.data_root.mkdir(parents=True, exist_ok=True)
        lock = FileLock(
            str(self.cfg.data_root / "model-comparison.lock"), timeout=0, thread_local=False
        )
        try:
            lock.acquire()
        except Timeout:
            raise Conflict() from None
        try:
            with self.sessions.begin() as s:
                doc = self.service.authorized(s, document_id, self.principal)
                sources = [
                    Source.model_validate(e.details)
                    for e in s.scalars(
                        select(Evidence).where(
                            Evidence.document_id == doc.id, Evidence.generation == doc.generation
                        )
                    )
                ]
                if not sources:
                    raise ValueError("Noch keine Extraktion vorhanden")
                taxonomy = Taxonomy(self.cfg.taxonomy)
                id = str(uuid4())
                value = {
                    "id": id,
                    "document_id": doc.id,
                    "generation": doc.generation,
                    "revision": doc.revision,
                    "models": models,
                    "state": "running",
                    "results": [],
                    "created": time.time(),
                    "taxonomy": taxonomy.fingerprint(),
                    "prompt": "classification-11-consolidated",
                    "feedback": {},
                    "reference": doc.fields if doc.review_status == "approved" else {},
                }
                s.add(Control(key="comparison:" + id, value=value))
                s.add(
                    Audit(
                        actor=self.principal.actor,
                        action="model_comparison",
                        document_id=doc.id,
                        details={"comparison": id, "models": models},
                    )
                )
            thread = threading.Thread(
                target=self._run, args=(id, sources, taxonomy, lock), daemon=True
            )
            self.threads.append(thread)
            thread.start()
            return {"id": id}
        except Exception:
            lock.release()
            raise

    def _run(self, id, sources, taxonomy, lock):
        try:
            with self.sessions() as s:
                value = dict(s.get(Control, "comparison:" + id).value)
            for model in value["models"]:
                with self.sessions() as s:
                    d = self.service.authorized(s, value["document_id"], self.principal)
                    if d.generation != value["generation"]:
                        raise Conflict()
                started = time.monotonic()
                chat = Chat(
                    self.cfg.model_copy(
                        update={"chat_model": model, "http_timeout": 600, "process_timeout": 1800}
                    )
                )
                try:
                    from ldi.domain import Extraction
                    from ldi.ocr_consensus import classify_compared

                    proposal = classify_compared(
                        chat, Extraction(sources=sources, markdown="", docling={}), taxonomy
                    )
                    result = {"model": model, "state": "succeeded", "proposal": proposal}
                except Exception as error:
                    result = {"model": model, "state": "failed", "error": type(error).__name__}
                finally:
                    chat.client.close()
                result["seconds"] = round(time.monotonic() - started, 2)
                with self.sessions.begin() as s:
                    row = s.get(Control, "comparison:" + id, with_for_update=True)
                    v = dict(row.value)
                    v["results"] = [*v["results"], result]
                    row.value = v
            with self.sessions.begin() as s:
                row = s.get(Control, "comparison:" + id, with_for_update=True)
                row.value = {**row.value, "state": "completed"}
        except Exception:
            with self.sessions.begin() as s:
                row = s.get(Control, "comparison:" + id, with_for_update=True)
                if row:
                    row.value = {**row.value, "state": "interrupted"}
        finally:
            lock.release()

    def get(self, id):
        with self.sessions() as s:
            row = s.get(Control, "comparison:" + id, with_for_update=True)
            if row is None:
                raise Forbidden()
            value = dict(row.value)
            doc = self.service.authorized(s, value["document_id"], self.principal)
            if doc.generation != value["generation"]:
                raise Conflict()
            value["reference_changed"] = doc.revision != value["revision"]
            value["taxonomy_changed"] = (
                Taxonomy(self.cfg.taxonomy).fingerprint() != value["taxonomy"]
            )
            value["fields"] = FIELDS
            value["catalogue"] = {
                category: {key: entry.get("label", key) for key, entry in entries.items()}
                for category, entries in Taxonomy(self.cfg.taxonomy).data.items()
                if category
                in {
                    "types",
                    "classification_domains",
                    "organisations",
                    "projects",
                    "properties",
                    "subjects",
                    "correspondents",
                    "tags",
                }
            }
            # A crashed admin leaves a persistent, visibly interrupted run; no blind restart.
            if value["state"] == "running":
                probe = FileLock(str(self.cfg.data_root / "model-comparison.lock"), timeout=0)
                try:
                    with probe:
                        value["state"] = "interrupted"
                except Timeout:
                    pass
            return value

    def history(self, document_id):
        with self.sessions() as s:
            doc = self.service.authorized(s, document_id, self.principal)
            return [
                {"id": r.value["id"], "created": r.value["created"], "models": r.value["models"]}
                for r in s.scalars(select(Control).where(Control.key.like("comparison:%")))
                if r.value["document_id"] == doc.id and r.value["generation"] == doc.generation
            ][-20:][::-1]

    def feedback(self, id, field, status, expected, note):
        value = self.get(id)
        if field not in FIELDS or status not in {"unreviewed", "verified", "taxonomy", "uncertain"}:
            raise ValueError("Ungültige Bewertung")
        if len(note) > 3000 or len(expected) > 6000:
            raise ValueError("Bewertung zu lang")
        with self.sessions.begin() as s:
            doc = self.service.authorized(s, value["document_id"], self.principal)
            if doc.generation != value["generation"]:
                raise Conflict()
            row = s.get(Control, "comparison:" + id, with_for_update=True)
            feedback = dict(row.value.get("feedback", {}))
            feedback[field] = {
                "status": status,
                "expected": expected,
                "note": note,
                "actor": self.principal.actor,
            }
            row.value = {**row.value, "feedback": feedback}
            s.add(
                Audit(
                    actor=self.principal.actor,
                    action="comparison_feedback",
                    document_id=doc.id,
                    details={"comparison": id, "field": field, "status": status},
                )
            )
        return {"saved": True}
