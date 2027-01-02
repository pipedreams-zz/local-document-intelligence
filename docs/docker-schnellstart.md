# Docker-Ersteinrichtung ohne Python auf dem Host

Für eine neue Portainer-Installation ist der [automatisch einrichtende Stack](portainer-einfach.md) noch einfacher. Der folgende Weg bleibt für explizite Hostverzeichnisse verfügbar.

Voraussetzungen: Docker mit Compose v2, beschreibbarer privater Datenordner,
bestehender HTTPS-Modellserver. Für LAN-Zugriff ein Reverse-Proxy mit passendem
HTTPS-Zertifikat; die mitgelieferte Portainer-Variante setzt das Netzwerk `proxy`
und den Traefik-EntryPoint `web` voraus. Andere Proxy-Topologien müssen angepasst werden.

Alternativ zu einem freigegebenen [Registry-Image](github-portainer.md) kann
aus dem geprüften Quellstand gebaut werden:

```sh
docker build -f infra/portable/Dockerfile -t ldi-portable:local .
mkdir -p "$HOME/ldi-portable"
chmod 700 "$HOME/ldi-portable"
cp infra/portable/.env.example "$HOME/ldi-portable/stack.env"
chmod 600 "$HOME/ldi-portable/stack.env"
```

In `stack.env` die Werte anpassen: `LDI_PARENT` ist der eben erstellte absolute
Ordner; `LDI_HOME` derselbe Ordner mit `/installation` am Ende.
UID/GID müssen zum Besitzer passen (`id -u`, `id -g`).
Modellname, HTTPS-Adressen und Browserhostname setzen. Keine Beispieldomains übernehmen.

Einmalige Einrichtung, vollständig ohne Netzwerkzugang:

```sh
docker compose --env-file "$HOME/ldi-portable/stack.env" \
  -f infra/portable/compose.setup.yaml run --rm setup
```

Der Container erzeugt die privaten Ordner und zufällige Zugangstokens. Ein
bestehender Installationsordner wird nicht überschrieben. Python/uv auf dem Host
sind dafür nicht erforderlich. Die Konfiguration liegt unter
`LDI_HOME/config/server.yaml`, Dokumente und Datenbank außerhalb des Quellcodes.

## Modelle und Dienste

Passende Docling-Gewichte einschließlich Manifest nach
`LDI_HOME/models/docling` bereitstellen; keine automatischen Downloads.
Einen passenden Ordner erzeugt der Abschnitt „Ohne Internetzugang“ der
[Portainer-Anleitung](portainer-einfach.md).
Das Basisimage enthält Tesseract mit deutschen und englischen Sprachdaten.
Modellgewichte werden nicht ins Image eingebaut.

Paperless und gegebenenfalls Embeddings in der privaten Konfiguration einrichten.
Apple OCR kann später über `apple_ocr_url`, Token und CA eingebunden werden:
[Anleitung](portainer-traefik-apple-ocr.md). Der Mac-Dienst läuft nativ auf macOS.

## Start hinter dem vorhandenen Traefik

```sh
docker compose --env-file "$HOME/ldi-portable/stack.env" \
  -f infra/portable/portainer-stack.yml up -d
docker compose --env-file "$HOME/ldi-portable/stack.env" \
  -f infra/portable/portainer-stack.yml exec ldi \
  python -m ldi.container_runtime --setup-token
```

Alternativ dieselbe Stackdatei und Variablen in Portainer verwenden.
`https://DEIN_HOST/login#setup=DEIN_CODE` öffnen, eigenes Passwort setzen.
Den einmaligen Einrichtungscode vertraulich behandeln. Die Einrichtung im Container
ersetzt noch keinen vollständigen Konfigurationsassistenten im Browser.

## Prüfen und aktualisieren

1. Mit synthetischer PDF starten und alle Verarbeitungsschritte prüfen.
2. Paperless-Verknüpfung und Rechte, danach belegte Fragen testen.
3. Backup erstellen und Wiederherstellung separat prüfen.
4. Vor Updates sichern, Warteschlange abarbeiten lassen, dann pausieren.
5. Ein bewusst gewähltes neues Image bauen/bereitstellen und Stack neu erstellen.
   Keine unbeaufsichtigten Updates; Datenbankmigrationen können einen einfachen
   Image-Rollback verhindern. Im Fehlerfall das zugehörige Backup verwenden.

Das lokale Desktop-Stack-Backup ist im Container nicht verfügbar. Die
[Datenordner- und Paperless-Sicherung](docker-installation.md) bleibt erforderlich.
