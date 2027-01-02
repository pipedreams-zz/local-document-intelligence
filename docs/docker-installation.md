# Testinstallation mit Docker

Für den regulären Browserzugriff ohne SSH-Tunnel siehe
[Portainer, HTTPS-Anmeldung und Apple OCR](portainer-traefik-apple-ocr.md).
Die unten beschriebene Loopback-/SSH-Variante bleibt als lokale Testoption erhalten.

## Umfang und Voraussetzungen

Dieses Paket betreibt LDI einschließlich Administration, Worker, Inbox-Scanner,
Dokumentprüfung, Taxonomie und OCR-Labor in einem eigenen Container. SQLite liegt
persistent im privaten Datenordner. Das ist die Startkonfiguration für **eine**
Instanz, kein Cluster. Paperless und der OpenAI-kompatible Modellserver werden
separat betrieben; das Paket installiert oder verändert sie nicht.

Voraussetzungen: Linux-VM mit Docker Engine und Compose v2. Die
[Container-Ersteinrichtung](docker-schnellstart.md) benötigt kein Python auf dem Host.
Der unten dokumentierte alternative Entwicklerweg nutzt Python 3.12 und uv. Für einen ersten CPU-Test mindestens 4 vCPU,
8 GB RAM und großzügig freien Plattenplatz für Images und Dokumente vorsehen;
die benötigte Kapazität hängt vom Dokumentbestand ab. Keine GPU erforderlich.

OCR: Docling 2.159.2 mit Tesseract CLI (Deutsch/Englisch) und Tabellenmodell.
Apple Vision funktioniert nur auf macOS, auch wenn der LLM auf einem Mac läuft.
Die OCR-Qualität muss an repräsentativen Testdokumenten neu beurteilt werden. Bestehende
Mac-Konfigurationen behalten standardmäßig Apple Vision.

## 1. Private Verzeichnisse erzeugen

Im Quellcodeordner:

```sh
uv venv --python python3.12 .venv
uv sync --locked
.venv/bin/python scripts/init_portable.py \
  --destination "$HOME/ldi-portable" \
  --chat-base https://models.example.test/v1 \
  --chat-model EXACT_EXISTING_MODEL_ID
export LDI_HOME="$HOME/ldi-portable"
export LDI_UID="$(id -u)"
export LDI_GID="$(id -g)"
```

Beispieladresse und Modell-ID durch den bereits vorhandenen Server ersetzen.
Das Skript erzeugt zufällige API-Tokens, überschreibt nichts und lädt nichts
herunter. `config/server.yaml` bleibt privat und hat Dateimodus 600. Den
Datenordner nicht in Git übernehmen. Die drei Exportvariablen auch in späteren
Terminals setzen; Compose benötigt sie für alle Betriebsbefehle.

Der externe Modellserver muss unter einem HTTPS-Endpunkt mit gültigem Zertifikat
liegen, z.B. hinter dem bestehenden Reverse-Proxy. LDI prüft TLS und verlangt
den Ursprung in `remote_allowlist`. Kein Abschalten dieser Prüfung. Ein
bestehender HTTP-llama.cpp-Server muss nicht umkonfiguriert werden: TLS kann davor
terminiert werden. Bei interner CA das CA-Zertifikat zusätzlich readonly einbinden
und `SSL_CERT_FILE` in Compose setzen. Falls nötig `chat_token` in der privaten
Konfiguration ergänzen. Port, DNS, Zertifikat, Authentifizierung und genaue Modell-ID
sind installationsabhängig und müssen in der Zielumgebung geprüft werden.

## 2. Vorhandene Modelle bereitstellen

Den vollständigen vorhandenen Docling-Layout-/TableFormer-Modellordner nach
`$LDI_HOME/models/docling/` kopieren, einschließlich Verzeichnisstruktur und
`ldi-model-manifest.json`. Keine echten Dokumente oder Konfigurationen aus der
Mac-Installation mitkopieren. Die Modellablage wird readonly eingebunden.
Beim Build und Start werden **keine Modellgewichte heruntergeladen**.
Ohne bereitgestellte Modelle kann die Oberfläche starten, OCR jedoch nicht.
Einen passenden Ordner erzeugt der Abschnitt „Ohne Internetzugang“ der
[Portainer-Anleitung](portainer-einfach.md).

Tesseract und die deutschen/englischen Sprachdaten sind Systempakete im Image.
Granite ist optional und nicht Bestandteil dieses Basispakets. Für semantische
Suche einen vorhandenen HTTPS-Embedding-Endpunkt mit `embedding_base`,
`embedding_model` und Allowlist konfigurieren. Ohne Embedding-Modell ist nur die
Wortsuche verfügbar; ein Chatmodell ersetzt kein Embedding-Modell.

## 3. Bauen und starten

```sh
docker compose -f infra/portable/compose.yaml build
docker compose -f infra/portable/compose.yaml up -d
docker compose -f infra/portable/compose.yaml ps
docker compose -f infra/portable/compose.yaml logs --tail=80 ldi
```

Der Build lädt Softwarepakete, keine Modelle. Die Python-Versionen kommen aus
`uv.lock`; die macOS-spezifischen Apple-OCR-Pakete werden auf Linux ausgelassen.
Beim Start laufen die Datenbankmigrationen. Ein zweiter Starter auf denselben
Daten wird durch eine Sperre verhindert. Prozesse laufen ohne Root-Rechte,
das Image-Dateisystem ist readonly. Kein Docker-Socket wird eingebunden.

