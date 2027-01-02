"""Nachgebildeter Modellserver für den Containertest: HTTPS, OpenAI-Format, nur Standardbibliothek.

Die Antworten entstehen ausschließlich aus dem Text, den LDI mitschickt. Fehlt dort eine
Angabe, fehlt sie auch in der Antwort. Der Test erkennt so eine ausgefallene OCR.
"""

import hashlib
import json
import math
import re
import ssl
import subprocess
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HOST = "models.example.test"
CERT, KEY = "/tmp/cert.pem", "/tmp/key.pem"
CHAT_MODEL, EMBEDDING_MODEL, TOKEN = "synthetic", "synthetic-embedding", "synthetic-token"
CLAIMS = (
    ("title", r"Invoice (LDI-\d{3})", "Rechnung {}"),
    ("type", r"(Invoice)", "invoice"),
    ("document_date", r"Date:\s*(\d{4}-\d{2}-\d{2})", "{}"),
    ("invoice_number", r"Invoice (LDI-\d{3})", "{}"),
    ("amount", r"Total:\s*(\d+\.\d{2})\s*EUR", "{}"),
    ("currency", r"Total:\s*\d+\.\d{2}\s*(EUR)", "{}"),
)
counts = {"classify": 0, "ask": 0, "passages": 0, "queries": 0}


def classify(payload):
    counts["classify"] += 1
    lines = [line for block in payload["DATA"] for line in block["lines"]]
    claims = []
    for field, pattern, template in CLAIMS:
        for source_id, text in lines:
            match = re.search(pattern, text)
            if match and field in payload["allowed_fields"]:
                claims.append(
                    {
                        "field": field,
                        "value": template.format(match[1]),
                        "source_ids": [source_id],
                    }
                )
                break
    return {"claims": claims}


def answer(payload):
    counts["ask"] += 1
    for source in payload["DATA"]:
        match = re.search(r"Total:\s*(\d+\.\d{2})\s*EUR", source["text"])
        if match:
            return {
                "answer": f"Der Gesamtbetrag beträgt {match[1]} EUR.",
                "citations": [source["id"]],
                "insufficient": False,
            }
    return {"answer": "", "citations": [], "insufficient": True}


def embed(text):
    counts["queries" if text.startswith("query: ") else "passages"] += 1
    vector = [0.01] * 64
    for word in re.findall(r"\w+", text.casefold()):
        vector[hashlib.sha256(word.encode()).digest()[0] % 64] += 1
    norm = math.sqrt(sum(v * v for v in vector))
    return [v / norm for v in vector]


class Handler(BaseHTTPRequestHandler):
    def reply(self, status, value):
        body = json.dumps(value).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.reply(200, counts) if self.path == "/counts" else self.reply(404, {})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.headers.get("Authorization") != "Bearer " + TOKEN:
            return self.reply(401, {"error": "token"})
        if self.path == "/v1/chat/completions" and body["model"] == CHAT_MODEL:
            payload = json.loads(body["messages"][-1]["content"])
            result = answer(payload) if "question" in payload else classify(payload)
            message = {"role": "assistant", "content": json.dumps(result)}
            return self.reply(200, {"choices": [{"finish_reason": "stop", "message": message}]})
        if self.path == "/v1/embeddings" and body["model"] == EMBEDDING_MODEL:
            data = [{"index": i, "embedding": embed(t)} for i, t in enumerate(body["input"])]
            return self.reply(200, {"data": data})
        self.reply(404, {"error": "model_or_path"})

    def log_message(self, *args):
        pass


def main():
    subprocess.run(
        ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2"]
        + ["-subj", "/CN=" + HOST, "-addext", "subjectAltName=DNS:" + HOST]
        + ["-keyout", KEY, "-out", CERT],
        check=True,
        capture_output=True,
    )
    server = ThreadingHTTPServer(("0.0.0.0", 443), Handler)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(CERT, KEY)
    server.socket = context.wrap_socket(server.socket, server_side=True)
    print("bereit", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
