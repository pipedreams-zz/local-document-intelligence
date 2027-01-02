"""Fortsetzbare Vorberechnung für freigegebene Quellen."""

import hashlib

from sqlalchemy import select

from ldi import semantic
from ldi.db import Document, Evidence, Job
from ldi.jobs import NeedsReview


def domains(cfg):
    return {domain for p in cfg.principals for domain in p.domains}


def stage_for(model, domain):
    return "embed:" + hashlib.sha256((model.identity + "\0" + domain).encode()).hexdigest()


def enqueue(session, doc, cfg):
    if not semantic.enabled(cfg):
        return
    stage = stage_for(semantic.Embedder(cfg), doc.domain)
    existing = session.scalar(
        select(Job).filter_by(document_id=doc.id, generation=doc.generation, stage=stage)
    )
    if not existing:
        session.add(Job(document_id=doc.id, generation=doc.generation, stage=stage))
    elif existing.state not in {"pending", "running", "retry_wait"}:
        existing.state = "pending"
        existing.error = None
        existing.available = existing.attempts = 0


def process(
    cfg, sessions, doc_id, generation, stage, queue=None, job=None, progress=lambda n: None
):
    def allowed():
        if not semantic.enabled(cfg):
            return False
        with sessions.begin() as s:
            doc = queue.guard(s, job)[1] if queue else s.get(Document, doc_id)
            return bool(
                doc
                and doc.active
                and doc.generation == generation
                and doc.review_status == "approved"
                and doc.domain in domains(cfg)
                and stage_for(semantic.Embedder(cfg), doc.domain) == stage
            )

    done, too_long = True, 0
    if allowed():
        with sessions() as s:
            sources = list(
                s.scalars(
                    select(Evidence.details)
                    .filter_by(document_id=doc_id, generation=generation)
                    .order_by(Evidence.id)
                )
            )
        search = semantic.SemanticRetriever(cfg)
        done = search.precompute(sources, allowed, progress, once=job is not None)
        too_long = search.count_too_long(sources) if done else 0
    if queue:
        if too_long:
            raise NeedsReview("embedding_passages_too_long")
        if done or not allowed():
            queue.finish(job)
        else:
            with sessions.begin() as s:
                current, _ = queue.guard(s, job)
                current.state = "pending"
                current.attempts = 0
                current.owner = None
                current.available = queue.clock()
    return done, too_long


def backfill(cfg, sessions, output):
    model = semantic.Embedder(cfg)
    with sessions() as s:
        rows = s.execute(
            select(Document.id, Document.generation, Document.domain)
            .where(
                Document.active.is_(True),
                Document.review_status == "approved",
                Document.domain.in_(domains(cfg)),
            )
            .order_by(Document.id)
        ).all()
    counts = dict(total=len(rows), checked=0, skipped=0, created=0, too_long=0)

    def progress(n):
        counts["created"] += n
        output(counts.copy())

    progress(0)
    for doc_id, generation, domain in rows:
        done, too_long = process(
            cfg, sessions, doc_id, generation, stage_for(model, domain), progress=progress
        )
        counts["skipped"] += not done
        counts["too_long"] += too_long
        counts["checked"] += 1
        progress(0)
