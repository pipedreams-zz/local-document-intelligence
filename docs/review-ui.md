# Dokumentprüfung im Browser

Im Projektverzeichnis starten:

```sh
.venv/bin/ldi review-ui
```

Der Befehl verwendet die bestehende Serverkonfiguration und das konfigurierte
Review-Konto (`--actor review`). Er öffnet automatisch den privaten Sitzungslink
auf `127.0.0.1:8092`. Mit `--no-open-browser` wird der Link nur im Terminal
ausgegeben. Beim Neustart entsteht ein neuer Link. Für einen anderen Browser
oder Tab den vollständigen Link aus dem Terminal verwenden; er gewährt Zugriff
im Rahmen des Review-Kontos und soll nicht weitergegeben werden.

Die Oberfläche benötigt keinen separat gestarteten API-Prozess. Worker und
Scanner können wie bisher weiterlaufen. Die PDF-Vorschau verwendet pypdfium2
aus der vorhandenen OCR-Installation (`uv sync --locked --extra ocr`).

## Ablauf

1. Links ein Dokument auswählen. Die Liste zeigt Dateinamen oder vorhandene
   Titel statt technischer IDs, bis zu 100 Dokumente je Status.
2. Originalseite und vorgeschlagene Angaben vergleichen. Seitenwechsel und
   Zoom helfen beim Lesen kleiner Zeichen.
3. Werte bei Bedarf korrigieren oder leeren. Über **Belege** die erkannten
   Textstellen ansehen, passende Belege auswählen und zur PDF-Seite springen.
4. Die Prüfung per Kontrollkästchen bestätigen und **Freigeben** beziehungsweise
   **Korrigiert freigeben** wählen. Eine Prüfnotiz ist optional.

Über **Vollständiger OCR-Text** lässt sich die gesamte gespeicherte Extraktion
der aktuellen Verarbeitung ansehen: ungekürzt, nach Seiten gegliedert und
einschließlich strukturierter Tabellen mit verbundenen Zeilen und Spalten.
Der unveränderte Markdown-Rohtext bleibt unter jeder Tabelle aufklappbar.
Bei fehlender oder widersprüchlicher Zellstruktur bleibt die Textdarstellung erhalten. **Originalseite ansehen** führt von jeder
Textseite zurück zur PDF-Vorschau. Damit lässt sich prüfen, ob Angaben schon
in der Extraktion fehlen oder erst bei der Metadaten-Auswertung verloren gehen.

Freigegebene Dokumente erscheinen im Statusfilter **Freigegeben**. **Ablehnen**
ändert den Prüfstatus, löscht aber kein PDF. Gleichzeitige Änderungen oder eine
neue Verarbeitung führen zu einem Konflikthinweis; dann neu laden und erneut
prüfen. Fehlgeschlagene Verarbeitung und fehlende Vorschläge werden angezeigt.

Freigaben speichern die Metadaten in LDI. Die Paperless-Anbindung
überträgt die geprüften Basis- und Zusatzfelder (Details unten). Korrespondenten und Schlagwörter sind
nur auswählbar, wenn sie in der LDI-Taxonomie eingerichtet wurden. Diese
Oberfläche verbessert die Prüfbarkeit; sie ändert nicht das Klassifikationsmodell.

## Zugriff und Prüfung

Der Dienst bindet ausschließlich an localhost. Dokumentzugriffe benötigen die
zufällige Browsersitzung und durchlaufen die bestehenden Rollen- und
Domänenprüfungen. Das API-Token bleibt auf dem Server. Vorschauseiten werden
in einem zeitlich begrenzten Unterprozess gerendert; vor Ausgabe werden Rechte
und aktive Generation erneut geprüft.

Automatisierte Tests decken Sitzungszugriff, Rollenbeschränkung, PDF-Vorschau,
Korrektur, Statuslisten sowie Revisions- und Generationskonflikte ab. Der
Browserablauf einschließlich Korrektur und Freigabe wurde mit einem synthetischen
Dokument geprüft. Echte Dokumente wurden für die Abnahme nur gelesen.

Die KI-Eingabe verwendet bei zuordenbaren Tabellen jede gespeicherte Zelle
einmal mit ihrem Zeilen-/Spaltenbereich. Identische Texte in unterschiedlichen
Zellen werden nicht entfernt. Mehrseitige Tabellen ohne sichere Zellzuordnung
behalten den bisherigen Prüfhinweis. Die Änderung gilt nach Worker-Neustart
für neue Klassifikationen; bestehende Reviewwerte werden nicht verändert.