## 4. Browserzugang und Passwort

Ports sind ausschließlich an die Loopback-Adresse der VM gebunden. Auf dem
Arbeitsplatz einen SSH-Tunnel öffnen:

```sh
ssh -N -L 8091:127.0.0.1:8091 -L 8092:127.0.0.1:8092 \
  -L 8093:127.0.0.1:8093 USER@LDI_HOST
```

Läuft auf diesem Arbeitsplatz bereits LDI auf denselben Ports, separate
Tunnelports wählen (z.B. 18091–18093). Die bestehenden Navigationslinks nutzen
8091–8093; bei abweichenden Tunnelports die drei Zielseiten direkt öffnen.
Die Ports nicht einfach auf `0.0.0.0` veröffentlichen: Host-/Origin-Prüfung und
Anmeldeverfahren sind hier bewusst für localhost plus SSH ausgelegt.

- Dokumentprüfung: http://127.0.0.1:8092/
- Administration: http://127.0.0.1:8093/
- OCR-Labor: http://127.0.0.1:8091/

Den einmaligen Einrichtungscode **nur im privaten Terminal** anzeigen:

```sh
docker compose -f infra/portable/compose.yaml exec ldi \
  python -m ldi.container_runtime --setup-token
```

Den Code im Browser als Fragment einsetzen:
`http://127.0.0.1:8092/login#setup=DEIN_EINRICHTUNGSCODE`.
Dort ein Passwort (mindestens 12 Zeichen) festlegen.
Code und API-Tokens nicht teilen oder in Screenshots aufnehmen. Nach Einrichtung
wird kein neuer Code erzeugt. Browser-Anmeldung und API-Bearer-Tokens bleiben
getrennt. Hermes kann über den SSH-Tunnel die Leseschnittstelle auf Port 8092
mit dem `read`-Token verwenden; siehe `docs/hermes-setup.md`.

## 5. Paperless und Abnahme

In der privaten `config/server.yaml` `paperless_base` auf die erreichbare
HTTPS-Basis setzen, deren Ursprung in `remote_allowlist` aufnehmen, den
LDI-Diensttoken als `paperless_token` hinterlegen und `paperless_enabled: true`
setzen. Das LDI-Dienstkonto benötigt passende Dokument- und Katalogrechte.
`paperless_catalogue_view_users` gegebenenfalls mit bewusst gewählten Benutzer-IDs
belegen. Keine persönlichen IDs aus einer anderen Installation übernehmen.
Die Paperless-URL muss auch im Arbeitsplatzbrowser erreichbar sein, damit
Quellenlinks funktionieren. Nach Konfigurationsänderungen Container neu starten.

Für die Erstabnahme ausschließlich synthetische PDFs aus `tests/fixtures`
verwenden. Erwartete Kette:

1. PDF nach `$LDI_HOME/inbox/` kopieren.
   Alternativ unter Administration → Inbox hochladen.
2. Nach dauerhafter Übernahme liegt die Datei unter `inbox/ingested/`.
3. OCR-Text, Tabellen und Vorschläge in der Dokumentprüfung prüfen.
4. Metadaten freigeben und den Outbox-/Paperless-Status prüfen.
5. Titel, Korrespondent, Typ, Tags und benutzerdefinierte Felder in Paperless prüfen.
6. Eine belegbare Frage stellen; Quelltext, Dokument und Direktlink vergleichen.

`ingested` bedeutet Übernahme, nicht abgeschlossene OCR oder Freigabe. Eine
unbestätigte oder fehlgeschlagene Remote-Übertragung wird nicht blind wiederholt.
Modellserver und Paperless müssen bei dieser Live-Abnahme wirklich vorhanden sein;
Unit-Tests ersetzen diese Prüfung nicht.

## 6. Betrieb und Sicherung

Unter Docker startet LDI über den Container. Worker-Neustart
in der Administration bleibt möglich. Die bisherige **Stack-Backup-Schaltfläche**
setzt den Mac-/Host-Starter voraus und ist in diesem Container nicht verfügbar.
Keine Docker-Hostrechte dafür an den Container vergeben.

Für eine konsistente erste Offline-Sicherung:

```sh
docker compose -f infra/portable/compose.yaml stop
# Erst fortfahren, wenn der Container vollständig beendet ist:
docker compose -f infra/portable/compose.yaml ps -a
# LDI_HOME vollständig mit dem eigenen verschlüsselten Backupwerkzeug sichern.
# Enthalten: config, data, inbox; Modelle sichern oder reproduzierbar vorhalten.
docker compose -f infra/portable/compose.yaml up -d
```

Die Konfiguration enthält Secrets, die Datenbank und Inbox enthalten Dokumente.
Unverschlüsselte Kopien daher nicht auf öffentliche Speicherziele legen.
Paperless ist ein separater Dienst und benötigt zusätzlich seine eigene
Datenbank-/Mediensicherung. Restic-Zeitpläne und eine automatische Docker-Gesamtsicherung
sind noch kein Bestandteil dieses Pakets.

Wiederherstellung zunächst in ein anderes Verzeichnis bei gestopptem Container:
vollständigen Stand zurückspielen, Besitzrechte auf LDI_UID/LDI_GID und Modus 600
für `config/server.yaml` prüfen, `LDI_HOME` umstellen, dann starten und Dokumente,
Quellen, Taxonomie und Outbox kontrollieren. Niemals zwei Instanzen gleichzeitig
auf dieselbe SQLite-Datei oder dieselben Datenordner schreiben lassen.
