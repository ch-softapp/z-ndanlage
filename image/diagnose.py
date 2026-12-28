"""Nur zur Fehlersuche: startet das Image mehrfach, trennt den Strom, Pi schreibt Protokoll auf die Karte"""
import os, shutil, subprocess, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import testen as t
def sh(c, **k): return subprocess.run(c, shell=True, text=True, **k)
def karte(rein):
    dev = sh("losetup -Pf --show test.img", capture_output=True).stdout.strip()
    sh(f"mkdir -p /mnt/p; mount {dev}p2 /mnt/p", check=True)
    try: rein()
    finally: sh(f"umount /mnt/p; losetup -d {dev}")
def ein():
    with open("/mnt/p/usr/local/bin/diag", "w") as f:
        f.write("""#!/bin/bash
B=$(cut -c1-8 /proc/sys/kernel/random/boot_id); mkdir -p /diag; S=$(ls /diag | wc -l); D=/diag/$S-$B; mkdir $D
while sleep 15; do
 { date; uptime; nmcli dev; nmcli con show; nmcli -f NAME,AUTOCONNECT,AUTOCONNECT-PRIORITY,DEVICE,STATE con; ip -s addr; ps ax | grep -E 'dnsmasq|netz.py|udhcpc|NetworkM'; cat /run/NetworkManager/conf.d/*; systemctl --failed; systemctl list-jobs; ls -la /etc/NetworkManager/system-connections /var/lib/NetworkManager; } > $D/stand.neu 2>&1
 journalctl -b --no-pager > $D/journal.neu 2>&1; mv $D/stand.neu $D/stand; mv $D/journal.neu $D/journal; sync
done
""")
    os.chmod("/mnt/p/usr/local/bin/diag", 0o755)
    with open("/mnt/p/etc/systemd/system/diag.service", "w") as f:
        f.write("[Service]\nExecStart=/usr/local/bin/diag\n[Install]\nWantedBy=sysinit.target\n[Unit]\nDefaultDependencies=no\nAfter=local-fs.target systemd-remount-fs.service\n")
    sh("ln -sf /etc/systemd/system/diag.service /mnt/p/etc/systemd/system/sysinit.target.wants/diag.service; mkdir -p /mnt/p/etc/systemd/system/sysinit.target.wants; ln -sf /etc/systemd/system/diag.service /mnt/p/etc/systemd/system/sysinit.target.wants/diag.service")
def raus():
    sh("""cd /mnt/p/diag; ls; L=$(ls | sort -n | tail -1); echo "=== STAND $L"; cat $L/stand; echo "=== NETZ-JOURNAL"; grep -iE 'network|dnsmasq|netz|eth0|usbnet|cdc|usb |rndis|EXT4|error|fail' $L/journal | tail -250""")
shutil.copyfile("Zuendpult.img", "test.img"); sh("qemu-img resize -f raw test.img 4G", check=True); karte(ein)
open("/tmp/dhcp.sh", "w").write('#!/bin/sh\n[ "$1" = bound ] && echo "IP=$ip GW=[$router]"\nexit 0\n'); os.chmod("/tmp/dhcp.sh", 0o755)
pl = t.Platine()
q = t.pi("user,id=n,hostfwd=tcp:127.0.0.1:8080-:80", "pi1.log")
t.Pult("http://127.0.0.1:8080").warte(lambda s: s["zustand"] == "sicher", 400, "Start"); time.sleep(20); q.kill(); q.wait()
sh("ip tuntap add zp0 mode tap", check=True)
for i in range(4):
    q = t.pi("tap,id=n,ifname=zp0,script=no,downscript=no", "pi2.log"); sh("ip link set zp0 up")
    d = subprocess.Popen("exec tcpdump -lni zp0 > tcp.log 2>&1", shell=True)
    a = time.monotonic(); r = None
    while time.monotonic() - a < 300:
        r = sh("busybox udhcpc -i zp0 -n -q -t 3 -T 2 -s /tmp/dhcp.sh", capture_output=True)
        if r.returncode == 0: break
    t.sag("Start", i + 2, "nach", round(time.monotonic() - a), "s:", r.stdout.strip() or "KEINE ADRESSE")
    ok = r.returncode == 0
    if not ok: sh("ip -s addr show zp0; tail -40 tcp.log; cat pi2.log | tail -50")
    if ok: time.sleep(5)
    q.kill(); q.wait(); d.kill()
    if not ok: karte(raus); sys.exit(1)
