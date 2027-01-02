# Administration im Browser

Start im Projektverzeichnis:

```sh
.venv/bin/ldi admin-ui
```

Der private Sitzungslink öffnet Port 8093. Der Link gewährt Operatorrechte und
gehört nicht in Git oder geteilte Nachrichten. Die Sitzung der Dokumentprüfung
auf Port 8092 berechtigt nicht zur Administration. Der Dienst bindet an localhost.
API-Zugangsdaten bleiben auf dem Server. Ein Neustart erzeugt einen neuen Link.

Die Seite zeigt berechtigte aktive Dokumente und Aufträge der aktuellen Generation.
Sie bietet Pause/Fortsetzen, Wiederholung fehlgeschlagener Aufträge und „Neu erkennen“
pro Dokument. Letzteres führt OCR und Klassifikation erneut aus, bewahrt manuelle
Reviewwerte und verwendet bestehende verifizierte Archivverknüpfungen weiter.
Laufende oder wartende Dokumente sind in der Oberfläche gegen erneutes Einreihen gesperrt.
Es gibt keine automatische Neuverarbeitung beim Öffnen der Seite.

## Worker verwalten

Zuerst den bisherigen separaten **LDI-Worker** geordnet beenden. Anschließend:

```sh
.venv/bin/ldi admin-ui --manage-worker
```

Der Admin-Dienst startet einen eigenen Worker mit derselben Python-Umgebung und
geerbter Konfigurationsauswahl (`LDI_CONFIG`). Nur dieser Kindprozess kann über
die Seite neu gestartet werden. Fremde Prozesse, llama.cpp und Hermes bleiben
unberührt. Ohne diese Option ist der externe Workerstatus ausdrücklich unbekannt
und die Neustart-Schaltfläche deaktiviert. Keine zusätzlichen manuellen Worker
starten, wenn dieser Betriebsmodus verwendet wird.

Ein Neustart sendet SIGTERM und wartet auf das Ende laufender Arbeit. Bei Überschreiten
der Wartezeit wird kein zweiter Worker gestartet und kein SIGKILL gesendet. Fehler
werden angezeigt; das private Protokoll liegt unter `data_root/worker-admin.log`.
Der verwaltete Worker endet auch beim geordneten Beenden des Admin-Dienstes.
Dies ist keine dauerhaft installierte launchd-Verwaltung: Nach Rechnerneustart muss
der Admin-Dienst erneut gestartet werden. API, Inbox-Watcher, OCR-Spielwiese und
Dokumentprüfung sind weiterhin eigenständige Dienste; ihre Erreichbarkeit wird hier
nicht als geprüft ausgegeben.

## Prüfung

Synthetische Tests prüfen Sitzungsgrenzen, Operatorrolle, Domänenzugriff,
Pause, Generationswechsel und Erhalt manueller Werte sowie die Prozessverwaltung
mit einem simulierten Kindprozess. Live wurden die Übersicht mit sieben Bestandsdokumenten
und der Neustart des eigenen Workers geprüft. Dokumentzustände blieben beim Neustart
unverändert; keine Neuverarbeitung oder Freigabe echter Dokumente wurde dafür ausgelöst.

## Modelllabor und Rückmeldungen

Unter **Modellvergleich & Rückmeldungen** ein Dokument und bis zu fünf verfügbare
Modelle auswählen. Die Liste stammt vom konfigurierten lokalen Modellserver;
neu installierte, dort angebotene Modelle erscheinen nach „Modelle aktualisieren“.
Es werden keine Modelle heruntergeladen oder Server umkonfiguriert.

Ein Vergleich verarbeitet alle Fachfelder mit derselben aktuellen Extraktion,
derselben Taxonomie und denselben Extraktionsprofilen. Modelle laufen seriell.
Zeitreserve: 600 Sekunden je Anfrage, 1800 Sekunden Klassifikationsbudget.
Vergleiche und Rückmeldungen liegen dauerhaft in der lokalen Datenbank, getrennt
von Dokumentvorschlägen und Freigaben. Nach einem Prozessabbruch bleibt der
Vergleich als unterbrochen erkennbar. Nach einer neuen Dokumentgeneration sind
alte Vergleiche nicht mehr als aktuelle Ergebnisse abrufbar.

