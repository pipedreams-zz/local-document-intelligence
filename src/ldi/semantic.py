"""Lokale hybride Belegsuche mit privatem, versioniertem Vektorcache."""

from __future__ import annotations

import hashlib
import json
import math
import re
import sqlite3
from contextlib import closing
from functools import lru_cache
from threading import Lock

import httpx
import numpy as np

from ldi.tls import remote_tls


class EmbeddingUnavailable(RuntimeError):
    pass


class EmbeddingUnauthorized(EmbeddingUnavailable):
    pass


class EmbeddingRejected(EmbeddingUnavailable):
    pass


class EmbeddingTooLarge(EmbeddingUnavailable):
    """Das Paket überschreitet eine Grenze des Servers; kleinere Pakete können gelingen."""


# Wortlaute von llama.cpp, vLLM, TEI und OpenAI-kompatiblen Diensten.
SIZE_LIMIT = re.compile(
    r"context (size|length|window)|exceed_context|too (large|long)|maximum (context|input)|"
    r"must have less than \d+ tokens|maximum allowed batch size|max \d+ tokens per request",
    re.IGNORECASE,
)


def check_response(response):
    """Ablehnungen unterscheiden, ohne fremden Antworttext weiterzugeben."""
    status = response.status_code
    if status < 300:
        return
    if status in {401, 403}:
        raise EmbeddingUnauthorized(
            "Embedding-Server verweigert den Zugang. Token in der Konfiguration prüfen."
        )
    if status == 413 or (status in {400, 422, 500} and SIZE_LIMIT.search(response.text[:4000])):
        raise EmbeddingTooLarge(
            "Der Text ist zu lang für den Embedding-Server. Kontextgröße des Servers prüfen."
        )
    error = EmbeddingRejected(
        f"Embedding-Server lehnt die Anfrage ab (HTTP {status}). Modell-ID und Dienst prüfen."
    )
    error.status_code = status
    raise error


def normalize(vector):
    if not isinstance(vector, list) or not vector or len(vector) > 8192:
        raise ValueError("Ungültiger Embedding-Vektor")
    values = [float(v) for v in vector]
    norm = math.sqrt(sum(v * v for v in values))
    if not math.isfinite(norm) or norm == 0:
        raise ValueError("Ungültiger Embedding-Vektor")
    return [v / norm for v in values]


@lru_cache(maxsize=2)
def local_model(path, identity):
    from transformers import AutoModel, AutoTokenizer

    tokenizer = AutoTokenizer.from_pretrained(path, local_files_only=True, trust_remote_code=False)
    model = AutoModel.from_pretrained(path, local_files_only=True, trust_remote_code=False)
    model.eval()
    return tokenizer, model, Lock()


