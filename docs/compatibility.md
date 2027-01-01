# Kompatibilität und Schnittstellen

Verbindliche Python-Abhängigkeiten stehen
in `pyproject.toml` und `uv.lock`. Ein Paket-Pin ist keine Live-Abnahme jeder
Betriebssystem-/Hardwarekombination.

| Komponente | Gepinnter Stand / Einsatz |
|---|---|
| Python | 3.12; Docker-Basis 3.12.11 |
| FastAPI / Pydantic | 0.115.12 / 2.11.4 |
| SQLAlchemy / Alembic | 2.0.40 / 1.15.2 |
| Typer / Click | 0.27.3 / 8.1.8 |
| Docling / OcrMac | 2.159.2 / 1.0.0; OcrMac nur macOS |
| PaddleOCR / PaddlePaddle | optional 3.8.0 / 3.2.2 |
| MLX | getrennte experimentelle macOS-Umgebung, eigene Requirements |
| Paperless | 3.6.3 über die öffentliche API |
| Datenbank | SQLite für portable Einzelinstanz, PostgreSQL optional |

## Modellserver

LDI benötigt einen konfigurierten OpenAI-kompatiblen Chat-Endpunkt mit zur
Installation passender Modell-ID. Strukturierte Antworten werden validiert;
unvollständige oder unbelegte Werte werden nicht automatisch freigegeben.
Bestehende llama.cpp-/Hermes-Dienste werden nicht verändert. Remote-Endpunkte
benötigen HTTPS und eine explizite Allowlist. Kein Cloud-Ersatzdienst.

## Paperless

Upload, Taskabgleich, Dokumentmetadaten, Kataloge und benutzerdefinierte Felder
werden über die API verarbeitet. Das Dienstkonto benötigt passende Rechte.
Die Freigabe von Katalogen an Browserbenutzer ist gesondert zu konfigurieren.
Ein erfolgreicher Upload allein beweist nicht, dass ein Benutzer alle Metadaten
sehen darf. Unklare Upload-Ausgänge werden über die persistente Outbox abgeglichen.

## Plattformen und Abnahme

Apple Vision und MLX laufen auf macOS. Ein Linux-Container kann Apple OCR über
den gesonderten Mac-Dienst verwenden. Docling/Tesseract ist die Linux-Basis.
Modelle müssen passend zur Version separat bereitgestellt werden.

Synthetische Tests, tatsächliche Engine-Läufe mit synthetischen PDFs und die
Live-Abnahme mit externen Diensten sind unterschiedliche Nachweise.
Die Linux/AMD64-, Netzwerk-, Rechte- und Restore-Abnahme in der Zielumgebung bleibt
vor regulärer Nutzung erforderlich. Siehe [Release-Vorbereitung](release-vorbereitung.md).
