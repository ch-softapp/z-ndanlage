#!/bin/bash
# Baut out/Zuendpult.img aus dem offiziellen Raspberry Pi OS Lite (64 Bit, Bookworm)
set -euxo pipefail
cd "$(dirname "$0")/.."
mkdir -p out; W=$(mktemp -d)
URL=$(curl -fsSLI -o /dev/null -w '%{url_effective}' https://downloads.raspberrypi.com/raspios_oldstable_lite_arm64_latest)
echo "$URL" | grep -q bookworm
curl -fsSL --retry 5 -o "$W/basis.img.xz" "$URL"
curl -fsSL --retry 5 "$URL.sha256" | awk -v f="$W/basis.img.xz" '{print $1"  "f}' | sha256sum -c
basename "$URL" > out/basis.txt
xz -dc "$W/basis.img.xz" > out/Zuendpult.img; rm "$W/basis.img.xz"

truncate -s +700M out/Zuendpult.img
parted -s out/Zuendpult.img resizepart 2 100%
L=$(losetup -fP --show out/Zuendpult.img)
trap 'umount -R "$W/r" 2>/dev/null || true; losetup -d "$L" 2>/dev/null || true' EXIT
e2fsck -fp "${L}p2" || [ $? -le 1 ]
resize2fs "${L}p2"
mkdir "$W/r"; mount "${L}p2" "$W/r"; mount "${L}p1" "$W/r/boot/firmware"
for d in dev dev/pts proc sys; do mount --bind "/$d" "$W/r/$d"; done
cp -a "$W/r/etc/resolv.conf" "$W/resolv.alt" 2>/dev/null || true
rm -f "$W/r/etc/resolv.conf"; cp -L /etc/resolv.conf "$W/r/etc/resolv.conf"
mkdir "$W/r/tmp/zuendpult"; cp software/* "$W/r/tmp/zuendpult/"; cp image/einrichten.sh "$W/r/tmp/einrichten.sh"

chroot "$W/r" /bin/bash /tmp/einrichten.sh

rm -f "$W/r/tmp/einrichten.sh" "$W/r/etc/resolv.conf"; cp -a "$W/resolv.alt" "$W/r/etc/resolv.conf" 2>/dev/null || true
cat "$W/r/boot/firmware/cmdline.txt"
cp "$W/r/boot/firmware/kernel8.img" "$W/r/boot/firmware/bcm2710-rpi-3-b.dtb" out/      # für den Test
df -h "$W/r"
umount -R "$W/r"; e2fsck -fp "${L}p2" || [ $? -le 1 ]