class Embedder:
    def __init__(self, cfg):
        self.cfg = cfg
        if cfg.embedding_artifacts:
            root = cfg.embedding_artifacts
            # Changed weights/configuration invalidate vectors, including in-place replacements.
            files = sorted(
                (p.name, p.stat().st_size, p.stat().st_mtime_ns)
                for p in root.iterdir()
                if p.is_file()
            )
            self.identity = (
                "e5-mean-v1:" + hashlib.sha256(json.dumps([str(root), files]).encode()).hexdigest()
            )
        elif cfg.embedding_base and cfg.embedding_model:
            cfg = self.cfg = cfg.model_copy()
            cfg.validate_endpoints()
            self.identity = cfg.embedding_base + ":" + cfg.embedding_model
        else:
            raise ValueError("Lokales Embedding-Modell fehlt")

        self.query_prefix = cfg.embedding_query_prefix
        self.passage_prefix = cfg.embedding_passage_prefix
        # Bestehende E5-Vektoren behalten ihre bisherige Identität.
        if (self.query_prefix, self.passage_prefix) != ("query: ", "passage: "):
            key = json.dumps([self.identity, self.query_prefix, self.passage_prefix])
            self.identity = "prefix-v1:" + hashlib.sha256(key.encode()).hexdigest()

    def encode(self, texts, query=False):
        prefix = self.query_prefix if query else self.passage_prefix
        inputs = [prefix + text for text in texts]
        if self.cfg.embedding_artifacts:
            import torch

            tokenizer, model, lock = local_model(str(self.cfg.embedding_artifacts), self.identity)
            with lock, torch.inference_mode():
                batch = tokenizer(
                    inputs, max_length=512, padding=True, truncation=True, return_tensors="pt"
                )
                hidden = model(**batch).last_hidden_state
                mask = batch["attention_mask"].unsqueeze(-1)
                pooled = (hidden * mask).sum(1) / mask.sum(1)
                vectors = pooled.tolist()
        else:
            token = self.cfg.embedding_token.get_secret_value().strip()
            try:
                with httpx.Client(
                    timeout=self.cfg.http_timeout,
                    verify=remote_tls(self.cfg),
                    trust_env=False,
                    follow_redirects=False,
                ) as client:
                    response = client.post(
                        self.cfg.embedding_base + "/embeddings",
                        json={"model": self.cfg.embedding_model, "input": inputs},
                        headers={"Authorization": "Bearer " + token} if token else {},
                    )
            except httpx.HTTPError as error:
                raise EmbeddingUnavailable(
                    "Embedding-Server nicht erreichbar oder ohne rechtzeitige Antwort. "
                    "Adresse und Verbindung prüfen."
                ) from error
            check_response(response)
            data = response.json()["data"]
            if sorted(item["index"] for item in data) != list(range(len(inputs))):
                raise ValueError("Unvollständige Embedding-Antwort")
            vectors = [item["embedding"] for item in sorted(data, key=lambda x: x["index"])]
        if len(vectors) != len(texts):
            raise ValueError("Unvollständige Embedding-Antwort")
        return [normalize(v) for v in vectors]


def enabled(cfg):
    return bool(cfg.embedding_artifacts or cfg.embedding_base)


