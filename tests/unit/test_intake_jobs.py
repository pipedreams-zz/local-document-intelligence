import errno
import shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from sqlalchemy import func, select

from ldi.db import Document, Job, Occurrence
from ldi.intake import Intake, digest
from ldi.jobs import LostLease, Queue


def test_duplicate_three_occurrences(env, pdf):
    cfg, sessions = env
    intake = Intake(cfg, sessions)
    ids = []
    for i in range(3):
        path = cfg.inbox / f"{i}.pdf"
        shutil.copyfile(pdf, path)
        ids.append(intake.ingest(path)["document_id"])
    assert len(set(ids)) == 1
    with sessions() as s:
        assert s.scalar(select(func.count()).select_from(Document)) == 1
        assert s.scalar(select(func.count()).select_from(Occurrence)) == 3
    assert digest(pdf) == digest(next((cfg.data_root / "originals").glob("*.pdf")))


@pytest.mark.parametrize("point", ["file_committed", "db_committed"])
def test_crash_recovery(env, pdf, point):
    cfg, sessions = env

    def crash(where):
        if where == point:
            raise RuntimeError("crash")

    with pytest.raises(RuntimeError):
        Intake(cfg, sessions, fault=crash).ingest(pdf)
    report = Intake(cfg, sessions).reconcile()
    assert bool(report["orphan_originals"]) == (point == "file_committed")
    Intake(cfg, sessions).ingest(pdf)
    with sessions() as s:
        assert s.scalar(select(func.count()).select_from(Document)) == 1
        assert s.scalar(select(func.count()).select_from(Job)) == 1


def test_changed_source(env, pdf):
    cfg, sessions = env

    def mutate(point):
        if point == "copied":
            pdf.write_bytes(pdf.read_bytes() + b"changed")

    with pytest.raises(ValueError):
        Intake(cfg, sessions, fault=mutate).ingest(pdf)
    assert not list((cfg.data_root / "originals").glob("*.pdf"))


def test_full_disk(env, pdf, monkeypatch):
    cfg, sessions = env

    def fail(*args):
        raise OSError(errno.ENOSPC, "full")

    monkeypatch.setattr("ldi.intake.os.fsync", fail)
    with pytest.raises(OSError):
        Intake(cfg, sessions).ingest(pdf)
    with sessions() as s:
        assert s.scalar(select(func.count()).select_from(Document)) == 0
    assert pdf.exists()


def test_two_workers_and_fencing(env, pdf):
    cfg, sessions = env
    Intake(cfg, sessions).ingest(pdf)
    clock = [100.0]
    q = Queue(sessions, lease_seconds=5, clock=lambda: clock[0])
    with ThreadPoolExecutor(2) as pool:
        claimed = list(pool.map(q.claim, ["a", "b"]))
    assert sum(j is not None for j in claimed) == 1
    old = next(j for j in claimed if j)
    clock[0] = 106
    new = q.claim("new-after-sleep")
    assert new.fence == old.fence + 1
    with pytest.raises(LostLease):
        q.finish(old)
    q.finish(new, next_stages=["classify"])
    with pytest.raises(LostLease):
        q.finish(new)
    with sessions() as s:
        assert s.scalar(select(func.count()).select_from(Job).where(Job.stage == "classify")) == 1


def test_event_loss_scan(env, pdf):
    cfg, sessions = env
    scanner = Intake(cfg, sessions)
    assert scanner.scan() == []
    assert scanner.scan()[0]["state"] == "accepted"
    restarted = Intake(cfg, sessions)
    restarted.scan()
    assert restarted.scan() == []


@pytest.mark.parametrize("name", ["22-corrupt.pdf", "23-encrypted.pdf"])
def test_quarantine(env, name):
    cfg, sessions = env
    path = cfg.inbox / name
    path.write_bytes((Path(__file__).parents[1] / "fixtures" / name).read_bytes())
    assert Intake(cfg, sessions).ingest(path)["state"] == "quarantine"
    assert path.exists()


def test_symlink_rejected(env, pdf, tmp_path):
    cfg, sessions = env
    link = cfg.inbox / "link.pdf"
    link.symlink_to(pdf)
    assert Intake(cfg, sessions).ingest(link)["reason"] == "path_not_allowed"


def test_missing_artifact_visible(env, processed):
    cfg, sessions = env
    artifact = next((cfg.data_root / "artifacts").rglob("markdown.md"))
    artifact.unlink()
    assert Intake(cfg, sessions).reconcile()["bad_artifacts"]


def test_duplicate_never_grants_new_domain(env, pdf):
    cfg, sessions = env
    original = Intake(cfg, sessions).ingest(pdf)["document_id"]
    cfg.intake_domain = "private"
    assert Intake(cfg, sessions).ingest(pdf) == {"state": "domain_conflict"}
    with sessions() as s:
        assert s.get(Document, original).domain == "unclassified"


