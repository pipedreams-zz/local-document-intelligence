# Konfiguration

Server: `LDI_CONFIG` zeigt auf eine externe YAML-Datei mit Modus 600.
CLI/Hermes-API-Client: **separate** `LDI_CLIENT_CONFIG`, ebenfalls Modus 600,
nur `api_base`, `client_token`, `http_timeout`, `remote_allowlist`.
Ohne Variablen: `~/.config/ldi/config.yaml` bzw. `~/.config/ldi/client.yaml`.
Vom Setup erzeugte Dateien heißen `server.yaml` und rollenbezogene `*-client.yaml`;
daher Variablen ausdrücklich setzen. Beispiele unter `config/` sind keine aktiven Secrets.

| Einstellung | Default / Wirkung |
|---|---|
| database_url | Pflicht; produktiv `postgresql+psycopg://…/ldi` |
| data_root, inbox | Pflicht, externe lokale Wurzeln. `LDI_INBOX_SOURCE` (im Portainer-Stack aus `LDI_INBOX`) ersetzt inbox durch `/inbox`. |
| taxonomy | Einzeldatei (Altbestand) oder modulares Verzeichnis; siehe [Taxonomie v2](taxonomy-v2.md). Absoluter privater Pfad empfohlen |
| chat_base | `http://127.0.0.1:9931/v1` |
| chat_model | `ggml-org/gemma-4-12B-it-GGUF:Q8_0` |
| chat_format | `json_schema`; `json_object` nur nach separater Capability-Probe |
| chat_token | separater optionaler Token |
| paperless_base | `http://127.0.0.1:8000` |
| paperless_enabled | false bis isolierte API-Abnahme erfolgt |
| paperless_token | separater API-Token mit benötigten Dokumentrechten |
| paperless_custom_field | optional: bereits eingerichtete Textfeld-ID |
| embedding_base/model/token | Basis und Modell gemeinsam setzen. Token optional. Im Netz HTTPS und Ursprung in remote_allowlist eintragen. |
| qdrant_base/token | separat; optionales Infrastrukturprofil |
| principals | `actor`, eindeutiger Token (mindestens 32 Zeichen), Rolle, erlaubte Domänen |
| intake_domain | `unclassified`; Modell darf Berechtigungsdomäne nicht ändern |
| languages | `[de-DE, en-US]` für OcrMac |
| docling_artifacts | lokales Modellverzeichnis, standardmäßig nicht gesetzt |
| full_page_ocr | false; für explizite Scan-Tests aktivierbar |
| max_bytes / max_pages | 50.000.000 / 200 |
| process_timeout | 600 Sekunden pro PDF-Unterprozess; Klassifikationszeitbudget |
| http_timeout | 180 Sekunden; Last/Timeout führt zu begrenztem Retry |
| lease_seconds / max_attempts | 90 / 5 |
| stable_seconds / scan_interval | 5 / 15 Sekunden |
| min_free_bytes | 1.000.000.000; darunter Intake pausieren |
| context_tokens / response_tokens | 8192 / 1024; konservatives UTF-8-Budget |
| requests_per_minute | 60 je API-Actor und API-Prozess |
| remote_allowlist | leer; externer HTTP-Ursprung benötigt HTTPS + expliziten Eintrag |

LLM und OCR besitzen jeweils einen lokalen Dateilock. Mehrere Worker sind möglich;
OCR läuft trotzdem nur einmal gleichzeitig. Der OCR-Unterprozess hält den Lock selbst,
sodass ein Absturz seines Elternprozesses keine zweite aktive OCR erlaubt. CPU-Zeit,
Ausgabedateigröße und Wall-Clock-Timeout begrenzen PDF-Kinder. Es gibt keine behauptete
harte RAM-Isolation auf macOS; ein Worker ist der konservative Startwert.

Die API bindet nur Loopback (`ldi api --port 8090`). Eine Änderung an externen Endpoints
erfordert zusätzlich eine bewusst durchgeführte Daten-/Rechtemigration, siehe Migration.
Keine URL-Credentials, Queryparameter oder doppelten `/v1/v1`-Suffixe in HTTP-Basen.
HTTPX verwendet keinen impliziten Umgebungsproxy und folgt keinen Redirects.

Taxonomie: stabile IDs, versionierte Labels/Synonyme, bekannte Typen, Tags und Partner.
Standardmäßig sind Tags/Partner leer; frei erfundene IDs werden abgewiesen. Fachfeldtypen
sind im strikten `Proposal`-Schema festgelegt; die YAML-Feldliste dokumentiert sie,
sie erzeugt keinen beliebigen dynamischen Code oder neue Datentypen.

