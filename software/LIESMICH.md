# Zündpult

Steuert 24 Kanäle über einen Raspberry Pi 3 und zwei USB-Relaisplatinen: Kanal 1 bis 16 ist die 16er, 17 bis 24 die 8er (Relais K1 bis K8). Unter Technik > Platinen geht auch nur eine. Bedienung im Browser.

**Stand: mit nachgebildeten Platinen getestet, noch nicht mit echten Platinen oder echtem Pi.**

## Installieren (nur ohne fertiges Image)
1. Raspberry Pi OS Lite (Bookworm oder neuer) auf die SD-Karte, Pi per **Netzwerkkabel** an den Router.
2. Ordner auf den Pi kopieren, dann im Ordner: `sudo bash install.sh`, danach `sudo reboot`.

Am Anfang läuft alles als **Simulation**. Umstellen unter Technik > Betrieb.

## Verbinden
- **Draußen:** Laptop mit dem Netzwerkkabel direkt an den Pi, bis 100 m. Der Pi gibt dem Laptop die Adresse, am Laptop nichts umstellen. Dann `http://192.168.50.1` öffnen, meist geht auch `http://zuendpult.local`.
- Nach dem Einschalten etwa 1 bis 2 Minuten warten: Der Pi startet und fragt zuerst 30 Sekunden nach einem Router.
- **Zu Hause am Router:** Er holt sich normal eine Adresse, sie steht im Router, oder `http://zuendpult.local`.
- Verteilt der Pi schon selbst Adressen und taucht ein Router auf, hört er nach spätestens etwa einer Minute damit auf. Während einer Show schaltet er nie um.
- Vom Router zum Laptop umstecken geht ohne Neustart, dauert aber bis zu einer Minute.
- Das WLAN des Pi ist aus, der Alfa-Stick wird nicht gebraucht.
- **Es gibt keine Passwörter.** Am Router kann deshalb jeder im Heimnetz das Pult bedienen. Zünder nur anschließen, wenn der Laptop direkt am Pi hängt.
- Kabelabriss: Bis 3 Sekunden merkt die Show nichts. Danach zündet der Pi nichts Neues, bis die Verbindung wieder da ist, und macht dann **von selbst** im Zeitplan weiter. Dauert es länger als etwa 30 Sekunden, bleibt die Show in Pause, bis du „Fortsetzen“ drückst.
- **Solange die Verbindung fehlt, kommt STOPP nicht an**, nur Schlüssel oder Not-Aus.
- Am Laptop: Energiesparen und Bildschirmsperre aus, Tab im Vordergrund lassen. **Esc ist STOPP.**

## Zündkreis (Pflicht)
- Schlüsselschalter **und** Not-Aus direkt in der Zündleitung. Der STOPP im Browser ersetzt beides nicht.
- **Versorgung der Platinen: 12 V**, beide. Die 8er verträgt keine 24 V.
- **Zündspannung: 24 V aus eigenem Akku**, ohne Verbindung zu den 12 V, auch nicht über Minus.
- Weg: 24 V Plus > Sicherung direkt am Akku > Schlüsselschalter > Not-Aus > COM aller Relais. Von NO zum Clip, vom Clip zurück zu 24 V Minus.
- Beide Platinen hängen hinter demselben Schlüsselschalter und Not-Aus.
- 8er-Platine prüfen: `lsusb` muss `16c0:05df` zeigen.
- Zünder an COM und NO, nie an NC.
- Zündimpuls: Vorgabe 3 Sekunden, für 1 bis 3 parallele Talon-Clips. Einstellbar unter Technik (0,1 bis 5 s).
- Talon-Clips: mindestens 12 V und 1 A je Clip, höchstens 24 V, gemessen am Clip. Nie in Reihe schalten.
- Schlüssel abziehen, bevor jemand an die Batterien geht.

## Zündspannung und Steuerspannung am Pi melden (zwei Koppelrelais)
Je 1 Wechsler, Freilaufdiode, möglichst Goldkontakt. Pi ausgeschaltet, alles spannungslos. **Nie 12 oder 24 V direkt an einen Pi-Pin.**

| | Zündspannung | Steuerspannung |
|---|---|---|
| Spule | 24 V DC | 12 V DC |
| Abgriff Plus | hinter Schlüsselschalter, Not-Aus und Schütz, vor den Zündrelais | direkt an der Versorgungsklemme der 8er-Platine |
| Spule A1 / A2 | Plus über Sicherung 1 A / Minus 24 V | Plus über Sicherung 1 A / Minus 12 V |
| Kontakt 11 | Pi Pin 9 (GND) | Pi Pin 14 (GND) |
| Kontakt 14 | über 1 kOhm an Pi Pin 11 (GPIO17) | über 1 kOhm an Pi Pin 13 (GPIO27) |

- Einschalten unter Technik, jede Meldung einzeln. Vorher sind sie aus und stören nicht.
- **Reine Anzeige.** Fehlt eine Spannung, steht das oben. Scharfschalten und Show laufen trotzdem weiter.
- Schlüssel oder Not-Aus halten den Ablauf deshalb nicht an: Er zählt weiter, und übersprungene Batterien gelten als gezündet. Zum Anhalten zusätzlich STOPP oder Pause drücken.
- **„Zündspannung nicht gemeldet“ ist keine Freigabe zum Hingehen.** Bei Drahtbruch, defekter Spule oder Sicherung steht das auch da, obwohl 24 V anliegen. Vorher immer Schlüssel abziehen.

