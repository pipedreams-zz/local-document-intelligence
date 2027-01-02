from __future__ import annotations

import hmac
import time
from collections import defaultdict, deque
from datetime import date
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select, text

from ldi.adapters.chat import Chat
from ldi.db import Audit, Control, Job
from ldi.domain import Proposal
from ldi.jobs import NeedsReview
from ldi.semantic import EmbeddingUnavailable
from ldi.service import Conflict, Forbidden, Service


class AskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field(min_length=1, max_length=1000)
    document_id: str | None = Field(default=None, max_length=36)
    date_from: date | None = None
    date_to: date | None = None


class CorrespondentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    generation: int = Field(ge=1)
    label: str = Field(min_length=1, max_length=200)
    aliases: list[str] = Field(default_factory=list, max_length=20)


class CatalogueRequest(CorrespondentRequest):
    existing_id: str | None = Field(default=None, max_length=200)


class TaxonomyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: str = Field(min_length=64, max_length=64)
    label: str = Field(min_length=1, max_length=200)
    aliases: list[str] = Field(default_factory=list, max_length=20)
    archived: bool = False
    identifier: str | None = Field(default=None, max_length=200)


class OCRCheckRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    generation: int = Field(ge=1)


class ReviewVersionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    generation: int = Field(ge=1)
    revision: int = Field(ge=0)


class DraftRequest(ReviewVersionRequest):
    resolved: list[str] = Field(default_factory=list, max_length=50)
    fields: dict
    reason: str = Field(default="", max_length=1000)


class ReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(ge=0)
    generation: int | None = Field(default=None, ge=1)
    action: Literal["accept", "correct", "reject"]
    reason: str = Field(min_length=1, max_length=1000)
    fields: dict | None = None