Im OCR-Tab schaltet **Markdown-Vorschau** auf den vollständigen gespeicherten
Docling-Markdown der aktuellen Generation um. Überschriften, Listen und
Markdown-Tabellen werden formatiert. **OCR-Text / Tabellen** führt zur bisherigen
Quellenansicht mit verbundenen Zellen zurück. Die Markdown-Ansicht übernimmt
auch Wiederholungen aus dem ursprünglichen Markdown-Export unverändert.
Eingebettetes HTML, Bilder und aktive Links werden nicht ausgeführt oder geladen.
Der Renderer stammt aus der vorhandenen OCR-Umgebung; ohne ihn meldet die
Vorschau ihre Nichtverfügbarkeit. Lockdatei und Modellkonfiguration bleiben unverändert.

## Korrespondenten beim Prüfen ergänzen

Unter **Absender / Korrespondent** öffnet **Korrespondent anlegen** einen Dialog.
Name und optional andere Schreibweisen (eine pro Zeile) eingeben. Ähnliche Namen
werden aus dem vorhandenen Katalog angeboten. Identische Namen oder Aliase werden
serverseitig unabhängig von Groß-/Kleinschreibung und mehrfachen Leerzeichen
abgewiesen; der vorhandene Eintrag kann stattdessen ausgewählt werden.

**Anlegen und auswählen** erweitert ausschließlich den privaten Korrespondentenkatalog.
Die Aktion wird protokolliert, benötigt Review- oder Operatorrechte und prüft
Dokumentzugriff sowie aktuelle Generation. Taxonomien im Quellcode-Repository
lassen sich über diese Funktion nicht ändern. Bei modularer Taxonomie wird nur
`correspondents.yaml` atomar ersetzt; Schreibzugriffe werden per Dateisperre
serialisiert. Bestehende Einträge bleiben erhalten.

Der neue Korrespondent wird im ungespeicherten Review ausgewählt. Andere Eingaben
bleiben erhalten. Einen passenden Beleg auswählen, dann separat korrigiert
freigeben. Es erfolgt keine automatische Dokumentfreigabe und keine direkte
Übertragung eines Korrespondenten nach Paperless. Das Leeren oder Zurücksetzen des
Reviews löscht einen bereits angelegten Katalogeintrag nicht.

Neue Einträge sind ohne Neustart in der Auswahl und bei der Reviewvalidierung
verfügbar. Worker laden die Taxonomie vor dem nächsten Auftrag. Eine Katalogänderung
ändert den Verarbeitungsfingerprint; ältere noch ausstehende Verarbeitungen können
„configuration_changed_reprocess_required“ melden und müssen dann neu angestoßen
werden. Bereits gespeicherte manuelle Werte bleiben erhalten.

### Katalog aus der Prüfung ergänzen

Bei Korrespondenten, Projekten/Produkten, Immobilien und Schlagwörtern öffnet
„Neu anlegen“ den privaten Katalogdialog. Name und optionale Aliase werden auf
bereits belegte Bezeichnungen geprüft. Ähnliche Einträge können direkt ausgewählt
werden. „Eingabe als Alias … speichern“ ergänzt stattdessen den vorhandenen Eintrag;
sein Name und seine ID bleiben erhalten. Die Alias-Aktion übernimmt den eingegebenen
Namen und die optionalen Aliaszeilen.

Neue Schlagwörter ergänzen die bisherige Auswahl. Andere Entwurfswerte bleiben
bestehen. Für das geänderte Feld müssen anschließend die Belege geprüft und
zugeordnet werden; die Dokumentfreigabe erfolgt weiterhin ausdrücklich separat.
Katalogänderungen gelten gemeinsam für spätere Prüfungen und werden protokolliert.

### Paperless nach der Freigabe

Der Worker überträgt Titel, Korrespondent, Dokumenttyp, Dokumentdatum und Tags.
Leere Titel, nicht zugeordnete Korrespondenten/Dokumenttypen und fehlende Daten
lassen die jeweiligen Paperless-Werte unverändert. Die Tag-Auswahl ersetzt nur
zuvor von LDI hinzugefügte Tags; bereits vorhandene Tags werden erhalten.
Weitere öffentliche Reviewfelder werden als benutzerdefinierte Felder übertragen. Das Original liegt unabhängig von der
Metadatenfreigabe bereits im Archiv, sobald der Upload abgeschlossen ist.

