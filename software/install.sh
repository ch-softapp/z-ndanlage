#!/bin/bash
# Aufruf: sudo bash install.sh   (Pi per Netzwerkkabel am Router)
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "Bitte mit sudo starten"; exit 1; }
cd "$(dirname "$0")"
IMAGE=${1:-}                       # --image: Aufruf beim Bau des fertigen Images
if [ -n "${SSH_CONNECTION:-}" ]; then
  DEV=$(ip -o route get "${SSH_CONNECTION%% *}" | grep -oP 'dev \K\S+')
  if [ -d "/sys/class/net/$DEV/wireless" ]; then
    echo "Du bist über WLAN verbunden, das wird hier abgeschaltet. Bitte Netzwerkkabel nehmen."; exit 1; fi
fi
apt-get update
apt-get install -y python3-serial network-manager dnsmasq-base avahi-daemon busybox
id zuendpult >/dev/null 2>&1 || useradd --system --no-create-home --groups dialout zuendpult
if getent group gpio >/dev/null; then usermod -aG gpio zuendpult; fi
cat > /etc/udev/rules.d/60-zuendpult.rules <<'R'
KERNEL=="hidraw*", ATTRS{idVendor}=="16c0", ATTRS{idProduct}=="05df", GROUP="dialout", MODE="0660"
R
# ModemManager probiert an jeder USB-Schnittstelle Modem-Befehle aus, auch an der Relaisplatine
systemctl mask ModemManager.service
if [ -z "$IMAGE" ]; then
  systemctl stop ModemManager.service 2>/dev/null || true
  udevadm control --reload; udevadm trigger --subsystem-match=hidraw || true
fi
install -d /opt/zuendpult; install -m 644 zuendpult.py netz.py index.html drucken.html batterien.json /opt/zuendpult/
install -d -o zuendpult -g zuendpult -m 700 /var/lib/zuendpult
cat > /etc/systemd/system/zuendpult.service <<'U'
[Unit]
Description=Zuendpult
StartLimitIntervalSec=0
[Service]
Type=notify
User=zuendpult
AmbientCapabilities=CAP_NET_BIND_SERVICE
ExecStart=/usr/bin/python3 /opt/zuendpult/zuendpult.py --daten /var/lib/zuendpult
# Stuerzt die Software ab oder haengt sie, schaltet das hier alle Relais aus
ExecStopPost=/usr/bin/python3 /opt/zuendpult/zuendpult.py --daten /var/lib/zuendpult --alles-aus
WatchdogSec=12
WatchdogSignal=SIGKILL
Restart=always
RestartSec=1
[Install]
WantedBy=multi-user.target
U
cat > /etc/systemd/system/zuendpult-netz.service <<'U'
[Unit]
Description=Zuendpult Netzwaechter
After=NetworkManager.service zuendpult.service
StartLimitIntervalSec=0
[Service]
ExecStart=/usr/bin/python3 /opt/zuendpult/netz.py
Restart=always
RestartSec=3
[Install]
WantedBy=multi-user.target
U
# Haengt der ganze Pi, startet ihn der Hardware-Watchdog neu
install -d /etc/systemd/system.conf.d; printf '[Manager]\nRuntimeWatchdogSec=10\n' > /etc/systemd/system.conf.d/zuendpult.conf
systemctl enable zuendpult zuendpult-netz
bash lan.sh "$IMAGE"
if [ -n "$IMAGE" ]; then exit 0; fi
systemctl daemon-reexec; systemctl daemon-reload; systemctl restart zuendpult zuendpult-netz
if command -v raspi-config >/dev/null; then raspi-config nonint do_hostname zuendpult; fi
nmcli radio wifi off        # wieder an: sudo nmcli radio wifi on
echo "WLAN ist aus. Bitte einmal neu starten: sudo reboot"