def create_app(cfg, sessions, chat=None):
    app = FastAPI(
        title="Local Document Intelligence", version="1.0.0", docs_url=None, redoc_url=None
    )
    service = Service(cfg, sessions, chat or Chat(cfg))
    buckets: dict[str, deque[float]] = defaultdict(deque)

    @app.middleware("http")
    async def body_limit(request: Request, call_next):
        # Stream-size cap applies even without Content-Length/chunked input.
        if request.method in {"POST", "PUT", "PATCH"}:
            size, chunks = 0, []
            async for chunk in request.stream():
                size += len(chunk)
                if size > 65536:
                    return JSONResponse({"error": "body_limit"}, status_code=413)
                chunks.append(chunk)
            request._body = b"".join(chunks)
        return await call_next(request)

    @app.exception_handler(RequestValidationError)
    async def validation_handler(request, exc):
        return JSONResponse({"error": "invalid_request"}, status_code=422)

    @app.exception_handler(ValidationError)
    async def value_handler(request, exc):
        code = (
            "inconsistent_amounts"
            if any(e["type"] == "inconsistent_amounts" for e in exc.errors())
            else "invalid_values"
        )
        if getattr(request.scope.get("route"), "name", None) == "review":
            error = exc.errors(include_input=False, include_context=False)[0]
            key = next(iter(error["loc"]), None)
            if error["type"] == "inconsistent_amounts":
                key = "amount"
            elif error["type"] == "missing_currency":
                code, key = "missing_currency", "currency"
            elif key in Proposal.model_fields and "date" in error["type"]:
                code = "invalid_date"
            if key in Proposal.model_fields:
                return JSONResponse({"error": code, "field": key}, status_code=422)
        return JSONResponse({"error": code}, status_code=422)

    @app.exception_handler(Forbidden)
    async def forbidden_handler(request, exc):
        return JSONResponse({"error": "not_found_or_forbidden"}, status_code=404)

    @app.exception_handler(Conflict)
    async def conflict_handler(request, exc):
        return JSONResponse({"error": "revision_or_generation_conflict"}, status_code=409)

    @app.exception_handler(NeedsReview)
    async def review_handler(request, exc):
        if getattr(request.scope.get("route"), "name", None) == "review":
            reason, _, key = str(exc).partition(":")
            codes = {"unsupported_field": "missing_evidence", "taxonomy": "invalid_choice"}
            if reason in codes and key in Proposal.model_fields:
                return JSONResponse({"error": codes[reason], "field": key}, status_code=422)
        return JSONResponse({"error": "needs_review"}, status_code=422)

    @app.exception_handler(EmbeddingUnavailable)
    async def embedding_handler(request, exc):
        return JSONResponse({"error": "embedding_unavailable", "detail": str(exc)}, status_code=503)

    @app.exception_handler(Exception)
    async def safe_handler(request, exc):
        return JSONResponse({"error": "service_unavailable"}, status_code=503)

    def auth(authorization: Annotated[str | None, Header()] = None):
        token = (
            authorization.removeprefix("Bearer ")
            if authorization and authorization.startswith("Bearer ")
            else ""
        )
        principal = next(
            (p for p in cfg.principals if hmac.compare_digest(token, p.token.get_secret_value())),
            None,
        )
        if principal is None:
            raise HTTPException(401, "unauthorized")
        now = time.monotonic()
        bucket = buckets[principal.actor]
        while bucket and bucket[0] < now - 60:
            bucket.popleft()
        if len(bucket) >= cfg.requests_per_minute:
            raise HTTPException(429, "rate_limit")
        bucket.append(now)
        return principal

    def reviewer(principal=Depends(auth)):
        if principal.role not in {"review", "operator"}:
            raise HTTPException(403, "review_role_required")
        return principal

    def operator(principal=Depends(auth)):
        if principal.role != "operator":
            raise HTTPException(403, "operator_required")
        return principal

    @app.get("/health")
    def health():
        return {"status": "alive"}

    @app.get("/v1/ready")
    def ready(p=Depends(auth)):
        with sessions() as s:
            s.execute(text("SELECT 1"))
        return {
            "database": "ready",
            "embeddings": "configured"
            if (cfg.embedding_base or cfg.embedding_artifacts)
            else "disabled",
            "ocr": "configured_unprobed" if cfg.docling_artifacts else "models_missing",
            "paperless": "configured_unprobed" if cfg.paperless_enabled else "disabled",
            "chat": "configured_unprobed",
        }

    @app.get("/v1/search")
    def search(
        q: str = Query(min_length=1, max_length=1000),
        limit: int = Query(default=20, ge=1, le=100),
        offset: int = Query(default=0, ge=0, le=100000),
        domain: str | None = None,
        type: str | None = None,
        date_from: date | None = None,
        date_to: date | None = None,
        include_unreviewed: bool = False,
        mode: str = Query(default="lexical", pattern="^(lexical|hybrid)$"),
        p=Depends(auth),
    ):
        if mode == "hybrid":
            from ldi.semantic import enabled

            if not enabled(cfg):
                raise HTTPException(503, "Lokales Embedding-Modell nicht eingerichtet")
            if include_unreviewed or offset:
                raise HTTPException(
                    422, "Semantische Suche nur für freigegebene Dokumente ohne Offset"
                )
            return service.semantic_search(
                p, q, limit, domain=domain, type=type, date_from=date_from, date_to=date_to
            )
        return service.search(
            p, q, limit, offset, domain, type, date_from, date_to, include_unreviewed
        )

    @app.post("/v1/ask")
    def ask(body: AskRequest, p=Depends(auth)):
        if body.date_from and body.date_to and body.date_from > body.date_to:
            raise HTTPException(422, "invalid_date_range")
        return service.ask(p, **body.model_dump())

    @app.get("/v1/knowledge/documents")
    def knowledge_documents(p=Depends(auth)):
        return service.knowledge_documents(p)

    @app.get("/v1/taxonomy/{category}")
    def taxonomy_list(category: str, p=Depends(reviewer)):
        from ldi.taxonomy_ui import catalogue

        try:
            return catalogue(cfg, sessions, p, category)
        except ValueError as error:
            raise HTTPException(422, str(error)) from None

    @app.post("/v1/taxonomy/{category}")
    def taxonomy_save(category: str, body: TaxonomyRequest, p=Depends(reviewer)):
        from ldi.taxonomy_ui import save

        try:
            return save(cfg, sessions, p, category, **body.model_dump())
        except ValueError as error:
            raise HTTPException(422, str(error)) from None

    @app.get("/v1/documents/{document_id}")
    def status(document_id: str, p=Depends(auth)):
        return service.status(document_id, p)

    @app.get("/v1/documents/{document_id}/sources")
    def sources(document_id: str, p=Depends(auth)):
        return service.sources(document_id, p)

    @app.get("/v1/documents/{document_id}/markdown")
    def markdown(
        document_id: str,
        engine: Literal["apple", "paddle", "docling-check"] | None = None,
        p=Depends(auth),
    ):
        import hashlib

        from ldi.db import Artifact

        with sessions() as s:
            d = service.authorized(s, document_id, p)
            generation = d.generation
            artifact = s.scalar(
                select(Artifact).where(
                    Artifact.document_id == d.id,
                    Artifact.generation == generation,
                    Artifact.kind
                    == (
                        "docling-check"
                        if engine == "docling-check"
                        else "provenance"
                        if engine
                        else "markdown"
                    ),
                )
            )
            if artifact is None:
                raise HTTPException(404, "markdown_not_available")
            root = cfg.data_root.resolve()
            path = (root / artifact.relative_path).resolve()
            if not path.is_relative_to(root) or not path.is_file():
                raise HTTPException(404, "markdown_not_available")
            content = path.read_bytes()
            if hashlib.sha256(content).hexdigest() != artifact.sha256:
                raise NeedsReview("artifact_corrupt")
        # Passive table/Markdown preview: no scripts, images, links or remote resources.
        from ldi.ocr_preview import render_preview

        if engine:
            from ldi.domain import Extraction

            extraction = Extraction.model_validate_json(content)
            content = (
                extraction.markdown
                if engine == "docling-check"
                else extraction.views.get(engine, "")
            ).encode()
            if not content:
                raise HTTPException(404, "markdown_not_available")
        rendered = render_preview(content.decode("utf-8"))
        with sessions() as s:
            if service.authorized(s, document_id, p).generation != generation:
                raise Conflict()
        return {"generation": generation, "html": rendered}

    @app.get("/v1/documents/{document_id}/original")
    def original(document_id: str, p=Depends(auth)):
        from ldi.intake import digest

        with sessions() as s:
            d = service.authorized(s, document_id, p)
            path = cfg.data_root / "originals" / (d.sha256 + ".pdf")
            if not path.is_file() or digest(path) != d.sha256:
                raise NeedsReview("original_missing_or_corrupt")
        return FileResponse(path, media_type="application/pdf", filename=d.id + ".pdf")

    @app.get("/v1/documents/{document_id}/pages/{page}")
    def preview(
        document_id: str,
        page: int,
        expected_generation: int | None = None,
        require_approved: bool = False,
        p=Depends(auth),
    ):
        import subprocess
        import sys
        import tempfile
        from pathlib import Path

        from fastapi.responses import Response

        from ldi.intake import digest

        if not 1 <= page <= cfg.max_pages:
            raise HTTPException(404, "page_not_found")
        with sessions() as s:
            d = service.authorized(s, document_id, p)
            path = cfg.data_root / "originals" / (d.sha256 + ".pdf")
            if not path.is_file() or digest(path) != d.sha256:
                raise NeedsReview("original_missing_or_corrupt")
            generation = d.generation
            if (expected_generation is not None and expected_generation != generation) or (
                require_approved and d.review_status != "approved"
            ):
                raise Conflict()
        with tempfile.TemporaryDirectory(prefix="ldi-preview-") as directory:
            output = Path(directory) / "page.png"
            result = subprocess.run(
                [sys.executable, "-m", "ldi.pdfpreview", str(path), str(page), str(output)],
                capture_output=True,
                text=True,
                timeout=40,
            )
            if result.returncode:
                raise HTTPException(422, "preview_unavailable")
            content = output.read_bytes()
            page_count = int(result.stdout.strip())
        with sessions() as s:
            current = service.authorized(s, document_id, p)
            if current.generation != generation or (
                require_approved and current.review_status != "approved"
            ):
                raise Conflict()
        return Response(
            content,
            media_type="image/png",
            headers={"X-PDF-Pages": str(page_count), "Cache-Control": "no-store"},
        )

    @app.get("/v1/reviews")
    def reviews(
        status: Literal["pending", "approved", "rejected"] = "pending", p=Depends(reviewer)
    ):
        return service.reviews(p, status)

    @app.get("/v1/review-options")
    def review_options(p=Depends(reviewer)):
        from ldi.taxonomy import Taxonomy

        taxonomy = Taxonomy(cfg.taxonomy)
        return {
            category: taxonomy.data.get(category, {})
            for category in (
                "types",
                "correspondents",
                "tags",
                "classification_domains",
                "organisations",
                "projects",
                "properties",
                "subjects",
            )
        }

    @app.post("/v1/documents/{document_id}/correspondents")
    def correspondent(document_id: str, body: CorrespondentRequest, p=Depends(reviewer)):
        from ldi.correspondents import DuplicateCorrespondent, create_correspondent

        try:
            return create_correspondent(cfg, sessions, p, document_id, **body.model_dump())
        except DuplicateCorrespondent as error:
            raise HTTPException(
                409, {"code": "correspondent_exists", "matches": error.matches}
            ) from None
        except ValueError as error:
            raise HTTPException(422, str(error)) from None

    @app.post("/v1/documents/{document_id}/catalogue/{category}")
    def catalogue(document_id: str, category: str, body: CatalogueRequest, p=Depends(reviewer)):
        from ldi.correspondents import DuplicateCorrespondent, save_catalogue_entry

        try:
            return save_catalogue_entry(
                cfg, sessions, p, document_id, category=category, **body.model_dump()
            )
        except DuplicateCorrespondent as error:
            raise HTTPException(
                409, {"code": "correspondent_exists", "matches": error.matches}
            ) from None
        except ValueError as error:
            raise HTTPException(422, str(error)) from None

    @app.get("/v1/reviews/{document_id}")
    def review_detail(document_id: str, p=Depends(reviewer)):
        return service.review_detail(document_id, p)

    @app.put("/v1/reviews/{document_id}/draft")
    def save_draft(document_id: str, body: DraftRequest, p=Depends(reviewer)):
        try:
            return service.save_draft(document_id, p, **body.model_dump())
        except ValueError:
            raise HTTPException(422, "invalid_values") from None

    @app.post("/v1/reviews/{document_id}/reprocess")
    def reprocess_review(document_id: str, body: ReviewVersionRequest, p=Depends(reviewer)):
        return service.reindex(p, document_id, **body.model_dump())

    @app.post("/v1/reviews/{document_id}")
    def review(document_id: str, body: ReviewRequest, p=Depends(reviewer)):
        return service.review(document_id, p, **body.model_dump())

    @app.get("/v1/totals")
    def totals(currency: str = Query(pattern="^[A-Z]{3}$"), p=Depends(auth)):
        return service.totals(p, currency)

    @app.post("/v1/jobs/{job_id}/retry")
    def retry(job_id: str, p=Depends(operator)):
        return service.retry(p, job_id)

    @app.post("/v1/documents/{document_id}/ocr/joint")
    def joint_check(document_id: str, body: OCRCheckRequest, p=Depends(reviewer)):
        return service.request_joint(p, document_id, body.generation)

    @app.post("/v1/documents/{document_id}/ocr/docling")
    def docling_check(document_id: str, body: OCRCheckRequest, p=Depends(reviewer)):
        return service.request_docling(p, document_id, body.generation)

    @app.post("/v1/documents/{document_id}/reindex")
    def reindex(document_id: str, p=Depends(operator)):
        return service.reindex(p, document_id)

    @app.post("/v1/control/{action}")
    def control(action: Literal["pause", "resume"], p=Depends(operator)):
        with sessions.begin() as s:
            s.merge(Control(key="paused", value={"enabled": action == "pause"}))
            s.add(Audit(actor=p.actor, action=action, details={}))
        return {"paused": action == "pause"}

    @app.post("/v1/intake/scan")
    def scan(p=Depends(operator)):
        if cfg.intake_domain not in p.domains:
            raise Forbidden()
        from ldi.intake import Intake

        scanner = Intake(cfg, sessions)
        # Explicit scan still observes stability twice.
        scanner.scan()
        time.sleep(cfg.stable_seconds)
        result = scanner.scan()
        with sessions.begin() as s:
            s.add(Audit(actor=p.actor, action="scan", details={"count": len(result)}))
        return result

    @app.get("/v1/metrics")
    def metrics(p=Depends(operator)):
        with sessions() as s:
            jobs = s.scalars(select(Job)).all()
            return {
                "jobs": len(jobs),
                "failed": sum(j.state == "failed" for j in jobs),
                "review": sum(j.state == "needs_review" for j in jobs),
                "oldest_pending_seconds": max(
                    [time.time() - j.created for j in jobs if j.state in {"pending", "retry_wait"}]
                    or [0]
                ),
            }

    return app