Die Prüfung zeigt den Übertragungsstatus und einen Link zum Archivdokument.
Nach Freigabe das Dokument unter „Freigegeben“ öffnen; „Aktualisieren“ lädt den
aktuellen Stand. „Synchronisiert“ nennt die tatsächlich übertragenen Felder
(auch ältere, ausschließlich den Titel betreffende Übertragungen).

Katalogeinträge werden anhand des exakten normalisierten Namens zugeordnet.
Bei fehlendem Eintrag legt der Worker ihn mit deaktivierter automatischer
Paperless-Zuordnung an. Dauerhafte IDs stehen in der lokalen Datenbank. Bei
mehrdeutigen Namen, gelöschten zugeordneten Einträgen oder unklarem Ausgang einer
Neuanlage ist eine Prüfung erforderlich; es gibt keinen blinden POST-Retry.
Zwischenzeitliche Paperless-Änderungen an übertragenen Basisfeldern werden als
Konflikt behandelt. Lange Namen/Titel über der Paperless-Grenze von 128 Zeichen
werden zur Prüfung angehalten und nicht still gekürzt.

Die Dokumentliste lässt sich oben über „Dokumentliste ausblenden/einblenden“ umschalten.
Ihre rechte Trennlinie kann am Desktop zwischen 200 und 520 Pixeln verschoben werden.
Mit fokussierter Trennlinie ändern die Pfeiltasten die Breite; ein Doppelklick setzt sie
zurück. Breite und Sichtbarkeit bleiben lokal im Browser gespeichert. Auf schmalen
Bildschirmen steht die einblendbare Liste oberhalb des Dokuments.


### Erweiterte Paperless-Felder (18.10.2026)

Zusatzfelder werden bei der ersten Verwendung mit dem Präfix **LDI ·** angelegt.
Fachliche Domain, eigene Organisation, Projekt/Produkt, Immobilie und Sachgebiete
enthalten die lesbaren Namen aus der aktuellen LDI-Taxonomie. Sachgebiete sind
mit Semikolon getrennt; diese Taxonomiefelder sind Textfelder, keine separaten
Paperless-Auswahlkataloge. Neue LDI-Einträge benötigen daher keine zusätzliche
Optionspflege in Paperless.

Übertragen werden auch Absender/Empfänger laut Dokument, Sprache, Zusammenfassung,
Eingangs-, Fälligkeits- und Lieferdatum, Gesamt-/Netto-/Steuerbetrag, Währung,
Rechnungs-/Kunden-/Bestellnummer sowie Vertragsreferenz, Beginn, Ende, Kündigungsfrist,
Verlängerungsregel, Zahlungsintervall und Vertragsparteien. Daten sind echte
Datumsfelder, Beträge Geldfelder mit Währung. Nummern bleiben Text (führende Nullen
bleiben erhalten). Beträge mit mehr als zwei relevanten Nachkommastellen werden
zur Prüfung angehalten statt gerundet. ACL-Domain und interne Beleg-IDs bleiben in LDI.

Der Dienst benötigt zusätzlich `documents.add_customfield` und
`documents.view_customfield`. Jede Feldanlage wird vor dem POST in der Outbox
protokolliert; verlorene Antworten werden durch Namensabgleich aufgelöst.
Abweichende bestehende Feldtypen führen zu Prüfbedarf. Fremde Zusatzfelder bleiben
erhalten; nachfolgende Freigaben ersetzen bzw. entfernen nur die von LDI verwalteten
Werte. Manuelle Abweichungen in Paperless stoppen die Übertragung mit einem Konflikt.

Live-Abnahme: acht bereits freigegebene Dokumente wurden nachgetragen, ohne OCR,
Modellauswertung, neue Freigabe oder erneuten PDF-Upload. Alte erfolgreiche
Basis-Outboxeinträge bleiben unter dem Suffix `:basis-v1` erhalten; das Einreihen
wurde als `paperless_extended_fields_backfill` protokolliert. Alle übertragenen
Werte wurden über die Paperless-API zurückgelesen und verglichen.
Synthetische Tests sind davon getrennt: Feldabdeckung, Taxonomienamen, Typprüfung,
Konflikte, fremde Werte, Löschung eigener Werte und Antwortverlust.

### Sichtbarkeit nativer Paperless-Kataloge