class SemanticRetriever:
    def __init__(self, cfg, embedder=None):
        self.embedder = embedder or Embedder(cfg)
        self.root = cfg.data_root / "semantic"
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.path = self.root / "vectors-f32-v1.sqlite3"

    def _chunks(self, sources):
        chunks = []
        for source in sources:
            text = source["text"]
            for start in range(0, len(text), 1000):
                passage = text[start : start + 1200]
                if passage.strip():
                    key = hashlib.sha256(
                        json.dumps(
                            [self.embedder.identity, source["id"], source["generation"], passage],
                            ensure_ascii=False,
                        ).encode()
                    ).hexdigest()
                    chunks.append((key, passage, source))
        if len(chunks) > 20000:
            raise ValueError(
                "Semantischer Suchbereich zu groß; bitte Dokument oder Zeitraum eingrenzen"
            )
        return chunks

    def _connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        self.path.chmod(0o600)
        db.execute(
            "CREATE TABLE IF NOT EXISTS vectors (key TEXT PRIMARY KEY, vector BLOB NOT NULL)"
        )
        db.execute("CREATE TABLE IF NOT EXISTS too_long (key TEXT PRIMARY KEY)")
        return db

    def _read(self, chunks, keys_only=False):
        vectors = {}
        column = "1" if keys_only else "vector"
        with closing(self._connect()) as db:
            for key, _, _ in chunks:
                row = db.execute(f"SELECT {column} FROM vectors WHERE key=?", (key,)).fetchone()
                if row:
                    vectors[key] = None if keys_only else np.frombuffer(row[0], dtype="<f4")
        return vectors

    def _too_long(self, chunks):
        with closing(self._connect()) as db:
            return {
                key
                for key, _, _ in chunks
                if db.execute("SELECT 1 FROM too_long WHERE key=?", (key,)).fetchone()
            }

    def _batch(self, batch, allowed):
        """Paket berechnen und bei Größenablehnung halbieren; None heißt: nicht mehr erlaubt."""
        if not allowed():
            return None
        try:
            values = self.embedder.encode([text for _, text in batch])
        except EmbeddingTooLarge:
            if len(batch) == 1:
                with closing(self._connect()) as db, db:
                    db.execute("INSERT OR REPLACE INTO too_long VALUES (?)", (batch[0][0],))
                return {}
            middle = len(batch) // 2
            new = {}
            for part in (batch[:middle], batch[middle:]):
                result = self._batch(part, allowed)
                if result is None:
                    return None
                new.update(result)
            return new
        new = dict(zip((key for key, _ in batch), values, strict=True))
        if not allowed():
            return None
        with closing(self._connect()) as db, db:
            db.executemany(
                "INSERT OR REPLACE INTO vectors VALUES (?,?)",
                [(key, np.asarray(value, dtype="<f4").tobytes()) for key, value in new.items()],
            )
            db.executemany("DELETE FROM too_long WHERE key=?", [(key,) for key in new])
        return new

    def count_too_long(self, sources):
        return len(self._too_long(self._chunks(sources)))

    def precompute(self, sources, allowed, progress, once=False):
        chunks = self._chunks(sources)
        cached = self._read(chunks, keys_only=True)
        too_long = self._too_long(chunks)
        missing = {k: t for k, t, _ in chunks if k not in cached}
        # Zu lange Abschnitte erst wieder versuchen, wenn sonst nichts mehr fehlt:
        # nach einer Wiederholung oder erneut mit `ldi embed`, etwa bei größerem Serverkontext.
        regular = [(k, t) for k, t in missing.items() if k not in too_long]
        retry = [(k, t) for k, t in missing.items() if k in too_long]
        if regular and once:
            retry = []
        pending = regular + retry
        for start in range(0, len(pending), 16):
            new = self._batch(pending[start : start + 16], allowed)
            if new is None:
                return False
            progress(len(new))
            if once and regular:
                return len(regular) <= 16
        return True

    def rank(self, query, sources, limit=8):
        if not sources:
            return []
        chunks = self._chunks(sources)
        vectors = self._read(chunks)
        too_long = self._too_long(chunks)
        missing = list(
            {k: t for k, t, _ in chunks if k not in vectors and k not in too_long}.items()
        )
        if len(missing) > 16:
            raise EmbeddingUnavailable(
                "Semantischer Index noch unvollständig. Bitte Worker abwarten oder ldi embed ausführen und erneut fragen."
            )
        if missing:
            vectors.update(self._batch(missing, lambda: True) or {})
        q = self.embedder.encode([query], query=True)[0]
        words = set(re.findall(r"\w+", query.casefold())) - set(
            "wie was wann wo wer welche welcher ist sind der die das ein eine und von im in mit für".split()
        )
        scores = []
        # Begrenzte Arbeitsmatrix, auch bei sehr vielen hochdimensionalen Abschnitten.
        query_vector = np.asarray(q, dtype=np.float64)
        for start in range(0, len(chunks), 512):
            block = list(enumerate(chunks[start : start + 512], start))
            rows = [vectors[key] for _, (key, _, _) in block if key in vectors]
            if any(len(row) != len(q) for row in rows):
                raise ValueError("Embedding-Dimension geändert; Modellkonfiguration prüfen")
            matrix = np.asarray(rows, dtype=np.float32).reshape(len(rows), len(q))
            cosines = np.einsum("ij,j->i", matrix, query_vector)
            if not np.isfinite(cosines).all() or not matrix.any(axis=1).all():
                raise ValueError("Ungültiger Embedding-Vektor")
            similarity = iter(cosines)
            for index, (key, passage, _) in block:
                lexical = sum(word in passage.casefold() for word in words)
                # Abschnitte ohne Vektor bleiben über ihre Wörter auffindbar.
                cosine = float(next(similarity)) if key in vectors else None
                scores.append((index, cosine, lexical))
        semantic_order = sorted(
            (x for x in scores if x[1] is not None), key=lambda x: x[1], reverse=True
        )
        lexical_order = sorted((x for x in scores if x[2]), key=lambda x: x[2], reverse=True)
        ranks: dict[int, float] = {}
        for ordering in [semantic_order, lexical_order]:
            for rank, (index, _, _) in enumerate(ordering):
                ranks[index] = ranks.get(index, 0) + 1 / (60 + rank + 1)
        result, seen = [], set()
        for index in sorted(ranks, key=lambda index: ranks[index], reverse=True):
            _, passage, source = chunks[index]
            if source["id"] in seen:
                continue
            seen.add(source["id"])
            result.append({**source, "retrieval_excerpt": passage, "retrieval_method": "hybrid"})
            if len(result) == limit:
                break
        return result
