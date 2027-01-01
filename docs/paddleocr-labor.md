# PaddleOCR im lokalen OCR-Labor

PaddleOCR-VL 1.8 ist der Standard für Paddle auf CPU und MLX. Die gewählte
OCR-Pipeline bleibt erhalten. Explizite Werte für `paddle_model_version`
haben Vorrang. Die Versionen `"1.5"` und `"1.6"` nutzen weiterhin PP-DocLayoutV3.

## Bestehende Installation aktualisieren

Vor dem Update die Konfiguration und die Paperless-Datenbank samt Volumes sichern.
Bei einer Installation mit älteren Gewichten zuerst die bisherige Version explizit
in der privaten Konfiguration festhalten. LDI und gegebenenfalls den Mac-Dienst
gemeinsam aktualisieren. Danach im Mac-Dienst **Modelle.command** ausführen oder
den unten gezeigten Setup-Befehl verwenden. Erst nach der Installation
`paddle_model_version: "1.8"` setzen und die Dienste neu starten.
Die Laufzeit lädt fehlende Modelle nicht nach.

Für den Vergleich im selben Modellverzeichnis zusätzlich den Setup-Befehl mit
`--version 1.5` ausführen, falls diese Gewichte fehlen. Im OCR-Labor stehen
„PaddleOCR-VL 1.5 · CPU“ und „PaddleOCR-VL 1.8 / 1.5 vergleichen · CPU“ zur Verfügung.
Der Vergleich läuft nacheinander und ändert den Standard nicht.

Jedes erfolgreiche Laborergebnis bietet „Rohtext“ und „Vorschau · HTML / Markdown“.
Die Vorschau ist standardmäßig aktiv und verarbeitet auch gemischte Ausgaben:
Markdown-Überschriften und -Tabellen sowie HTML-Tabellen mit `colspan`/`rowspan`.
Sie zeigt ausschließlich passive Formatierung, keine Skripte, externen Bilder,
Links oder dokumenteigenen CSS-Regeln. Der Rohtext bleibt unverändert.

## Unabhängige Apple-Vision-Kontrollspur

Auf macOS gibt es zusätzlich „Apple Vision direkt · ohne Docling“ und
„Apple Vision direkt / PaddleOCR vergleichen“. Die direkte Spur rastert jede
Seite mit 216 dpi (maximal 4096 Pixel) und liest sie mit Apple Vision `accurate`.
Sie verwendet weder Doclings Bereichsauswahl noch Tabellenrekonstruktion.
Erkannte Zeilen bleiben unverändert; die Vorschau bildet keine künstlichen Tabellen.

Unter „Seitenbelege ansehen“ stehen die Zeilentexte und Positionen. Für die
direkte Spur sind diese normiert (0–1, Ursprung links oben); Paddle-Koordinaten
sind dagegen Pixel im gerasterten Seitenbild. Beleg-IDs enthalten Dokument,
Generation, Seite und Zeilenindex. OCR-Konfidenzen bleiben technische Angaben
und sind kein Nachweis inhaltlicher Richtigkeit.

Der Vergleich führt beide Verfahren nacheinander aus und erhält ein erfolgreiches
Ergebnis auch dann, wenn das andere scheitert. Er vereinigt oder bestätigt keine
Metadaten automatisch und verändert weder produktive OCR noch Reviewwerte.
Die vorhandene Ganzseiten-Option ist jetzt ausdrücklich als Docling-Ausgabe
gekennzeichnet. Die direkte Spur ist unter Linux nicht verfügbar und nutzt
keinen automatisch gewählten Remote-Dienst.

## Hybrid-Modus (experimentell)

„Hybrid · Paddle-Layout + Apple-Text“ zeigt oben eine kombinierte Vorschau,
darunter beide unveränderten Einzelresultate. Docling wird in diesem Modus
nicht aufgerufen; die produktive Docling-Pipeline bleibt unverändert.

Der Abgleich normalisiert die Koordinaten und ordnet Apple-Text nur dann einem
Paddle-Bereich derselben Seite zu, wenn mindestens 60 Prozent seiner Fläche
innerhalb genau eines Bereichs liegen. Mehrdeutige oder nicht zugeordnete
Texte werden separat ausgegeben. Kein Apple-Beleg wird verworfen oder
mehreren Bereichen gleichzeitig als gesicherter Inhalt zugewiesen.

