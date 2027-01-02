# Öffentlichen Release vorbereiten

Die private Betriebsinstallation und ihre Git-Historie werden nicht veröffentlicht.
Der Export ist ein separater Quellstand mit neuer öffentlicher Historie.
Das öffentliche Repository wird ausschließlich aus dem bereinigten Export
befüllt; die private Git-Historie wird nicht übertragen.

## Fortschreibung nach der ersten Alpha

Der laufende Entwicklungs- und Veröffentlichungsweg steht im
[Entwicklungsplan](entwicklungsplan.md). GitHub und die nativen AMD64-/ARM64-Builds
sind für v0.1.0-alpha.1 eingerichtet und erfolgreich gelaufen. Die folgende
Checkliste enthält auch weiterhin offene standortabhängige Abnahmen.

## Reproduzierbarer Export

Aus dem lokalen Arbeitsbaum mit Repo-.venv:

```sh
.venv/bin/python scripts/export_public.py \
  --destination /NEUER/ORDNER/ldi-public \
  --private-config /PRIVATER/PFAD/server.yaml
```

Das Ziel darf noch nicht existieren. Der Export enthält nur erlaubte
Quellverzeichnisse und Rootdateien aus dem Git-Inventar einschließlich nicht
ignorierter neuer Dateien. Betriebsberichte, .git, private Konfiguration,
Modelle, Datenbanken und Laufzeitverzeichnisse werden ausgeschlossen.
Symlinks und unbekannte Binärdateien werden abgewiesen.

Die Prüfung sucht nach persönlichen Mac-Pfaden, privaten Schlüsseln, bestimmten
Provider-Tokenmustern und URLs mit Zugangsdaten. Zusätzlich werden konfigurierte
Secrets lokal abgeglichen, ohne Werte auszugeben. PDF-Fixtures werden bytegenau
gegen einen neu ausgeführten synthetischen Generator geprüft.
EXPORT-MANIFEST.json enthält SHA-256-Prüfsummen des exportierten Inhalts.

Das ersetzt keine umfassende Sicherheitsprüfung: unbekannte frühere Secrets,
personenbezogene Freitexte und Schwachstellen können von Mustern unentdeckt bleiben.
Der Export enthält keine alte Historie; diese muss deswegen nicht bereinigt oder
in der laufenden Installation verändert werden.

## Prüfpunkte für den Betrieb und weitere Releases

- Den konkreten Export nochmals manuell prüfen, öffentliche Autorenidentität festlegen.
- Den Image-Build und Start auf Linux/AMD64 separat abnehmen (ARM64 allein genügt nicht).
- Integrationstest mit tatsächlichem Proxy, Mac-OCR, Modellserver und Paperless durchführen.
- Backup und Restore in einer getrennten Installation prüfen.
- Abhängigkeiten und Image mit einem geeigneten Schwachstellen-/Lizenzscanner prüfen.
- Release als Testversion kennzeichnen und bekannte Einschränkungen nennen.

Das Basisimage ist noch groß: transitive PyTorch/CUDA-Pakete werden über die
bestehende Lockdatei installiert. Ein schlankes, separat geprüftes CPU-Profil
ist eine weitere Verbesserung, kein bereits erfülltes Merkmal.

Die MIT-Lizenz gilt für eigenen Code. Die GPLv3-Paperless-Templates und sonstige
Fremdlizenzen bleiben ausdrücklich gekennzeichnet; Modellgewichte sind nicht
Bestandteil des Exports. Die Oberfläche ist für ein vertrautes Betreiberkonto
ausgelegt. Mehrbenutzer-SSO und ein vollständiger browserbasierter
Einrichtungsassistent sind noch nicht enthalten.

## Wiederholbarer Ablauf ab Alpha 2

1. Paketversion in pyproject.toml, uv.lock und src/ldi/__init__.py abgleichen. In config/previous-release.txt den letzten verfügbaren Image-Tag eintragen und docs/releases/TAG.md anlegen.
2. Bereinigten Export wie oben erstellen. Änderungen gegen den sauberen öffentlichen Checkout unter dist/ldi-github-public prüfen. Nur die geprüften Dateien einschließlich EXPORT-MANIFEST.json übernehmen. Im öffentlichen Checkout lokal committen und mit dem Python der Repo-.venv scripts/verify_release.py TAG ausführen.
3. Das Image aus dem Export bauen. Docling-Modelle einmalig mit `scripts/fetch_docling_models.py --destination ORDNER --allow-download` laden (rund 385 MB, feste Revisionen mit Prüfsummen) und den absoluten Pfad als LDI_DOCLING_MODELS setzen. scripts/container_smoke.py mit LDI_TEST_IMAGE aufrufen, danach zusätzlich LDI_UPGRADE_FROM auf das alte Registry-Image setzen und erneut ausführen.
   Der Test schickt einen synthetischen Scan durch Inbox, Docling mit Tesseract, Feldauswertung, Freigabe, Index und Befragung. Chat und Embeddings beantwortet scripts/container_models.py, ein nachgebildeter Server. Ohne Modelle bricht er ab. Er ersetzt keine Live-Abnahme mit echten Modellservern.
4. Nach ausdrücklicher Freigabe aus dem privaten Arbeitsbaum je Schritt `.venv/bin/python scripts/release_action.py TAG AKTION` aufrufen. Erst `main`, nach grüner CI `tag`, nach beiden erfolgreichen Architekturtests und anonymer Manifestprüfung `release`. TAG jeweils durch die konkrete Version mit v-Präfix ersetzen.
5. Die lokalen Auftragsdateien unter dist bleiben erhalten. Bei unklarem Ausgang die Remote-Referenzen bzw. den Release prüfen. Keinen Auftrag blind wiederholen. Die Tag-Aktion löst die versionierten GitHub-Image-Builds aus.

## Mac-OCR-Paket

Bei Änderungen die ganzzahlige BUILD-Nummer in scripts/mac_ocr/manage.py erhöhen.
Aus dem geprüften Export vor der Freigabe mit
`.venv/bin/python scripts/build_mac_ocr.py EXPORTORDNER dist`
das ZIP erzeugen. Einen leeren Testordner und eine synthetische PDF für die Abnahme nutzen.
Das Paket unter seinem unveränderten Dateinamen als neues Asset der passenden GitHub-Version
bereitstellen. Den Auftrag vor dem Upload lokal protokollieren und den von GitHub gemeldeten
SHA-256-Wert sowie den anonymen Download prüfen. Bestehende Assets nicht überschreiben.
Der Updater erkennt höhere Buildnummern auch bei Vorabversionen.