Dokumentrechte und Katalogrechte sind getrennt: Ein Dokument kann sichtbar sein,
während sein Korrespondent oder Dokumenttyp als „privat“ erscheint. Das LDI-Konto
bleibt Besitzer seiner neu angelegten Katalogeinträge. Die private Einstellung
`paperless_catalogue_view_users` enthält explizit freigegebene Paperless-Benutzer-IDs;
neue Korrespondenten, Dokumenttypen und Tags erhalten ausschließlich Leserechte
für diese Benutzer. Ohne Konfiguration bleibt die Liste leer. Zusatzfelder haben
keine solchen Objektberechtigungen. Bestehende Katalogfreigaben wurden separat und
mit persistenter Outbox nachvollziehbar angewendet. Dokumentrechte werden dadurch
nicht verändert. Fehlende geprüfte Korrespondenten werden nicht erfunden.

## Zwischenstand und erneute Verarbeitung

„Zwischenspeichern“ steht oben beim Dokument und unten neben „Freigeben“.
Es speichert den aktuellen Formularstand einschließlich Prüfnotiz separat als
Entwurf. Unvollständige Angaben und fehlende Belege sind dabei erlaubt. Der
Status ist „Zu prüfen“; es entsteht kein Paperless-Synchronisierungsauftrag.
Bereits freigegebene Feldwerte bleiben separat erhalten. Ein Zwischenstand
ist ein vollständiger Formularstand, keine automatische Feldfreigabe.

„Erneut verarbeiten“ startet die aktuelle konfigurierte OCR-/KI-Pipeline für
dieses Dokument. Ungespeicherte Formularänderungen werden vorher gesichert;
schlägt das Speichern fehl, startet auch keine Neuverarbeitung. Gespeicherte
Entwürfe, Prüfnotizen und Belege überstehen den neuen Verarbeitungslauf. Neue
KI-Vorschläge überschreiben sie nicht. Während einer laufenden Texterkennung
oder Inhaltsanalyse sind erneutes Starten und Freigeben gesperrt; ein
Zwischenstand lässt sich weiterhin speichern. Nach Abschluss aktualisieren.

Die endgültige Freigabe prüft weiterhin gültige Werte, Taxonomie und Belege.
Bei Freigabe wird der Entwurf aufgelöst und der geprüfte Stand übernommen;
bei Ablehnung wird der Entwurf verworfen, frühere freigegebene Werte bleiben.
Parallele Änderungen oder veraltete Browserstände werden über Revision und
Verarbeitungsgeneration abgewiesen. Lesekonten/Hermes erhalten keine neuen
Schreibrechte.

Datenbankschema 0003 ergänzt dafür ausschließlich die Tabelle `review_drafts`.
Der Doppelklick-Starter und der Containerstart wenden die Migration vor dem
Start der Oberflächen an. Einzelstarts nach einem Update benötigen vorher
`.venv/bin/ldi db upgrade`. Backups umfassen auch die Entwürfe.

### Einheitliche Navigation

Dokumentprüfung, Dokumente befragen, Taxonomie, Administration und OCR-Labor
verwenden denselben Seitenkopf und dieselbe Reihenfolge der Hauptnavigation.
Die aktuelle Seite ist markiert. Bis 960 Pixel Fensterbreite öffnet „Menü“ die
Navigation; Escape schließt sie wieder. Designwechsel und Abmelden befinden
sich in der Titelzeile, seitenbezogene Aktionen in einer eigenen Zeile darunter.

### Dokumentstatus ohne Layoutsprünge

Meldungen stehen im rechten Arbeitsbereich über dem Dokumenttitel. Der Bereich
hat eine feste Höhe; längere Meldungen sind darin scrollbar. Die Dokumentliste
wird beim Wechsel zwischen Meldungen nicht verschoben.

Für das ausgewählte Dokument wird alle fünf Sekunden der berechtigte
Review-Endpunkt abgefragt (bei sichtbarem Tab und ohne laufende Formularaktion).
Texterkennung, Feldauswertung und Docling-Nachprüfung unterscheiden Warteschlange,
laufende Verarbeitung, Fehler und Abschluss. Neue Ergebnisse werden ausdrücklich
über „Ergebnisse laden“ übernommen; die Statusabfrage ersetzt niemals Formularwerte.
Ungespeicherte Eingaben vorher zwischenspeichern. Verspätete Antworten für ein
inzwischen anderes Dokument werden verworfen.

Synthetischer Verhaltenstest: `node tests/ui/review-processing.cjs`.

