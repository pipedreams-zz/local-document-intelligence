from __future__ import annotations

import os
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

import yaml
from pydantic import BaseModel, ConfigDict, Field, SecretStr, model_validator


class Principal(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    actor: str
    token: SecretStr
    role: str = "read"
    domains: set[str] = Field(default_factory=set)


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    database_url: SecretStr
    data_root: Path
    inbox: Path
    taxonomy: Path = Path("config/taxonomy.example.yaml")
    public_origin: str | None = None
    apple_ocr_url: str | None = None
    apple_ocr_token: SecretStr = SecretStr("")
    apple_ocr_ca: Path | None = None
    mlx_remote: bool = False
    chat_base: str = "http://127.0.0.1:9931/v1"
    chat_model: str = "ggml-org/gemma-4-12B-it-GGUF:Q8_0"
    chat_token: SecretStr = SecretStr("")
    chat_format: str = "json_schema"
    embedding_query_prefix: str = "query: "
    embedding_passage_prefix: str = "passage: "
    embedding_artifacts: Path | None = None
    embedding_base: str | None = None
    embedding_model: str | None = None
    embedding_token: SecretStr = SecretStr("")
    qdrant_base: str | None = None
    qdrant_token: SecretStr = SecretStr("")
    paperless_base: str = "http://127.0.0.1:8000"
    paperless_browser_base: str | None = None
    paperless_token: SecretStr = SecretStr("")
    paperless_enabled: bool = False
    paperless_catalogue_view_users: list[int] = Field(default_factory=list)
    paperless_custom_field: int | None = None
    api_base: str = "http://127.0.0.1:8090/v1"
    client_token: SecretStr = SecretStr("")
    principals: list[Principal] = Field(default_factory=list)
    remote_allowlist: set[str] = Field(default_factory=set)
    remote_ca: Path | None = None
    max_bytes: int = Field(default=50_000_000, ge=1024)
    max_pages: int = Field(default=200, ge=1)
    process_timeout: int = Field(default=600, ge=1)
    http_timeout: int = Field(default=180, ge=1)
    lease_seconds: int = Field(default=90, ge=3)
    max_attempts: int = Field(default=5, ge=1)
    stable_seconds: float = Field(default=5, ge=0)
    scan_interval: float = Field(default=15, ge=0.1)
    min_free_bytes: int = Field(default=1_000_000_000, ge=0)
    context_tokens: int = Field(default=8192, ge=2048)
    response_tokens: int = Field(default=1024, ge=128)
    languages: list[str] = Field(default_factory=lambda: ["de-DE", "en-US"])
    docling_artifacts: Path | None = None
    granite_artifacts: Path | None = None
    paddle_artifacts: Path | None = None
    granite_repetition_penalty: float = Field(default=1.05, ge=1.0, le=1.2)
    granite_dpi: int = Field(default=144, ge=96, le=216)
    ocr_engine: Literal["apple", "tesseract"] = "apple"
    tesseract_languages: list[str] = Field(default_factory=lambda: ["deu", "eng"])
    full_page_ocr: bool = False
    extraction_mode: Literal["docling", "apple_paddle", "apple_direct", "paddle"] = "docling"
    paddle_backend: Literal["cpu", "mlx"] = "cpu"
    paddle_model_version: Literal["1.5", "1.6", "1.8"] = "1.8"
    paddle_image_ocr: bool = True
    requests_per_minute: int = Field(default=60, ge=1)
    intake_domain: str = "unclassified"

    @model_validator(mode="after")
    def validate_settings(self):
        if self.paperless_browser_base:
            u = urlsplit(self.paperless_browser_base)
            if (
                u.scheme not in {"http", "https"}
                or not u.hostname
                or u.username
                or u.password
                or u.path.strip("/")
                or u.query
                or u.fragment
                or (u.scheme == "http" and u.hostname not in {"127.0.0.1", "localhost", "::1"})
            ):
                raise ValueError("Paperless-Browseradresse benötigt HTTPS oder lokales HTTP")
            self.paperless_browser_base = self.paperless_browser_base.rstrip("/")
        if self.public_origin:
            p = urlsplit(self.public_origin)
            if (
                p.scheme != "https"
                or not p.hostname
                or p.username
                or p.password
                or p.query
                or p.fragment
                or p.path.strip("/")
            ):
                raise ValueError("Öffentliche Oberfläche benötigt einen HTTPS-Ursprung")
            self.public_origin = self.public_origin.rstrip("/")
        if self.mlx_remote and not self.apple_ocr_url:
            raise ValueError("Remote-MLX benötigt den authentifizierten Mac-OCR-Dienst")
        if self.apple_ocr_url and len(self.apple_ocr_token.get_secret_value()) < 32:
            raise ValueError("Apple-OCR benötigt ein privates Token mit mindestens 32 Zeichen")
        self.validate_endpoints()
        return self

    def validate_endpoints(self):
        for name in (
            "chat_base",
            "embedding_base",
            "paperless_base",
            "qdrant_base",
            "api_base",
            "apple_ocr_url",
        ):
            value = getattr(self, name)
            if value is None:
                continue
            p = urlsplit(value)
            if (
                not p.hostname
                or p.username is not None
                or p.password is not None
                or p.query
                or p.fragment
                or p.scheme not in {"http", "https"}
            ):
                raise ValueError("Endpointformat unzulässig")
            origin = f"{p.scheme}://{p.netloc}"
            if name == "apple_ocr_url" and p.scheme != "https":
                raise ValueError("Apple-OCR benötigt TLS")
            if p.hostname not in {"127.0.0.1", "localhost", "::1"}:
                if origin not in self.remote_allowlist or p.scheme != "https":
                    raise ValueError("Remote-Endpoint braucht TLS und explizite Allowlist")
            if name in {"chat_base", "embedding_base", "api_base"} and p.path.rstrip("/") != "/v1":
                raise ValueError("API-Basis muss genau /v1 enthalten")
            if name in {"paperless_base", "qdrant_base", "apple_ocr_url"} and p.path.strip("/"):
                raise ValueError("Serverbasis darf keinen Pfad enthalten")
            setattr(self, name, value.rstrip("/"))
        if bool(self.embedding_base) != bool(self.embedding_model):
            raise ValueError("Embedding-Basis und Modell gemeinsam setzen")

    @model_validator(mode="after")
    def validate_artifacts(self):
        if self.embedding_artifacts:
            self.embedding_artifacts = self.embedding_artifacts.expanduser().resolve()
            if not self.embedding_artifacts.is_dir() or self.embedding_base:
                raise ValueError("Lokalen Modellordner oder Embedding-Server konfigurieren")
        tokens = [p.token.get_secret_value() for p in self.principals]
        if len(tokens) != len(set(tokens)) or any(len(t) < 32 for t in tokens):
            raise ValueError("API-Tokens müssen eindeutig und mindestens 32 Zeichen lang sein")
        if any(p.role not in {"read", "review", "operator"} for p in self.principals):
            raise ValueError("Unbekannte Rolle")
        if self.response_tokens >= self.context_tokens // 2:
            raise ValueError("Antwortreserve zu groß")
        self.data_root = self.data_root.expanduser().resolve()
        self.inbox = self.inbox.expanduser().resolve()
        return self


def load_settings(path: Path | None = None) -> Settings:
    if path is None:
        configured = os.environ.get("LDI_CONFIG")
        root = Path.home() / ".config/ldi"
        # Match init_config.py, while retaining existing legacy installations.
        path = Path(configured) if configured else root / "server.yaml"
        if not configured and not path.exists():
            path = root / "config.yaml"
    try:
        if path.stat().st_mode & 0o077:
            raise ValueError("Konfigurationsdatei benötigt chmod 600")
        values = yaml.safe_load(path.read_text())
        # Stackvariable LDI_INBOX: eingebundener Hostordner statt der Inbox im Volume.
        if os.environ.get("LDI_INBOX_SOURCE", "").strip():
            values["inbox"] = "/inbox"
        return Settings.model_validate(values)
    except Exception:
        raise ValueError(
            "LDI-Konfiguration fehlt oder ist ungültig; Pfade, Rechte und Werte prüfen"
        ) from None


class ClientSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    api_base: str = "http://127.0.0.1:8090/v1"
    client_token: SecretStr
    http_timeout: int = 180
    remote_allowlist: set[str] = Field(default_factory=set)

    @model_validator(mode="after")
    def endpoint(self):
        u = urlsplit(self.api_base)
        if u.username or u.password or u.query or u.fragment or u.path.rstrip("/") != "/v1":
            raise ValueError("Ungültige API-Basis")
        if u.scheme not in {"http", "https"}:
            raise ValueError("Ungültiges Protokoll")
        if u.hostname not in {"127.0.0.1", "localhost", "::1"}:
            if u.scheme != "https" or f"{u.scheme}://{u.netloc}" not in self.remote_allowlist:
                raise ValueError("Remote-Endpunkt nicht erlaubt")
        self.api_base = self.api_base.rstrip("/")
        return self


def load_client() -> ClientSettings:
    path = Path(os.environ.get("LDI_CLIENT_CONFIG", str(Path.home() / ".config/ldi/client.yaml")))
    try:
        if path.stat().st_mode & 0o077:
            raise ValueError()
        return ClientSettings.model_validate(yaml.safe_load(path.read_text()))
    except Exception:
        raise ValueError("LDI-Clientkonfiguration fehlt oder ist ungültig") from None
