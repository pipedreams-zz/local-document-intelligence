# Dokumente befragen und Taxonomie pflegen

Stand: 19.10.2026. Beide Seiten laufen im bestehenden Review-Dienst auf Port 8092:
`/ask` und `/taxonomy`. Einstieg über die Navigation der Dokumentprüfung, die über
„LDI starten“ geöffnet wird. Die lokale Sitzung bleibt im sessionStorage desselben
Tabs. Keine Tokens in Seitenquellen, Links oder Protokollen. Hell/Dunkel wird vom
gemeinsamen LDI-Design übernommen.

## Dokumente befragen

Die Fragefunktion liest standardmäßig nur aktive, freigegebene Dokumente aus den
Zugriffsbereichen des angemeldeten Kontos. Optional lassen sich ein Dokument und
der Zeitraum des Dokumentdatums eingrenzen. Die Auswahl zeigt höchstens die 500
neuesten freigegebenen Dokumente; „Alle“ sucht auch darüber hinaus.

Ohne Embedding-Konfiguration erfolgt die Suche per PostgreSQL-Volltext bzw.
im Test per Teilwortsuche. Mit lokalem Embedding-Modell gilt die unten beschriebene hybride Suche. Bei erfolgloser Suche werden deutsche/englische Fragewörter entfernt.
Bei einem ausdrücklich gewählten Dokument können als Rückfall dessen erste acht
Textstellen dienen. Das Modell erhält maximal acht wörtliche Textauszüge (je höchstens 1800 Zeichen,
zusätzlich an das konfigurierte Kontextbudget angepasst), ohne Tabellenraster
oder Layoutdaten: keine Garantie
einer vollständigen Vertrags- oder Bestandsanalyse, keine archivweiten Summen.
Jede Frage ist unabhängig, kein versteckter Gesprächsverlauf.

Der aktuelle lokale LDI-Modellstandard wird verwendet, ohne Modellserver oder
Hermes umzuschalten. Quellen-IDs müssen tatsächlich aus den gefundenen Belegen
stammen. Vor Antwortausgabe werden Rechte, aktive Generation und Freigabe erneut
geprüft. Der Originalseiten-Dialog prüft zusätzlich die erwartete Generation.
Modellantworten und Belegtexte werden als Text ausgegeben, nicht als HTML.

## Taxonomie

Kategorien: Dokumenttypen, Korrespondenten, Schlagwörter, fachliche Bereiche,
eigene Organisationen, Projekte/Produkte, Immobilien und Sachgebiete. Die
Zugriffsbereiche (`domains`) gehören ausdrücklich nicht zu dieser Oberfläche.
Review- und Operator-Konten dürfen die gemeinsamen Kataloge pflegen; Lesekonten
nicht. Angezeigte Verwendungszahlen zählen nur aktive Dokumente im eigenen
Zugriffsbereich mit gespeicherten Zuordnungen; Vorschläge zählen nicht mit.

- **Anlegen:** stabile interne ID erzeugen, Name und Aliase validieren.
- **Bearbeiten:** ID und zusätzliche Katalogeigenschaften erhalten. Ein alter
  Name wird bei Umbenennung als Alias übernommen. Keine automatische Änderung
  bereits exportierter Paperless-Namen, kein erneuter Dokumentexport.
- **Archivieren:** `archived: true`; niemals den Eintrag oder Dokumentwerte löschen.
  Nicht mehr in neuen Modellvorschlägen und Auswahllisten. Bereits zugeordnete
  Werte bleiben sichtbar und bestätigbar, auch in bestehenden Vorschlägen.
- **Reaktivieren:** wieder auswählbar. „Nicht zugeordnet“ bleibt geschützt.

Speicherung weiterhin im privaten YAML-Katalog, von der GUI gepflegt. Externe
Dateien werden unter Dateisperre atomar mit Modus 600 ersetzt. Eine Katalogrevision
verhindert das Überschreiben zwischenzeitlicher Änderungen (HTTP 409). Alias-
Kollisionen auch mit archivierten Einträgen werden abgewiesen. Audit-Eintrag in
LDI dokumentiert Vorher/Nachher. Datei und Datenbank besitzen keine gemeinsame
Transaktion; bestehende Backupregeln gelten weiterhin.

