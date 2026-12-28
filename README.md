# Zündpult

Ablaufsteuerung für Feuerwerk am Raspberry Pi 3 mit 16er- und 8er-USB-Relaisplatine (24 Kanäle), Bedienung im Browser über Netzwerkkabel.

## Image auf die SD-Karte
1. Unter **Releases** `Zuendpult.img.xz` herunterladen (nicht entpacken).
2. Raspberry Pi Imager: Gerät „Raspberry Pi 3“, Betriebssystem **„Eigenes Image“**, Datei wählen, SD-Karte (ab 8 GB) schreiben. Die Frage nach OS-Anpassungen mit **Nein** beantworten.
3. Karte in den Pi, Laptop per Netzwerkkabel direkt dran, einschalten.
4. Beim **ersten** Start etwa 3 bis 5 Minuten warten, der Pi startet dabei einmal von selbst neu. Danach `http://192.168.50.1` öffnen.

Alles Weitere, vor allem Zündkreis und Prüfungen vor dem ersten Zünder: [software/LIESMICH.md](software/LIESMICH.md)

## Zugang zum Pi (nur für Wartung)
Das Image hat keinen Benutzer mit Passwort, SSH ist aus. Wer Zugang braucht, legt auf der Partition `bootfs` eine leere Datei `ssh` und eine Datei `userconf.txt` mit `name:passwort-hash` an (Hash mit `openssl passwd -6`).

## Aufbau
- `software/` Zündpult, Netzwächter, Installation für ein vorhandenes Raspberry Pi OS
- `image/bauen.sh` baut das Image aus dem offiziellen Raspberry Pi OS Lite, `image/testen.py` startet es in einem nachgestellten Pi 3
- `.github/workflows/image.yml` macht beides bei jeder Änderung und legt ein Release an