Tabellenzeilen werden aus vertikaler Nähe, Spalten aus ähnlichen linken
Textkanten gebildet. Diese Heuristik erkennt weder zuverlässig verbundene
Zellen noch mehrzeilige Zellen und trägt ausdrücklich den Hinweis
„keine bestätigten Tabellenzellen“. Sie ersetzt Paddle-Zelltexte nicht heimlich:
die Hybrid-Texte stammen vollständig aus Apple, das Original-Paddle-Ergebnis
bleibt sichtbar. Unterschiedliche Dezimalzahlen innerhalb eines Bereichs
werden als Zahlenabweichung markiert; daraus folgt keine automatische Korrektur.

Die Antwort enthält die Zuordnungen der Original-Beleg-IDs. Dokument-ID,
Dateihash und Generation müssen in beiden Extraktionen übereinstimmen.
Fehlt ein erfolgreiches Verfahren, entsteht kein Hybrid-Ergebnis;
verfügbare Einzelresultate bleiben erhalten. Es gibt keine automatische
Freigabe, Klassifikation oder Übertragung nach Paperless.

## Lokale Einrichtung

Die optionale Abhängigkeit `paddle` ist in `uv.lock` festgehalten:
PaddleOCR 3.4.0, PaddleX 3.4.3 und PaddlePaddle 3.2.2. Installation aus dem Repo:

```sh
uv sync --locked --extra ocr --extra paddle
```

Die Laufzeit lädt keine Gewichte herunter. Nur nach ausdrücklicher Freigabe:

```sh
.venv/bin/python scripts/setup_paddle_models.py \
  --destination /privater/pfad/models/paddleocr-vl --allow-download
```

Das Setup lädt die offiziellen Modelle `PaddlePaddle/PaddleOCR-VL-1.8` und
`PaddlePaddle/PP-DocLayoutV4` mit festgelegten Revisionen. Es schreibt ein
SHA-256-Manifest und ergänzt bestehende Verzeichnisse mit Manifest, ohne vorhandene Modelle zu überschreiben. Es lädt keinen
ausführbaren Python-Modellcode. Gewichte gehören nicht ins Git-Repository.

Standardpfad: `<data_root>/models/paddleocr-vl`. Optional lässt sich der Pfad
über `paddle_artifacts` in der privaten Konfiguration ändern.

## Verarbeitung und Grenzen

- Vollständige PaddleOCR-Pipeline: Layout-Erkennung und anschließende
  Erkennung der Text-/Tabellenbereiche. Derzeit native CPU-Inferenz,
  kein Eingriff in bestehende llama.cpp- oder Hermes-Dienste.
- Seitenweise Rasterung mit 216 dpi, maximal 4096 Pixel an der langen Seite.
- Kopf-/Fußzeilen werden nicht aus Markdown herausgefiltert. Jeder erkannte
  Block erhält Seitenbezug und eigene Beleg-ID; Tabellen-Markup bleibt erhalten.
- Keine automatische Entfernung oder Zusammenziehung von Leerzeichen.
- Temporäre Dateien, OCR-Sperre, konfigurierbares Zeitlimit; Netzwerkzugriffe
  im Unterprozess gesperrt. Keine Cloud und keine automatische Modellinstallation.
- 8192 Ausgabetoken je Modellaufruf; Erreichen des Limits, leere Seiten und
  erkannte Wiederholungsschleifen führen zur Kennzeichnung als unvollständig.
  Die Wiederholungsprüfung erfolgt während der Generierung alle 32 neuen
  Token; ein einzelner Bereich darf höchstens fünf Minuten benötigen.
  Zusätzlich gilt das gewählte Gesamtzeitlimit. Ein Abbruch wird ausdrücklich
  als unvollständig mit seinem Grund angezeigt.
- Ein technisch erfolgreicher Lauf garantiert keine inhaltliche Vollständigkeit.
  Namen, Beträge und Tabellen immer am Original prüfen.