Taxonomieänderungen wirken auf künftige Verarbeitung, nicht rückwirkend auf
Dokumente. Bereits laufende/vorbereitete Verarbeitung kann wegen eines geänderten
Fingerprints Prüfbedarf erhalten; keine automatische Massen-Neuverarbeitung.

## Agenten-Lesezugang

Auf demselben lokalen Dienst erreichbar: `http://127.0.0.1:8092/v1`.
Authentifizierung über `Authorization: Bearer …` mit einem bereits konfigurierten
LDI-Lesekonto (`role: read`). Browser-Sitzungen oder Review-/Operator-Tokens sind
an diesem zusätzlichen Eingang nicht zugelassen. Kein neuer öffentlicher Port.

Erlaubte Endpunkte:

- `GET /ready`
- `GET /knowledge/documents` (freigegebene Dokumentauswahl)
- `GET /search?q=…`
- `POST /ask` mit `query`, optional `document_id`, `date_from`, `date_to`
- `GET /documents/{id}` und `GET /documents/{id}/sources`

Keine Katalogänderung, Review, Betriebsaktion, freie SQL-Abfrage oder direkter
Paperless-Zugang. Die eigentliche API prüft Token und Domänenrechte erneut und
wendet dieselben Ratenlimits wie auf Browseranfragen an. Die vorhandenen
Quellen-/Status-Endpunkte bleiben für berechtigte Dokumente auch vor Freigabe
lesbar; Antworten und die Dokumentauswahl verwenden ausschließlich Freigaben.

Hermes nutzt das vorhandene Integrationspaket und eine separate private
`read-client.yaml` mit dieser API-Basis. Nur diesen Clientpfad weitergeben, niemals
die Serverkonfiguration. Hermes-Installation/-Modellsettings bleiben unverändert.
Andere Agenten können direkt HTTP mit demselben eingeschränkten Lesekonto nutzen.

## Abnahme

52 gezielte synthetische Tests bestanden (Katalogarchivierung, Revisionskonflikte,
Erhalt manueller Zuordnungen, Rechte, Generationen, Agenten-Schreibsperren,
Kontextbudget und bestehende Review-/Starterfunktionen). Typprüfung der vier
betroffenen Backend-Module erfolgreich. Separater Browser-Test mit isoliertem
synthetischem Katalog: Anlegen, Archivieren, Reaktivieren und Umbenennen samt
Erhalt des vorherigen Namens als Alias. Keine Testeinträge im echten Katalog.

Live davon getrennt: bestehender Katalog und acht freigegebene Dokumente lesbar;
vorhandenes Lesekonto und bestehender Hermes-Suchwrapper an der neuen Schnittstelle erfolgreich. Eine lokale
Modellantwort zu einem vorhandenen Testdokument mit zwei geprüften Quellen-IDs
erfolgreich. Dies ist keine allgemeine Qualitätsabnahme sämtlicher Antworten.

## Semantische Suche

Die Befragung verwendet bei konfiguriertem Embedding-Modell automatisch hybride
Suche: normalisierte Textvektoren mit Kosinusähnlichkeit und Worttreffer werden
über Reciprocal Rank Fusion zusammengeführt. Lange Belege werden in überlappende
Auszüge zerlegt; pro Beleg geht der beste Auszug an das Antwortmodell. Die
unveränderten vollständigen Belege bleiben in der Antwort verfügbar.

`embedding_artifacts` bezeichnet einen bereits vorhandenen lokalen E5-Modellordner.
Die Implementierung nutzt Transformers mit `local_files_only=True`, gesperrtem
Remote-Code, E5-Query-/Passage-Präfixen und maskiertem Mean-Pooling. Alternativ
kann ein eigener OpenAI-kompatibler Embedding-Server über `embedding_base` und
`embedding_model` konfiguriert werden; auch dieser erhält die E5-Präfixe.
Außerhalb von localhost sind HTTPS und der genaue Ursprung einschließlich
eines expliziten Ports in `remote_allowlist` erforderlich. Die Basis endet
auf `/v1`. Nur einen vertrauenswürdigen Dienst verwenden, da Fragen und
freigegebene Passagen übertragen werden. Ohne `embedding_token` entfällt
der Authorization-Header. Bei HTTP-Fehlern meldet die API
`embedding_unavailable` (503). Die Meldung unterscheidet: nicht erreichbar, Zugang
verweigert, Anfrage abgelehnt oder Text zu lang.
Kein Download beim Anfragen, kein Cloud-Fallback. Fehlt die Konfiguration, zeigt
die GUI Wortsuche an; schlägt ein konfiguriertes Modell fehl, wird die Anfrage
als Fehler beendet und nicht still auf Wortsuche umgestellt.