- **Sollwert geprüft:** Am Original geprüften Wert eintragen. Leer bedeutet bewusst
  kein Wert. Listen werden in der Oberfläche durch Komma getrennt dargestellt.
- **Taxonomie fehlt / ändern:** Gewünschten Eintrag, Kategorie und bekannte Aliase
  in der Notiz nennen; dieser Fall zählt nicht als normaler Modellfehler.
- **Am Original unklar:** Offen lassen, nicht raten.

Vergleichswerte werden exakt textuell gegenübergestellt; freie Zusammenfassungen
brauchen eine inhaltliche Beurteilung. Die Zahl ausgefüllter Felder ist keine
Qualitätskennzahl. Bestehende freigegebene Werte werden als mögliche Referenz
angezeigt, gelten erst nach expliziter Bewertung als geprüfter Sollwert.
Rückmeldungen werden pro Feld gespeichert; sie ändern weder Dokumentfreigaben
noch Taxonomieeinträge. Ein Taxonomie-Editor ist in diesem Schritt nicht enthalten.
Taxonomieänderungen müssen erst geprüft und im privaten Katalog umgesetzt werden;
anschließend neu vergleichen. Verbindliche Dokumentkorrekturen erfolgen in der
Dokumentprüfung mit Quellenbeleg und Prüfnotiz.

**Als LDI-Standard setzen** ist nach einem abgeschlossenen erfolgreichen Vergleich
für ein weiterhin verfügbares Modell möglich. Die Warteschlange muss leer sein.
Der neue Standard liegt atomar und privat unter `data_root/model-default.json`.
Der Worker übernimmt ihn vor der nächsten Arbeit. Bereits verarbeitete Dokumente
werden nicht automatisch neu verarbeitet. llama.cpp und Hermes bleiben unverändert.
Für neue Dokumentgenerationen wird der aktive Modellstandard im Fingerprint berücksichtigt.

## Erscheinungsbild

Alle drei Oberflächen verwenden kleine GUI-Schrift, flächiges Anthrazit,
Bernsteinakzente und dezente eckige Konturen. Der Hell/Dunkel-Schalter speichert
die Auswahl im jeweiligen Browser-Ursprung; die drei Ports sind separate Ursprünge.

Die Rückmeldungen trainieren kein Modell automatisch. Sie bilden einen lokalen,
nachvollziehbaren Prüfbestand für spätere Vergleiche und gezielte Verbesserungen
an Prompts, Extraktion und Taxonomie. Nach Änderungen sollte dieselbe Auswahl von
Dokumenten erneut verglichen werden, bevor ein neuer Standard gesetzt wird.

### Fehler und Wiederholungen

Unter „Dokumente und Aufträge“ zeigt die Fehlerliste pro Schritt die Zahl der Versuche
und einen Hinweis zur Behebung. Bei vorübergehenden Verbindungsproblemen wartet der
Worker vor den nächsten Versuchen ungefähr eine, fünf, 15 und 60 Minuten. Programmfehler
stoppen die lokale Verarbeitung des Auftrags. Nach einem unterbrochenen Upload prüft der
Worker den vorhandenen Archivvorgang, ohne erneut hochzuladen.

Nach Behebung der Ursache die Dokumentliste filtern und „Fehlgeschlagene lokale Aufträge
wiederholen“ wählen. Die Bestätigung gilt für alle Seiten des Filters. Archivierung,
Synchronisierung und unklare Übertragungsergebnisse sind ausgenommen. Bei einer
Unterbrechung zuerst den aktualisierten Status prüfen. Bereits angenommene Aufträge
bleiben in der Warteschlange.
