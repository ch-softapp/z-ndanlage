#!/bin/bash
# Läuft beim Bau im Raspberry Pi OS (chroot)
set -euxo pipefail
export DEBIAN_FRONTEND=noninteractive LC_ALL=C.UTF-8
printf '#!/bin/sh\nexit 101\n' > /usr/sbin/policy-rc.d; chmod +x /usr/sbin/policy-rc.d
bash /tmp/zuendpult/install.sh --image

echo zuendpult > /etc/hostname
sed -i 's/^127\.0\.1\.1.*/127.0.1.1\tzuendpult/' /etc/hosts
ln -sf /usr/share/zoneinfo/Europe/Berlin /etc/localtime; echo Europe/Berlin > /etc/timezone

# Nicht gebraucht; weniger Dienste, weniger Schreibzugriffe auf die SD-Karte
for d in NetworkManager-wait-online.service bluetooth.service hciuart.service triggerhappy.service triggerhappy.socket \
         dphys-swapfile.service apt-daily.timer apt-daily-upgrade.timer man-db.timer e2scrub_all.timer; do
  systemctl disable "$d" 2>/dev/null || true
done
install -d /etc/systemd/journald.conf.d
printf '[Journal]\nStorage=volatile\nRuntimeMaxUse=32M\n' > /etc/systemd/journald.conf.d/zuendpult.conf

# WLAN und Bluetooth ganz aus
printf '\n[all]\ndtoverlay=disable-wifi\ndtoverlay=disable-bt\n' >> /boot/firmware/config.txt

apt-get clean; rm -rf /var/lib/apt/lists/* /usr/sbin/policy-rc.d /tmp/zuendpult

# Gegenprobe: ist alles da?
systemctl is-enabled zuendpult zuendpult-netz NetworkManager
test "$(readlink /etc/systemd/system/ModemManager.service)" = /dev/null
id -nG zuendpult | grep -w dialout | grep -w gpio
if grep -r interface-name /etc/NetworkManager/system-connections; then exit 1; fi     # nicht an einen Namen gebunden
grep -q 192.168.50.1 /etc/NetworkManager/system-connections/zp-kabel.nmconnection
test "$(stat -c %a /etc/NetworkManager/system-connections/zp-kabel.nmconnection)" = 600
python3 -c 'import serial, serial.tools.list_ports'
command -v busybox dnsmasq
busybox udhcpc --help 2>&1 | grep -q Usage