Der private SQLite-Vektorcache liegt unter `data_root/semantic/vectors.sqlite3`
(0600). Schlüssel berücksichtigen Modell, Beleg-ID, Generation und Textinhalt.
Er enthält keine Klartextpassagen, aber auch Vektoren sind private abgeleitete
Dokumentdaten. Die eigentlichen Dokumente bleiben in der LDI-Datenbank.
Veraltete Cachezeilen können erhalten bleiben, werden jedoch nicht durchsucht;
bei gestoppten Webdiensten kann der gesamte Cache gelöscht und neu aufgebaut
werden. Bei einem Embedding-Server muss eine geänderte Modellversion eine neue
Modellkennung erhalten. Lokale Dateiersetzung ändert den Cache-Schlüssel.

Vor Embedding und Ranking werden nur freigegebene, aktive Belege der aktuellen
Generation aus erlaubten Zugriffsbereichen geladen. Nach Ranking und vor Ausgabe
der Antwort werden Berechtigungen und Generation nochmals geprüft. Es gibt
keinen globalen Suchindex, dessen Treffer fremde Dokumente offenlegen könnten.
Maximal 5000 Belege bzw. 20000 Auszüge pro Anfrage; größere Suchräume müssen
vorher durch Dokument-/Datumsfilter eingegrenzt werden. Der erste Aufbau dauert
länger, Folgeanfragen verwenden gespeicherte Vektoren. Die acht Antwortquellen
sind weiterhin keine vollständige Auswertung oder verlässliche Archivsumme.

Agenten können `GET /v1/search?q=…&mode=hybrid` verwenden, ohne Offset und nur für
freigegebene Dokumente. `POST /v1/ask` verwendet das konfigurierte Verfahren und
liefert `retrieval: hybrid` bzw. `lexical` zurück. Bestehende Wortsuche bleibt der
Standard von `/search`, damit vorhandene Clients kompatibel bleiben.

### Aktivierung am 21.10.2026

Nach ausdrücklicher Genehmigung einmalig installiert: `intfloat/multilingual-e5-small`,
Revision `614241f622f53c4eeff9890bdc4f31cfecc418b3`, 384 Dimensionen.
Gewichte und Tokenizer liegen privat unter `data_root/models/multilingual-e5-small`.
Die private Serverkonfiguration setzt `embedding_artifacts`; vorherige Konfiguration
als `server.yaml.before-semantic` bzw. entsprechendem Dateinamen gesichert.
Kein Modellserver geändert, keine zusätzlichen Bibliotheken installiert, Lockdatei erhalten.

Abnahme getrennt:
- 12 synthetische Unit-Tests bestanden (Suche, Workspace, Authentifizierung).
- Echtes Modell, synthetische Texte, Offline-Modus: drei sinngleiche Fragen zu
  Kündigung, Zahlungsfrist und Möbelbestellung jeweils korrekt zugeordnet.
- Live-Suche in freigegebenen, berechtigten Belegen: fünf Treffer;
  erster Cache-Aufbau 4,30 Sekunden, Wiederholung 0,26 Sekunden.
  Dies ist eine Funktionsprüfung, keine allgemeine Qualitätsgarantie.
- Vollständiger Live-API-Aufruf nach Neustart: `retrieval=hybrid`, belegbare
  Antwort mit vier Quellen, 23,81 Sekunden einschließlich lokalem Antwortmodell.
- Browserprüfung endet an der regulären Anmeldung: vorherige 12-Stunden-Sitzung
  abgelaufen. Keine Umgehung der Anmeldung für die visuelle Prüfung.

### Korrektur: Fragen nach einem bestimmten Korrespondenten

