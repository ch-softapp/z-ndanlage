#!/bin/bash
# Netzwerkkabel: zu Hause normaler Netzwerkteilnehmer, draußen kleiner Router für den Laptop.
# Beim Start fragt der Pi 30 Sekunden nach einem Router. Kommt keine Antwort, nimmt er selbst
# 192.168.50.1 und gibt dem Laptop eine passende Adresse.
# Aufruf: sudo ./lan.sh   (zurücknehmen: sudo ./lan.sh --aus)
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "Bitte mit sudo starten"; exit 1; }
gibts() { nmcli -t -f NAME con show | grep -qx "$1"; }
if [ "${1:-}" = "--image" ]; then gibts() { false; }; fi
if [ "${1:-}" = "--aus" ]; then
  for c in zp-kabel zp-heim; do if gibts "$c"; then nmcli con delete "$c" >/dev/null; fi; done
  rm -f /etc/NetworkManager/dnsmasq-shared.d/zuendpult.conf
  echo "Kabel-Einstellungen entfernt, gilt nach einem Neustart."; exit 0
fi
DEV=""
if [ "${1:-}" = "--image" ]; then DEV='*'; else   # jeder Kabelanschluss, egal wie er heisst
for d in /sys/class/net/e*; do [ -e "$d/device" ] && DEV=$(basename "$d") && break; done
fi
[ -n "$DEV" ] || { echo "Kein Netzwerkanschluss gefunden"; exit 1; }
# Vorhandenes Profil nur ändern: ein Löschen würde die laufende Verbindung trennen
IMAGE=${1:-}
profil() { n=$1; shift
  if [ "$IMAGE" = "--image" ]; then
    ORT=/etc/NetworkManager/system-connections/$n.nmconnection
    (umask 077; nmcli --offline con add type ethernet con-name "$n" ifname "$DEV" "$@" > "$ORT"); return; fi
  if gibts "$n"; then nmcli con modify "$n" "$@"
  else nmcli con add type ethernet con-name "$n" ifname "$DEV" "$@" >/dev/null; fi; }
profil zp-heim connection.autoconnect yes connection.autoconnect-priority 50 connection.autoconnect-retries 1 \
  ipv4.method auto ipv4.dhcp-timeout 30 ipv4.may-fail no ipv6.method disabled
profil zp-kabel connection.autoconnect yes connection.autoconnect-priority 40 connection.autoconnect-retries 0 \
  ipv4.method shared ipv4.addresses 192.168.50.1/24 ipv6.method disabled
# Kein Gateway und kein DNS mitgeben: das WLAN-Internet am Laptop läuft normal weiter
install -d /etc/NetworkManager/dnsmasq-shared.d
printf 'dhcp-option=3\ndhcp-option=6\n' > /etc/NetworkManager/dnsmasq-shared.d/zuendpult.conf
echo "Kabel eingerichtet ($DEV), gilt nach dem Neustart. Direkt am Laptop: http://192.168.50.1"