- Schlägt PaddleOCR im Vergleich fehl, bleibt die bereits erstellte
  Ganzseiten-OCR sichtbar. Labordaten werden nicht nach Paperless geschrieben.

## Verifikation am 24.10.2026

Synthetische Tests prüfen Modusauswahl, fehlende Modelle, Seiten-/Generationsbezug,
Erhalt von Abständen und Tabellen-Markup sowie Fehler im Vergleichslauf.

Separater echter Modelltest auf dem lokalen Mac: `tests/fixtures/01-text-de.pdf`
lieferte vier Textblöcke einschließlich `10.00 EUR`. Der abgeschottete
Adapter-Unterprozess benötigte rund 25 Sekunden. Das ist eine Funktionsprobe,
keine Qualitätsabnahme für reale Dokumente oder komplexe Tabellen.

Offizielle Dokumentation:
[PaddleOCR-VL](https://www.paddleocr.ai/main/en/version3.x/pipeline_usage/PaddleOCR-VL.html),
[Apple Silicon](https://www.paddleocr.ai/main/en/version3.x/pipeline_usage/PaddleOCR-VL-Apple-Silicon.html).
Aktuelle Online-Anleitungen können neuere Versionen beschreiben als die hier
bewusst festgelegte und getestete Laufzeit.

## Separater MLX-Test (12.11.2026)

Die ausdrücklich freigegebene Testumgebung liegt unter `.venv/mlx-lab`.
Ihre Paketversionen stehen in `scripts/mlx-lab-requirements.txt`; die normale
LDI-Umgebung und `uv.lock` wurden für diesen Test nicht verändert.
MLX-VLM 0.3.11 benötigt Transformers 5 und wird deshalb isoliert betrieben.
Die vorhandenen offiziellen PaddleOCR-VL-1.8-Gewichte lassen sich direkt laden;
kein zusätzlicher Modell-Download und keine Konvertierung waren nötig.

Manueller Start aus dem Repository (nur lokale Testverbindung):

```sh
HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 .venv/mlx-lab/bin/python \
  -m uvicorn mlx_vlm.server:app --host 127.0.0.1 --port 18111
```

In einem zweiten Terminal:

```sh
.venv/bin/python scripts/test_paddle_mlx.py
```

Anschließend den Testdienst mit Strg-C beenden. Dieser Dienst ist noch keine
verwaltete Labor-Option und besitzt keine LDI-Authentifizierung; er darf nicht
an eine Netzwerkadresse gebunden oder über einen Proxy veröffentlicht werden.
Die Basisadresse lautet ohne `/v1`, da diese MLX-Version `/chat/completions`
verwendet. Layout-Erkennung läuft weiterhin auf CPU, die Texterkennung auf
Metal (`Device(gpu, 0)`). Bestehende llama.cpp-/Hermes-Dienste bleiben unberührt.

Echter Modelltest mit **synthetischem** `tests/fixtures/01-text-de.pdf`,
216 dpi, 1024 Ausgabetoken maximal pro Bereich, identische Modellgewichte:

| Verfahren | Dauer einschließlich Pipeline-Initialisierung | Ergebnis |
|---|---:|---|
| Paddle CPU | 23,27 s | Vier Textblöcke, einschließlich 10.00 EUR |
| Paddle-Layout + MLX | 6,72 s | Dieselben vier Textblöcke |

Dies ist ein einzelner Funktionsvergleich, kein belastbarer Benchmark und keine
Live-Abnahme schwieriger Rechnungen. Der MLX-Serverstart selbst ist nicht in der
Messung enthalten, das erstmalige Modellladen durch den Server dagegen schon.
Für eine GUI-Integration fehlen noch verwalteter Dienststart, Zugriffsschutz,
Abbruch-/Wiederholungsüberwachung und Qualitätsvergleiche mit schwierigen Belegen.
Die produktive OCR wurde nicht umgestellt. Der temporäre Testdienst wurde beendet.

### Integration ins OCR-Labor

Jetzt verfügbar: „PaddleOCR-VL · MLX / Mac-GPU“ und
„PaddleOCR CPU / MLX vergleichen“. Der Vergleich läuft nacheinander.
Die separate Laufzeit unter `.venv/mlx-lab` wird je MLX-Lauf automatisch
aufgerufen; kein dauerhaft manuell gestarteter Server ist nötig.

Der kurzlebige Dienst bindet ausschließlich Loopback auf einem zufälligen Port,
mit zufälligem Zugangspfad. Er akzeptiert nur eingebettete Bilddaten und nutzt
fest vorgegebene lokale Gewichte. Nach Erfolg, Fehler oder Zeitlimit werden
Dienst und Paddle-Unterprozess beendet. „MLX abbrechen“ beendet die aktive
MLX-Phase; während der CPU-Phase eines Vergleichs ist kein MLX-Lauf aktiv.
Ein einzelner Bereich hat fünf Minuten Zeit, zusätzlich gilt das Gesamtlimit.
Wiederholungsschleifen und ausgeschöpfte Tokenlimits gelten als unvollständig.

Verifikation: 16 synthetische Unit-/API-Tests bestanden; echter verwalteter
Modelllauf mit synthetischem PDF: 8,07 s, vier erwartete Belegstellen.
Manueller Abbruch mit echtem Unterprozess separat geprüft. Keine Qualitätsabnahme
realer Rechnungen; produktive OCR und bestehende Reviewwerte bleiben unverändert.

### MLX-Formularlinien: Schleifenschutz

Die Prüfung erfolgt zusätzlich auf der Folge neu erzeugter Token. Das ist nötig,
weil MLX bei manchen Formularbereichen Unterstriche und Zeilenumbrüche puffert
und bis zum Tokenlimit keinen sichtbaren Text liefert. Bei einer exakten langen
Token-Wiederholung wird abgebrochen. Genau ein weiterer Versuch desselben
Ausschnitts mit 32 Pixel weißem Rand ist erlaubt; keine Inhalte werden ergänzt
oder aus dem Original entfernt. Beide Versuche teilen das Fünf-Minuten-Limit.
Eine erfolgreiche Wiederholung wird als Hinweis im Labor ausgegeben; scheitert
sie, bleibt der Lauf unvollständig. Das Tokenlimit wurde nicht erhöht.

### Diagnose der produktiven Gegenprüfung (15.11.2026)

Ein lokaler Live-Lauf des betroffenen Belegs reproduzierte
`paddle_repetition_loop` nach etwa 19 Sekunden. Ein synthetisches Test-PDF
wurde hingegen in etwa 11 Sekunden vollständig verarbeitet. Ein zusätzlicher
Versuch mit 75 Prozent Bildmaßstab blieb ebenfalls in einer Wiederholungsschleife;
diese experimentelle Änderung wurde nicht übernommen. Mehr Timeout ist für
diesen Fehler keine Lösung.

Die produktive Gegenprüfung erhält nun bekannte, feste Paddle-Fehlercodes statt
nur der Klasse `NeedsReview`. Unbekannte Fehlermeldungen und Dokumentinhalte
werden weiterhin nicht ausgegeben. Die Dokumentprüfung erläutert bekannte
Ursachen; Apple-Quellen und manuelle Reviewwerte bleiben erhalten. Bereits
abgeschlossene Läufe werden nicht nachträglich verändert. Synthetische
Schutztests sind keine Qualitätsabnahme des Modells.

## Docker Desktop mit Mac-Dienst

Das Labor fragt den authentifizierten Mac-Dienst über `GET /lab-capabilities`
nach Granite-Docling und PaddleOCR-VL auf der CPU. Im Container installierte
Verfahren haben Vorrang. Fehlen sie, nutzt das Labor die vorhandenen
Modelle des Macs. Beide Dienste müssen dafür die Laborerweiterung unterstützen.
Die gewählte Paddle-Version muss zum Modellordner auf dem Mac passen.

Die Vergleiche laufen nacheinander. Hybrid kombiniert Paddle CPU und Apple Vision
direkt. Für Granite überträgt LDI Auflösung und Wiederholungsstrafe.
Das Zeitlimit je Laborlauf wird für Granite und Paddle CPU an den Mac übermittelt.
Die produktive OCR-Auswahl bleibt unverändert. Wie bei anderen Mac-Aufträgen
bleiben die Ergebnisse im privaten Auftragsverzeichnis des Dienstes gespeichert.