Namen und Aliase bekannter Korrespondenten werden vor der Suche mit den geprüften
Dokumentzuordnungen abgeglichen. Vollständige Namen sowie eindeutig einem
Korrespondenten zugeordnete Namensteile ab sechs Zeichen grenzen den Suchraum ein.
Mehrdeutige kurze Namensteile werden nicht automatisch zugeordnet. Erkannte
Korrespondenten ohne freigegebene, berechtigte Dokumente liefern keine Ersatzbelege
anderer Absender. Eine explizite Dokumentauswahl bleibt zusätzlich wirksam.
Die Taxonomie wird dafür frisch gelesen, einschließlich archivierter Namen für
bestehende Dokumente. Jede Quelle im Antwortkontext trägt Titel, Korrespondent
und Datum; Quellen unterschiedlicher Dokumente dürfen nicht zu einem Schreiben
verschmolzen werden. Die Quellen-ID bleibt die einzige zulässige Zitatkennung.

Regressionstest mit synthetischem Versorgungswerk-Schreiben und fremdem Stromvertrag:
korrekte Eingrenzung, Dokumentkonflikt und Berechtigungsentzug geprüft.

## Präfixe für das Embedding-Modell

Ohne zusätzliche Einstellungen verwendet LDI weiterhin `query: ` für Fragen
und `passage: ` für Dokumentabschnitte. Das gilt auch für den lokalen Modellordner.
Für Qwen3-Embedding kann die private Server-YAML beispielsweise so ergänzt werden:

```yaml
embedding_query_prefix: "Instruct: Finde Abschnitte aus Dokumenten, die die Frage beantworten\nQuery: "
embedding_passage_prefix: ""
```

Doppelte Anführungszeichen wandeln `\n` in einen Zeilenumbruch um. Das Leerzeichen
hinter `Query:` bleibt erhalten. Ein leerer String schaltet den jeweiligen
Präfix aus. Nach Änderung LDI neu starten. Abweichende Präfixpaare nutzen
getrennte Vektoren, der erste Suchlauf kann daher länger dauern. Vorhandene
E5-Vektoren bleiben mit den Vorgaben nutzbar.

Vor dem Wechsel auf eine ältere Version beide Schlüssel aus der YAML entfernen.
Ältere Versionen lehnen unbekannte Einstellungen beim Start ab.

### Semantischen Index vorbereiten

Bei konfigurierten Embeddings erzeugt die Freigabe einen dauerhaften Auftrag für
den normalen `ldi worker`. Er bearbeitet je Durchgang bis zu 16 fehlende Abschnitte
nach den übrigen Aufträgen. Die Freigabe wartet auf keinen Modellaufruf.

Für Altbestand und nach Modell- oder Präfixwechsel einmal `ldi embed` im selben
Betriebskontext mit demselben Datenverzeichnis wie die Suche ausführen.
Der Befehl berücksichtigt aktive, freigegebene Dokumente in den Bereichen der
konfigurierten Konten. Er meldet nur Zähler für Dokumente und neue Abschnitte.
Nach Abbruch denselben Befehl erneut ausführen. Fertige Stapel bleiben erhalten.
Bei mehr als 16 fehlenden Abschnitten im Suchbereich meldet die Suche den
unvollständigen Index. Dann den Worker abwarten oder den Bestand vorbereiten.

Lehnt der Server ein Paket wegen seiner Größe ab, teilt LDI es bis zum einzelnen
Abschnitt. Ist auch dieser zu lang, bleiben die übrigen nutzbar: `ldi embed` zählt ihn
unter `too_long`, die Administration zeigt den Auftrag „Suchindex“ zur Prüfung. Solche
Abschnitte findet nur die Wortsuche. Nach Vergrößern des Serverkontexts den Auftrag
wiederholen oder `ldi embed` erneut ausführen.

### Wechsel auf den Binärcache

Nach dem Update einmal `ldi embed` ausführen. Die Suche verwendet die neue Datei
`semantic/vectors-f32-v1.sqlite3`. Die bisherige `semantic/vectors.sqlite3` bleibt
für eine Rückkehr zur alten Version unverändert. Bis zur manuellen Bereinigung
Platz für beide Dateien einplanen. OCR und Freigabe müssen nicht wiederholt werden.

NumPy übernimmt die blockweise Matrixoperation. Die normierten Vektoren werden
als Float32 gespeichert, die Skalarprodukte mit Float64 summiert. Extrem nahe
Treffer können durch Rundung ihre Reihenfolge tauschen. Der synthetische Vergleich
läuft mit `python scripts/benchmark_vectors.py` in der aktivierten Projektumgebung.
