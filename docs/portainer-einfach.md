# Einfacher Portainer-Stack

Diese Variante richtet eine **neue** Installation automatisch in einem benannten
Docker-Volume ein. Keine Host-Verzeichnisse, kein Python auf dem Host, kein
separater Setup-Container. Sie ist für Portainer auf Docker Standalone gedacht,
nicht für einen Swarm-Cluster.

## Voraussetzung: Image auf dem richtigen Host

Das Image muss auf dem Zielhost vorhanden sein oder aus der freigegebenen
[GitHub Container Registry](github-portainer.md) kommen. Ein noch laufender
Build oder ein vorhandener Git-Tag allein genügt nicht.
Ein lokal gebautes Image ist nicht automatisch auf dem Zielhost verfügbar.
ARM64 und AMD64 sind getrennte Zielarchitekturen.

Für einen lokalen Test aus dem Quellpaket:
```sh
docker build -f infra/portable/Dockerfile -t ldi-portable:portainer .
```

Das ist vorerst der einmalige vorbereitende Schritt. Mit einem späteren
versionierten Registry-Image entfällt der lokale Build beim Endnutzer.

## 1. Stack in Portainer anlegen

**Stacks → Add stack → Web editor**, Name beispielsweise `ldi`.
Inhalt von `infra/portable/portainer-easy.yml` einfügen.

Unter **Environment variables** setzen:

| Variable | Wert |
|---|---|
| `LDI_IMAGE` | Vorhandenes Image, z. B. `ldi-portable:portainer`; später Registry-Tag |
| `LDI_HOST` | Eigener Browserhostname ohne https:// |
| `LDI_CHAT_BASE` | HTTPS-Adresse des vorhandenen Modellservers, mit /v1 |
| `LDI_CHAT_MODEL` | Exakte Modell-ID dieses Servers |

Optional:
- `LDI_CHAT_TOKEN`: falls der Modellserver Authentifizierung verlangt.
- `LDI_PROXY_NETWORK`: bestehendes Proxy-Netzwerk; Standard `proxy`.
- `LDI_PAPERLESS_BASE` und `LDI_PAPERLESS_TOKEN`: HTTPS-Ursprung und Dienstkonto-Token.
- `LDI_APPLE_OCR_URL` und `LDI_APPLE_OCR_TOKEN`: HTTPS-Adresse und vorhandenes
  gemeinsames Token des Mac-Dienstes. Damit wird Apple Vision direkt gewählt.