Die Freigabeleiste bleibt beim Scrollen innerhalb der Formularspalte am unteren
Fensterrand sichtbar. Prüfnotiz und Eingabefelder bleiben im Formular; die
Freigabeprüfung und das Sperren während laufender Aktionen gelten weiterhin.
Auf sehr niedrigen Fenstern kann die Leiste selbst gescrollt werden.

Der Belegdialog gruppiert bereits zugeordnete Belege oben und weitere Textstellen
darunter. Beim Öffnen für ein Feld beginnt die Liste oben. Die Suche verändert
keine bestehende Auswahl; neue Zuordnungen werden erst mit „Auswahl übernehmen“
übernommen.

Zusätzliche Auslagen außerhalb des gedruckten Nettobetrags und Steuerbetrags
können im Feld „Zusätzliche Auslagen“ samt Beleg erfasst werden. Die Summenprüfung
lautet Gesamtbetrag = Netto + Steuer + zusätzliche Auslagen (Toleranz 0,01).
Bereits im Netto enthaltene Kosten dürfen dort nicht erneut eingetragen werden.
Das Feld ist optional, wird von der lokalen Felderkennung berücksichtigt und
nach Freigabe als „LDI · Zusätzliche Auslagen“ nach Paperless übertragen.


### Gemeinsame OCR-Auswertung (05.12.2026)

„OCR gemeinsam auswerten“ beauftragt nur die lokale Felderkennung mit den bereits
vorhandenen Quellen der aktuellen Verarbeitung. Es wird keine neue OCR gestartet.
Apple-, Paddle- und vorhandene Docling-Texte werden zusammen ausgewertet.
Eine neue Docling-Nachprüfung berücksichtigt ebenfalls die vorhandenen Hauptquellen.

Die Statuszeile meldet laufende Verarbeitung und bietet nach Abschluss
„Ergebnisse laden“ an. Vorhandene Entwürfe und manuelle Werte bleiben erhalten.
„Fehlende Angaben und Belege ergänzen“ füllt leere Felder und ergänzt fehlende
Belege bei übereinstimmenden Werten. Bereits zugeordnete Belege und abweichende
Werte werden nicht überschrieben; Konflikte und ungültige Vorschläge werden
übersprungen. Ergänzungen erst prüfen, dann zwischenspeichern oder freigeben.
Einzelne abweichende Vorschläge können weiterhin gezielt übernommen werden.

Automatisch zugeordnete Belege ersparen die erneute Auswahl, ersetzen jedoch
nicht die Prüfung des Inhalts. Ein abgeschlossener Auftrag bedeutet nicht,
dass alle Felder richtig oder vollständig erkannt wurden.

## Abweichende Vorschläge

Zwei OCR-Belege können übereinstimmen, obwohl die Auswertung verschiedener
Dokumentabschnitte unterschiedliche Werte vorschlägt. Die Prüfung zeigt die
gespeicherten Varianten mit den jeweiligen Textstellen und Seiten. „Wert und
Belege übernehmen“ ändert den Entwurf und setzt die Prüfbestätigung zurück.
Die Freigabe bleibt ein eigener Schritt.

Für Titel und Zusammenfassung kann das konfigurierte Sprachmodell in einem
zusätzlichen Aufruf gleichwertige Formulierungen erkennen. Es erhält dafür
die Varianten mit ihren Belegtexten und die konfliktfreien Felder. Bei
fehlendem Kontextbudget oder Ausfall bleiben die Abweichungen offen.
Beträge, Vertragsparteien, Daten und Kennnummern werden nicht durch diesen
Modellentscheid zusammengeführt. Leere optionale Steuer- und Auslagenfelder
lösen bei verworfenen unbelegten Vorschlägen keinen Prüfhinweis aus.

Ältere Prüfstände enthalten die abweichenden Werte unter Umständen nicht.
In diesem Fall zuerst manuelle Änderungen sichern und nur bei Bedarf die
Verarbeitung erneut starten. Dadurch entsteht ein neuer Prüfstand.

Mit „Wert und Belege übernehmen“ bestätigst du auch einen bereits vorausgewählten
Vorschlag. Die Abweichung wird als geklärt markiert und der Vergleich klappt zu.
„Zwischenspeichern“ sichert die Entscheidung. Änderungen am Wert, an den Belegen
oder am zugrunde liegenden Prüfstand erfordern eine neue Bestätigung. Andere
Prüffehler und die abschließende Dokumentfreigabe bleiben davon unabhängig.
