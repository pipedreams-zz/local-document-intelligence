# Datenschutz und Berechtigungen

Keine Cloud-Fallbacks. Dokumente, OCR und Modelle bleiben auf den explizit
konfigurierten Diensten. Fremde HTTP-Endpunkte sind standardmäßig gesperrt;
Freigabe braucht HTTPS und eine exakte Origin-Allowlist. localhost/Loopback sind
zugelassen. PostgreSQL-Verbindungen werden über den DSN separat administriert;
bei externem PostgreSQL `sslmode=verify-full` und geprüfte CA verwenden.

| Rolle | Erlaubnis |
|---|---|
| read / Hermes | Suche, Frage, Quellen, Original und Status innerhalb erlaubter Domänen |
| review | zusätzlich Review lesen/ändern, Annahme/Korrektur/Ablehnung mit Revision |
| operator | zusätzlich Pause/Resume, Inbox-Abgleich, Retry/Reprocessing, Metriken |

Hermes erhält ausschließlich eine **read**-Clientdatei. Der Wrapper bietet vier feste
Aktionen und liest JSON-stdin. Keine Shellinterpolation, kein `shell=True`, keine
beliebigen Pfade/URLs/SQL. Hermes-Modellsettings wurden nicht gelesen oder verändert.
Der Skill begrenzt nicht grundsätzlich andere bereits vorhandene Hermes-Shellrechte.

Jeder Dokumentzugriff, auch Loopback, braucht Token und Domänenrecht. Zugriff auf eine
fremde/nicht vorhandene ID liefert dieselbe generische Antwort. Retrieval filtert vor
der Suche; Ask prüft nach Inferenz nochmals Aktivität, Generation und Freigabe.
Unreviewte Inhalte erscheinen nur bei expliziter Suchoption mit sichtbarem Status.
Modelltext kann keine Domänenrechte, Adminaktionen oder neue Taxonomie-IDs erzeugen.

Alle Modellfelder müssen gültige Quellen-IDs tragen. Das beweist technische Herkunft,
nicht die Wahrheit einer Modellbehauptung. Freigabe bleibt menschlich. Reprocessing
behält bestätigte Fachwerte und historische Referenzen, setzt neue Inhalte auf Review.
Prompt-Injection-Daten werden ausschließlich als Daten an das Modell übergeben;
LDI bietet dem Modell keine Tools, Shell oder dynamischen SQL-Zugang an.

Konfiguration/Secrets außerhalb Git, Verzeichnisse 700, Dateien 600. Produktive Daten
und Backups sind vertraulich; Betrieb auf verschlüsseltem Datenträger und mit einem
separaten OS-Benutzer ist empfehlenswert. Keine eigene At-rest-Verschlüsselung behauptet.
Logs enthalten IDs, Laufzeiten und Fehlerklassen; keine Dokumenttexte/Providerantworten.
Test-Fixtures/Probeantworten im Repo sind ausschließlich synthetisch.

Rate-Limit gilt pro Actor/API-Prozess; ein API-Prozess ist die unterstützte lokale
Startkonfiguration. Requestbodies maximal 64 KiB, Suchfragen 1000 Zeichen, Pagination
maximal 100 Treffer. PDF-Intake erfolgt aus der konfigurierten Inbox und über den
angemeldeten Upload der Administration. Für beide gelten dieselben Prüfungen; der Upload
ist auf `max_bytes` begrenzt. Es gibt keinen beliebigen Serverpfad-/URL-Import und keinen
öffentlichen Upload-Endpunkt.

Dokumentlöschung ist kein Reindex-Nebeneffekt. Retention ist ein expliziter Operator-
Ablauf: Rechte/aktive Dokumente sperren, Archiv-Löschung separat freigeben, Artefakte
und Backups nach Aufbewahrungsfrist behandeln. Diese Version enthält bewusst keinen
automatischen Löschworkflow.