## Prüfen, bevor je ein Zünder dran kommt
1. Ohne Last: Pi starten, neu starten, USB und Strom ziehen und stecken. Kein Relais darf anziehen.
2. Lämpchen an alle Kanäle, scharf schalten, Technik > Lampentest. Besonders **15 und 16** beobachten: Für sie nennt die Händlertabelle abweichende Prüfsummen, die Software sendet deshalb beide Fassungen.
3. Einen ganzen Plan mit Lämpchen durchlaufen lassen, dabei STOPP und Netzwerkkabel ziehen testen.
4. USB-Kabel im Zündimpuls ziehen: Das Relais **bleibt dann an**. Nur Schlüssel oder Not-Aus trennen in diesem Fall.

## Automatik oder von Hand
- Umschalten oben auf der Show-Seite, gesichert oder scharf.
- **Automatik**: der Plan läuft nach Zeiten ab. Der Vorlauf steht auf 0 (sofort), einstellbar unter Technik.
- **Von Hand**: nichts zündet von allein. **Ein Klick** auf einen Kanal oder den großen Knopf zündet sofort. Mehrere Kanäle gehen direkt nacheinander.

## Rückmeldung
- Nach jedem Zünden liest das Pult das Relais zurück. **Fehler halten die Show nicht an**, sie stehen groß oben und im Protokoll:
  - Relais zieht nicht an: sofort weiter mit der nächsten Batterie, am Ende ein zweiter Versuch.
  - Relais schaltet nicht ab: die Show läuft weiter. Am Ende geht das Pult auf „Fehler“ statt „Gesichert“. Zuerst Schlüssel abziehen.
- Am Ende steht, welche Kanäle nicht gezündet haben.
- **Vor** der Show sperrt ein klemmendes Relais das Scharfschalten: Dieser Kanal würde sofort zünden, wenn die 24 V eingeschaltet werden.
- Das bestätigt nur das **Relais**. Ob Strom floss und die Batterie brennt, weiß das Pult nicht.
- Oben steht je Platine „online“ oder „offline“. Geprüft wird jede Sekunde. Eine verlorene Platine verbindet das Pult von selbst wieder und schaltet sie dabei zuerst ab.
- **Fällt eine Platine aus, läuft die Show mit der anderen weiter.** Ist gerade ein Kanal der fehlenden dran, wartet das Pult 3 Sekunden auf sie, stellt ihn dann ans Ende und macht mit der nächsten Batterie weiter. Ist sie wieder da, wird er am Ende von selbst nachgeholt. Fehlt sie dann noch länger als 30 Sekunden, endet die Show, und die offenen Kanäle werden genannt. Sind alle Platinen so lange weg, ist Pause.
- Fällt eine Platine mitten im Zündimpuls aus, kann das Relais anbleiben. STOPP erreicht sie dann nicht, nur Schlüssel oder Not-Aus. Das Pult warnt davor.
- „8er online“ heißt: Sie antwortet über USB. Ob ihre 12 V da sind, zeigt nur die Meldung der Steuerspannung oder der Lampentest.

- **Rückmeldung aus** (unter Technik): Das Pult liest die Relais nicht mehr zurück. Nur nehmen, wenn die Platinen schalten, aber trotzdem als offline oder fehlerhaft angezeigt werden. Relaisfehler sieht das Pult dann nicht.
- Übernimmt ein anderes Gerät die Bedienung, läuft die Show weiter.

## Neu starten
Erscheint auf der Show-Seite, sobald etwas gezündet wurde (gesichert, scharf oder in Pause). Sichert die Anlage und gibt alle Kanäle frei. Danach neu scharf schalten. Bei echter Platine nur mit neuen Batterien.

## Pläne speichern
- Unter „Plan“ Name eintragen und „Plan speichern“. Anderer Name beim Speichern heißt umbenennen, für eine zweite Fassung „Kopie“ nehmen. Bis zu 50 Pläne.
- „Plan als Datei sichern“ und „Alle sichern“ legen eine Datei auf den Laptop, „Datei laden“ holt sie zurück. Gleichnamige Pläne werden dabei nie überschrieben, der geladene bekommt dann eine Nummer.
- Nach jeder größeren Änderung einmal „Alle sichern“, dann ist eine kaputte SD-Karte kein Problem.

## Drucken
- Unter „Plan“ auf „Drucken“: Zündplan als Liste zum Abhaken, Etiketten für die Batterien und für die Kabel 1 bis 24. Gedruckt wird am Laptop.
- Etiketten: Avery Zweckform 3490 (70 x 36 mm, 24 je Bogen). Im Druckfenster 100 %, nicht „An Seite anpassen“. Erst auf Papier probieren.

## Startarten im Plan
- **nach Ende**: Laufzeit der vorherigen Batterien abwarten, plus Abstand. Negativer Abstand überlappt.
- **nach Start**: gleichzeitig mit der vorherigen, plus Abstand.
- **auf „Weiter“**: wartet, bis du auf „Kanal … zünden“ drückst.

**Zündschnur (s)**: Zeit vom Zünden bis zum ersten Schuss, Vorgabe 0. Die Automatik zündet um diese Zeit früher, damit der erste Schuss im geplanten Moment kommt. Bei „auf Weiter“ und von Hand zündet der Klick sofort, der erste Schuss kommt nach der Zündschnurzeit. Sollen zwei Batterien gleichzeitig loslegen, die mit der längeren Zündschnur zuerst eintragen.

Zu jeder Batterie stehen FWsim-Zeit und Originalzeit (Shop oder Hersteller). Vorgabe ist FWsim, fehlt sie, die Originalzeit. Umschalten im Plan, einzeln oder für alle. Eigene Messung einfach bei Laufzeit eintragen.
