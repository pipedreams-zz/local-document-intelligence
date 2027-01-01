"""TLS-Brücke zu einem festen Loopback-Dienst; keine Retries oder Serveränderungen."""

from __future__ import annotations

import argparse
import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import uvicorn
import yaml
from fastapi import FastAPI, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, SecretStr, model_validator


class BridgeConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    upstream: str
    token: SecretStr
    upstream_authorization: SecretStr = SecretStr("")
    kind: str = Field(pattern="^(model|paperless)$")
    max_bytes: int = Field(default=64 * 1024 * 1024, ge=1024, le=256 * 1024 * 1024)
    timeout: int = Field(default=600, ge=1, le=7200)

    @model_validator(mode="after")
    def validate_target(self):
        u = urlsplit(self.upstream)
        if (
            u.scheme != "http"
            or u.hostname not in {"127.0.0.1", "::1"}
            or u.username
            or u.password
            or u.path.strip("/")
            or u.query
            or u.fragment
        ):
            raise ValueError("Festes HTTP-Loopback-Ziel ohne Pfad erforderlich")
        if len(self.token.get_secret_value()) < 32:
            raise ValueError("Privates Brückentoken zu kurz")
        return self


def create_app(cfg: BridgeConfig, transport=None):
    @asynccontextmanager
    async def lifespan(app):
        async with httpx.AsyncClient(
            timeout=cfg.timeout, trust_env=False, follow_redirects=False, transport=transport
        ) as client:
            app.state.client = client
            yield

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    @app.api_route("/{path:path}", methods=["GET", "POST", "PATCH", "PUT", "DELETE"])
    async def forward(path: str, request: Request):
        scheme = "Token" if cfg.kind == "paperless" else "Bearer"
        expected = scheme + " " + cfg.token.get_secret_value()
        if not secrets.compare_digest(request.headers.get("authorization", ""), expected):
            raise HTTPException(401, "Authentifizierung erforderlich")
        if cfg.kind == "model":
            allowed = (request.method, path) in {
                ("GET", "v1/models"),
                ("POST", "v1/chat/completions"),
                ("POST", "v1/embeddings"),
            }
        else:
            allowed = path.startswith("api/") and not any(x in path for x in ("..", "\\", "%"))
        if not allowed:
            raise HTTPException(403, "Route nicht freigegeben")
        body = bytearray()
        async for chunk in request.stream():
            body.extend(chunk)
            if len(body) > cfg.max_bytes:
                raise HTTPException(413, "Anfrage zu groß")
        headers = {
            key: request.headers[key]
            for key in ("content-type", "accept")
            if key in request.headers
        }
        if cfg.upstream_authorization.get_secret_value():
            headers["Authorization"] = cfg.upstream_authorization.get_secret_value()
        # No client-controlled host, redirects or retries. Caller owns persistent outbox.
        url = cfg.upstream.rstrip("/") + "/" + path
        try:
            async with app.state.client.stream(
                request.method,
                url,
                params=request.query_params,
                headers=headers,
                content=bytes(body),
            ) as reply:
                result = bytearray()
                async for chunk in reply.aiter_bytes():
                    result.extend(chunk)
                    if len(result) > cfg.max_bytes:
                        raise HTTPException(
                            502, "Antwort zu groß; Ausgang gegebenenfalls abgleichen"
                        )
                extra = {}
                if cfg.kind == "paperless" and path == "api/profile/" and reply.is_success:
                    from ldi.component_versions import parse

                    value = reply.headers.get("X-Version")
                    if parse(value):
                        extra["X-Version"] = value
                return Response(
                    bytes(result),
                    status_code=reply.status_code,
                    headers={
                        "Content-Type": reply.headers.get(
                            "content-type", "application/octet-stream"
                        ),
                        "Cache-Control": "no-store",
                        **extra,
                    },
                )
        except httpx.HTTPError:
            raise HTTPException(
                502, "Dienst nicht erreichbar; unklaren Ausgang abgleichen"
            ) from None

    return app


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--config", type=Path, required=True)
    p.add_argument("--cert", type=Path, required=True)
    p.add_argument("--key", type=Path, required=True)
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, required=True)
    a = p.parse_args()
    if a.config.stat().st_mode & 0o077 or a.key.stat().st_mode & 0o077:
        raise SystemExit("Konfiguration und Schlüssel benötigen private Dateirechte")
    cfg = BridgeConfig.model_validate(yaml.safe_load(a.config.read_text()))
    uvicorn.run(
        create_app(cfg),
        host=a.host,
        port=a.port,
        ssl_certfile=str(a.cert),
        ssl_keyfile=str(a.key),
        proxy_headers=False,
        access_log=False,
    )


if __name__ == "__main__":
    main()