## OCR-Hauptquelle und Gegenprüfung

`extraction_mode: apple_paddle` aktiviert Apple Vision direkt plus unabhängige
Paddle-Gegenprüfung und getrennte KI-Feldanalysen. `paddle_backend: mlx` gilt
für die vorhandene Mac-MLX-Umgebung; `cpu` nutzt eine separat installierte
Paddle-Laufzeit. Der portable Standard bleibt `extraction_mode: docling`.
Keine automatischen Downloads. Die private lokale Konfiguration kann davon
abweichen. Details zu Review, Nachprüfung und Systemvoraussetzungen:
[Produktive OCR-Gegenprüfung](ocr-produktiv.md).

`paddle_model_version: "1.5"` ist der kompatible Standard; `"1.6"` wählt
explizit die neue Modellgeneration. Dazu muss `paddle_artifacts` den passenden
lokalen Modellbestand einschließlich `PP-DocLayoutV3` enthalten. Fehlende
Gewichte führen zu einem Einrichtungsfehler, niemals zu einem automatischen
Download. Verfügbare Produktionsprofile: [OCR-Profile](ocr-profile.md).

## Manuelle Versionsprüfung

Unter **Administration → Updates** zuerst „Externe Versionsprüfung erlauben“
aktivieren und dann „Jetzt prüfen“ wählen. Die Freigabe ist anfangs ausgeschaltet
und gilt für die Installation. Das Öffnen der Seite liest nur lokale Daten.
Die Prüfung läuft ausschließlich auf Anforderung über den Operatorzugang.
Das Abschalten verhindert weitere Prüfungen und lässt den letzten Stand sichtbar.

| Komponente | Herkunft der installierten Version |
|---|---|
| LDI | Version des laufenden Python-Pakets |
| Docling und PaddleOCR | Paketmetadaten der LDI-Laufzeit und separat des Mac-Dienstes |
| Paperless-ngx | Bei aktivierter Integration der Antwortheader `X-Version` von `/api/profile/` ohne Auswertung des Profilinhalts |
| LDI Mac OCR | Bei konfiguriertem Dienst das Feld `ldi_version` aus `/lab-capabilities` |

Der Vergleich für den Mac-Dienst betrifft die LDI-Softwareversion. Installer-Build,
Docling Core, PaddlePaddle, OCRmac sowie MLX, MLX-LM, MLX Metal und MLX-VLM
der separaten MLX-Umgebung erscheinen bei Erkennung als reine Versionsangaben.
Das gilt auch für das Tesseract-Programm der LDI-Laufzeit. Für diese Einträge
erfolgt kein Release-Vergleich. Modellgewichte und Infrastruktur wie Redis
gehören nicht zum Softwareinventar der OCR-Dienste.

Bei einem Update auch den Mac-OCR-Dienst und gegebenenfalls die lokale
Paperless-TLS-Brücke aktualisieren und nach Abschluss laufender Aufträge
neu starten. Die Brücke gibt bei erfolgreichen Profilanfragen ausschließlich
den geprüften Versionsheader zusätzlich weiter. Keine zusätzlichen
Administrationsrechte erforderlich. Danach „Jetzt prüfen“ erneut ausführen.
Ältere Dienste ohne Versionsangabe erscheinen als unbekannt.

Die Prüfung liest über die [GitHub-Releases-API](https://docs.github.com/en/rest/releases/releases)
jeweils bis zu 30 Releases derselben vier öffentlichen Projekte
`pipedreams-zz/local-document-intelligence`, `docling-project/docling`,
`PaddlePaddle/PaddleOCR` und `paperless-ngx/paperless-ngx`.
Die ausgehende IP-Adresse ist für GitHub sichtbar. Die Anfragen enthalten keine
Dokumente, Kontodaten oder Versionsliste der Installation. Konfigurierte
Dienstzugänge bleiben auf den jeweiligen Dienst beschränkt.

Verglichen wird die höchste auswertbare Version pro Kanal. Ein Strich bedeutet
fehlende Angaben. Der Zeitpunkt der letzten vollständigen Prüfung bleibt bei
Teilfehlern erhalten. Auszüge aus den neuesten Release-Hinweisen werden nach
Stichwörtern gruppiert und können unvollständig sein. Prüfe vor einem Upgrade
auch die verlinkten Originalhinweise und übersprungene Zwischenversionen.
Die Funktion verändert keine Software und startet keine Dienste neu.