- `LDI_INBOX`: absoluter Ordner auf dem Docker-Host als Inbox, siehe
  [PDFs ablegen](#pdfs-ablegen). Ohne Eintrag liegt die Inbox im Docker-Volume.

Adresse und Token eines optionalen Dienstes jeweils gemeinsam setzen.
Geheimnisse gehören nur in die private Portainer-Konfiguration, nie in Git.
Bei interner Zertifizierungsstelle muss deren CA zusätzlich bereitgestellt
werden; Zertifikatprüfung wird nicht abgeschaltet.

Quelle für den Portainer-Ablauf:
[Stacks über Web editor und Umgebungsvariablen](https://docs.portainer.io/user/docker/stacks/add).

## 2. Deploy the stack

Das Volume wird von Docker angelegt. Die Anwendung läuft mit UID/GID 1000,
ohne Root-Rechte, mit schreibgeschütztem Root-Dateisystem. Alle privaten Daten
liegen unter `/state/installation` im Volume `<Stackname>_ldi_state`.

Die Proxy-Variante entspricht der vorhandenen Topologie:
Browser → HTTPS/HAProxy → Traefik-EntryPoint `web` → LDI:8080.
DNS, Zertifikat und die vorgelagerte Proxy-Zuordnung müssen vorhanden sein.
Für Traefik mit eigener TLS-Terminierung sind die Router-Labels anzupassen.
Es werden keine Hostports und kein Docker-Socket freigegeben.

## 3. Passwort setzen

In Portainer beim LDI-Container **Console** öffnen und ausführen:
```sh
python -m ldi.container_runtime --setup-token
```

Den angezeigten einmaligen Code verwenden:
`https://DEIN_HOST/login#setup=DEIN_CODE`.
Eigenes Passwort setzen. Danach normal über dieselbe Adresse anmelden.
Der Code erscheint bewusst nicht automatisch in Containerlogs.

## 4. Erkennung prüfen

Ohne Mac-Dienst verwendet die neue Installation Docling/Tesseract. Dafür fehlen
anfangs noch die Docling-Modelle. Die Administration weist unter **OCR-Pipeline**
darauf hin. Es gibt keine automatischen Modell-Downloads.

In Portainer die Konsole des Containers öffnen (`/bin/sh`, Benutzer leer lassen) und
Quelle, Größe und Lizenz anzeigen lassen:

```sh
ldi docling-models
```

Mit Zustimmung laden (rund 385 MB von Hugging Face, feste Revisionen):

```sh
ldi docling-models --allow-download
```

Bricht der Download ab, denselben Befehl erneut ausführen. Erst wenn alle Prüfsummen
stimmen, gilt der Ordner als eingerichtet. Ein Neustart ist nicht nötig. Vorher
gescheiterte Dokumente in der Administration mit „Neu erkennen“ erneut starten.

### Ohne Internetzugang

Auf einem Rechner mit Internet und Docker die Modelle in einen leeren Ordner laden.
Der Ordner muss für UID 1000 beschreibbar sein:

```sh
docker run --rm -v "$PWD/docling:/models" --entrypoint python LDI_IMAGE \
  -c "from pathlib import Path; from ldi.docling_models import install; install(Path('/models'))"
```

Den Ordner auf den Docker-Host übertragen und in das Volume des Stacks übernehmen:

```sh
docker run --rm --network none -v STACKNAME_ldi_state:/state -v "$PWD/docling:/import:ro" \
  -e LDI_CONFIG=/state/installation/config/server.yaml LDI_IMAGE \
  ldi docling-models --source /import
```

`LDI_IMAGE` und `STACKNAME` durch das verwendete Image und den Stacknamen ersetzen.

Mit konfiguriertem Apple-Dienst läuft die OCR auf dem Mac; lokale Docling-Gewichte
im Linux-Container sind für Apple Vision direkt nicht nötig.
Die lokale Verfügbarkeitsanzeige ersetzt keinen Verbindungstest zum Mac.

Unter **Administration → OCR-Pipeline** Verfügbarkeit prüfen und zunächst eine
synthetische PDF testen. Paperless-Rechte und LLM-Antworten getrennt prüfen.

## PDFs ablegen

Der einfachste Weg ist **Administration → Inbox → Hochladen**, auch mit mehreren PDFs.
Dort stehen auch der Ordner, seine Rechte, der letzte Durchlauf und nicht übernommene
Dateien mit Grund.

LDI durchsucht außerdem den Inbox-Ordner samt Unterordnern. Ohne weitere Einstellung
liegt er im Docker-Volume unter `/state/installation/inbox`.

Übernommene Dateien verschiebt LDI nach `ingested` innerhalb der Inbox. Das bedeutet:
Original gesichert und Auftrag angelegt, nicht erkannt oder freigegeben. Der Ordner wird
nicht erneut durchsucht und nicht automatisch geleert. Abgewiesene Dateien bleiben liegen.

### Eigener Ordner oder Netzwerkfreigabe

1. Ordner auf dem Docker-Host anlegen, bevor der Stack startet. UID 1000 braucht Lese- und
   Schreibrechte, auch für die Dateien darin. Legt Docker den Ordner selbst an, gehört er
   root, und die Administration meldet fehlende Rechte.

   ```sh
   sudo install -d -o 1000 -g 1000 -m 770 /srv/ldi-inbox
   ```

2. `LDI_INBOX=/srv/ldi-inbox` in den Stackvariablen setzen und den Stack neu bereitstellen.
   Bestehende Stacks brauchen dafür die aktuelle `portainer-easy.yml`.

Dateien in der bisherigen Inbox bleiben im Volume. Sie erscheinen wieder, wenn die
Variable entfernt wird. Eine Sicherung des Volumes enthält den eigenen Ordner nicht.

Eine Netzwerkfreigabe zuerst auf dem Docker-Host einbinden, dann den Einhängepunkt als
`LDI_INBOX` setzen. Beispiel für `/etc/fstab` mit SMB, Zugangsdaten in einer nur für root
lesbaren Datei:

```text
//SERVER/FREIGABE /srv/ldi-inbox cifs credentials=/root/ldi-smb,vers=3.0,uid=1000,gid=1000,file_mode=0660,dir_mode=0770,_netdev 0 0
```

- **SMB:** `uid` und `gid` bestimmen die Rechte im Container. Die Voreinstellung
  `serverino` beibehalten, weil LDI Dateien daran wiedererkennt.
- **NFS:** Der Server entscheidet über die Rechte. UID 1000 muss dort schreiben dürfen.
- **Neue Dateien** auf Freigaben lösen kein Ereignis aus. LDI findet sie beim nächsten
  Durchlauf, in der Regel nach höchstens 30 Sekunden.
- **Hardlinks** sind nicht nötig. Fehlen sie, benennt LDI die Datei um, ohne vorhandene
  Dateien zu überschreiben.
- **Nach einem Ausfall der Freigabe** den Stack neu starten, falls die Administration den
  Ordner weiter als nicht erreichbar meldet. Ist die Freigabe beim Start nicht eingebunden,
  sieht LDI nur den leeren lokalen Ordner.

## Updates und Daten

Der Stackname und das Volume müssen bei Updates erhalten bleiben. Ein neues
Image starten; bestehende Konfiguration wird nicht überschrieben, Tokens und
Passwort werden nicht neu erzeugt. Initialisierungsvariablen werden nur beim
ersten Start übernommen. Änderungen an bestehenden Dienstadressen erfolgen
vorerst gezielt in der privaten Konfiguration mit anschließendem Neustart.
Ein abweichender Browserhostname wird beim Start abgewiesen, statt heimlich
die gespeicherte Anmeldungskonfiguration zu ändern.

Vor Updates sichern und laufende Arbeit beenden. Das Volume enthält auch
Zugangsdaten und benötigt ein geschütztes, vorzugsweise verschlüsseltes Backup.
Paperless braucht zusätzlich seine eigene Sicherung. Die bisherige
Desktop-Stack-Sicherung ersetzt keine Sicherung dieses Docker-Volumes.
Volumes beim Entfernen/Neuanlegen eines Stacks nicht löschen.

Der ältere `portainer-stack.yml` mit expliziten Hostverzeichnissen bleibt
verfügbar. Nicht einfach zwischen beiden Dateien wechseln: Ein neues Volume
ist keine Migration bestehender Daten. Bestehende Installationen bleiben auf
ihrer bisherigen Variante, bis eine gezielte Datenübernahme geprüft wurde.