def test_retry_exhaustion_and_pause(env, pdf):
    from ldi.db import Control

    cfg, sessions = env
    Intake(cfg, sessions).ingest(pdf)
    q = Queue(sessions, max_attempts=1)
    job = q.claim("worker")
    q.fail(job, RuntimeError("sensitive remote error"))
    with sessions.begin() as s:
        stored = s.get(Job, job.id)
        assert stored.state == "failed" and stored.error == "internal_error"
        s.merge(Control(key="paused", value={"enabled": True}))
    assert q.claim("other") is None
    assert Intake(cfg, sessions).scan() == []


def test_named_pipe_is_not_read(env):
    import os

    cfg, sessions = env
    path = cfg.inbox / "unsafe.pdf"
    os.mkfifo(path)
    assert Intake(cfg, sessions).ingest(path)["reason"] == "not_regular_file"


def test_uppercase_pdf_scan(env, pdf):
    cfg, sessions = env
    pdf.rename(cfg.inbox / "SCAN.PDF")
    scanner = Intake(cfg, sessions)
    scanner.scan()
    assert scanner.scan()[0]["state"] == "accepted"


def test_scan_moves_and_excludes_ingested(env, pdf):
    cfg, sessions = env
    expected = pdf.read_bytes()
    scanner = Intake(cfg, sessions)
    scanner.scan()
    assert scanner.scan()[0]["state"] == "accepted"
    assert not pdf.exists()
    assert (cfg.inbox / "ingested" / pdf.name).read_bytes() == expected
    assert scanner.scan() == []
    assert scanner.scan() == []


def test_ingested_collision_preserves_both_files(env, pdf):
    cfg, sessions = env
    folder = cfg.inbox / "ingested"
    folder.mkdir()
    (folder / pdf.name).write_bytes(b"existing")
    scanner = Intake(cfg, sessions)
    scanner.scan()
    assert scanner.scan()[0]["state"] == "accepted"
    assert (folder / pdf.name).read_bytes() == b"existing"
    assert len(list(folder.glob("*.pdf"))) == 2


def test_move_failure_retries_without_duplicate_job(env, pdf, monkeypatch):
    cfg, sessions = env
    scanner = Intake(cfg, sessions)
    scanner.scan()
    move = scanner.move_ingested

    def fail(*args):
        raise OSError("move unavailable")

    monkeypatch.setattr(scanner, "move_ingested", fail)
    assert scanner.scan() == [{"state": "deferred", "reason": "read_failed"}]
    assert pdf.exists()
    monkeypatch.setattr(scanner, "move_ingested", move)
    assert scanner.scan() == []  # nicht bei jedem Durchlauf erneut lesen
    later = scanner.clock() + 61
    monkeypatch.setattr(scanner, "clock", lambda: later)
    assert scanner.scan()[0]["state"] == "accepted"
    assert not pdf.exists()
    with sessions() as session:
        assert session.scalar(select(func.count()).select_from(Job)) == 1


def test_move_rejects_changed_source(env, pdf):
    cfg, sessions = env
    scanner = Intake(cfg, sessions)
    doc = scanner.ingest(pdf)["document_id"]
    pdf.write_bytes(b"new input")
    with pytest.raises(ValueError, match="source_changed"):
        scanner.move_ingested(pdf, doc)
    assert pdf.read_bytes() == b"new input"


def test_successful_retry_clears_previous_error(env, pdf):
    cfg, sessions = env
    Intake(cfg, sessions).ingest(pdf)
    q = Queue(sessions, clock=lambda: 100.0)
    first = q.claim("first")
    q.fail(first, TimeoutError("synthetic failure"))
    with sessions.begin() as s:
        s.get(Job, first.id).available = 0
    retried = q.claim("retry")
    q.finish(retried)
    with sessions() as s:
        job = s.get(Job, retried.id)
        assert job.state == "succeeded"
        assert job.error is None


@pytest.mark.parametrize("kind", ["bug", "missing", "offline", "inactive", "secret"])
def test_safe_failure_policy(env, pdf, kind):
    import httpx

    from ldi.jobs import NeedsReview, job_info

    cfg, sessions = env
    Intake(cfg, sessions).ingest(pdf)
    q = Queue(sessions, clock=lambda: 100.0)
    job = q.claim("test")
    secret = "synthetic_secret"
    errors = {
        "bug": AttributeError(secret),
        "missing": NeedsReview("docling_models_missing"),
        "offline": httpx.ConnectError(secret),
        "inactive": httpx.HTTPStatusError(
            secret, request=httpx.Request("POST", "https://example.test"), response=httpx.Response(404)
        ),
        "secret": NeedsReview(secret),
    }
    if kind == "inactive":
        with sessions.begin() as s:
            s.get(Job, job.id).stage = "classify"
    q.fail(job, errors[kind])
    with sessions() as s:
        stored = s.get(Job, job.id)
        assert secret not in stored.error and secret not in job_info(stored)
        assert stored.attempts == 1
        if kind in {"offline", "inactive"}:
            assert stored.state == "retry_wait" and stored.available >= 160
            assert "Automatischer" in job_info(stored)
        elif kind == "bug":
            assert stored.state == "failed"
        else:
            assert stored.state == "needs_review"
            if kind == "missing":
                assert "Docling" in job_info(stored)
