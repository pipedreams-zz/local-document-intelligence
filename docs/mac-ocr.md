# LDI Mac OCR für Apple Silicon · Build 2

Für macOS mit Apple Silicon und LDI ab v0.1.0-alpha.4. Für den Download der Software ist Internet erforderlich. Git, Homebrew und ein vorhandenes Python werden nicht benötigt.

1. Das ZIP aus dem offiziellen GitHub-Release entpacken und den gesamten Ordner „LDI Mac OCR“ nach Programme im Benutzerordner verschieben. Nicht als root starten. Das Paket ist nicht notarisiert. Wenn macOS das Öffnen verhindert, Herkunft und SHA-256 auf GitHub prüfen und nur die jeweilige Datei in Systemeinstellungen → Datenschutz & Sicherheit → Dennoch öffnen erlauben.
2. Installieren.command öffnen. Die feste private IPv4-Adresse des Macs eingeben. Im Router per DHCP reservieren. TCP 8094 nur für den Docker-Host im vertrauenswürdigen lokalen Netzwerk zulassen. Keine Portweiterleitung ins Internet. Apple Vision funktioniert ohne separate Modellgewichte.
3. Optional Modelle.command öffnen. Docling für Layout und Tabellen sowie PaddleOCR-VL 1.8 für CPU und MLX werden einzeln abgefragt. Für den Start genügt Apple Vision. Granite benötigt separat bereitgestellte Gewichte im Ordner data/models/granite-docling-258M. Modelle werden beim Update nicht nachgeladen.
4. Über Status.command prüfen, ob der HTTPS-Dienst antwortet. „False“ bedeutet bei optionalen Modellen, dass deren Dateien oder Laufzeiten fehlen.
5. In Portainer den vorhandenen LDI-Container öffnen, Console → /bin/sh → Connect. Keine laufenden OCR-Aufträge unterbrechen. Vorher das Volume sichern. Verbindung.command auf dem Mac starten, den kopierten Befehl in die Containerkonsole einfügen und dort Enter drücken. Sobald die Konsole den Code verlangt, im Mac-Terminal Enter drücken. Den jetzt kopierten privaten Code in die Containerkonsole einfügen und dort Enter drücken. Die Eingabe bleibt unsichtbar. Anschließend auf dem Mac Enter zum Leeren der Zwischenablage drücken. Keine synchronisierten Zwischenablagen oder Zwischenablage-Manager verwenden.
6. Nach erfolgreicher Prüfung den LDI-Container neu starten. Im OCR-Labor „Apple Vision direkt“ testen. Bei späterer MLX-Einrichtung die Kopplung wiederholen. Die Kopplung setzt Apple Vision direkt als Basiskonfiguration. Eine abweichende aktive Profilauswahl in der Administration separat prüfen.

## Betrieb und Aktualisierung

Der Dienst startet bei Benutzeranmeldung über ~/Library/LaunchAgents/de.ldi.office.ocr.plist. Der Mac muss angemeldet und wach bleiben. Dienst, private Konfiguration, gespeicherte OCR-Ergebnisse, Token, Zertifikat und Modelle liegen unter ~/Library/Application Support/LDI Mac OCR. Diesen Ordner vertraulich behandeln. Das lokale Zertifikat gilt 825 Tage. Vor Ablauf oder bei IP-Wechsel sind ein neues Zertifikat und erneute Kopplung nötig.

Aktualisieren.command prüft manuell die offiziellen GitHub-Releases inklusive Vorabversionen auf ein Mac-Paket mit höherer Buildnummer. Die SHA-256 wird gegen die GitHub-Assetangabe geprüft. Bei laufender OCR wird der Wechsel abgelehnt. Während des Updates keine neuen Aufträge starten. Bei fehlerhafter Startprüfung wird der vorherige Dienst erneut gestartet. Ältere Installationsordner bleiben erhalten.

Der Portainer-Assistent benötigt eine beschreibbare LDI_CONFIG im persistenten Volume des einfachen Portainer-Stacks und eine interaktive Konsole. Die erste Konfigurationskopie liegt daneben als server.before-mac.yaml. Bei anderer Bereitstellung vorab Mounts und Schreibrechte prüfen.
