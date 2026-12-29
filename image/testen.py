#!/usr/bin/env python3
"""Startet das fertige Image in einem nachgestellten Raspberry Pi 3 (QEMU) mit nachgebildeter 16er-Platine.
1. am Router: Dienst, Seite, Simulation, echte serielle Ansteuerung, GPIO
2. Strom weg, dann direkt am "Laptop": Pi vergibt die Adresse, gespeicherter Plan ist noch da"""
import json, os, shutil, socket, subprocess, sys, threading, time, urllib.request
os.chdir(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "out"))


def sag(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def lrc(b):
    return -sum(b) & 255


class Platine:
    """16er-Platine, Modbus ASCII, an einer USB-Seriell-Schnittstelle"""
    def __init__(self):
        self.ein, self.verlauf, self.fremd = set(), [], []
        self.srv = socket.create_server(("127.0.0.1", 5555))
        threading.Thread(target=self.lauf, daemon=True).start()

    def lauf(self):
        while True:
            c, _ = self.srv.accept()
            puffer = b""
            while True:
                try:
                    d = c.recv(200)
                except OSError:
                    break
                if not d:
                    break
                puffer += d
                while b"\n" in puffer:
                    z, puffer = puffer.split(b"\n", 1)
                    try:
                        z = z.strip()
                        if z == b":FE0F000000010020000E1":      # Fassung aus der Haendlertabelle
                            continue
                        b = bytes.fromhex(z[z.index(b":") + 1:].decode())
                    except ValueError:
                        self.fremd.append(z)
                        continue
                    if lrc(b[:-1]) != b[-1]:
                        continue
                    if b[1] == 5:
                        k = b[3] + 1
                        (self.ein.add if b[4] else self.ein.discard)(k)
                        self.verlauf.append((time.monotonic(), k, bool(b[4])))
                        a = b[:-1]
                    elif b[1] == 15:
                        self.ein.clear()
                        a = b[:6]
                    else:
                        v = sum(1 << k - 1 for k in self.ein)
                        a = bytes([0xFE, 1, 2, v & 255, v >> 8])
                    c.sendall(b":" + (a + bytes([lrc(a)])).hex().upper().encode() + b"\r\n")


def pi(netz, log):
    return subprocess.Popen(
        ["qemu-system-aarch64", "-M", "raspi3b", "-smp", "4", "-m", "1G", "-display", "none", "-kernel", "kernel8.img",
         "-dtb", "bcm2710-rpi-3-b.dtb", "-drive", "file=test.img,format=raw,if=sd", "-serial", "file:" + log,
         "-append", "console=ttyAMA0,115200 root=/dev/mmcblk0p2 rootfstype=ext4 rootwait rw fsck.repair=yes "
         "dwc_otg.lpm_enable=0 dwc_otg.fiq_fsm_enable=0 systemd.watchdog_sec=0 "
         "initcall_blacklist=bcm2835_wdt_driver_init",
         "-device", "usb-hub,port=1", "-netdev", netz, "-device", "usb-net,netdev=n,port=1.1",
         "-chardev", "socket,id=s,host=127.0.0.1,port=5555", "-device", "usb-serial,chardev=s,port=1.2"])


class Pult:
    def __init__(self, adresse):
        self.adresse, self.token = adresse, ""

    def ruf(self, was, d=None):
        r = urllib.request.Request(self.adresse + "/api/" + was, None if d is None else json.dumps(d).encode(),
                                   {"X-Token": self.token, "X-Zuendpult": "1"})
        try:
            with urllib.request.urlopen(r, timeout=20) as a:
                return json.load(a)
        except urllib.error.HTTPError as e:
            raise AssertionError(was + ": " + e.read().decode()) from None

    def warte(self, bedingung, sekunden, was):
        ende, s = time.monotonic() + sekunden, None
        while time.monotonic() < ende:
            try:
                s = self.ruf("status")
                if bedingung(s):
                    return s
            except (OSError, ValueError):
                pass
            time.sleep(0.5)
        raise AssertionError(f"{was}: nicht erreicht, zuletzt {json.dumps(s, ensure_ascii=False)[:1500]}")


def teil1(platine):
    p = Pult("http://127.0.0.1:8080")
    t = time.monotonic()
    s = p.warte(lambda s: s["zustand"] == "sicher", 1200, "Start des Dienstes")
    sag("Dienst läuft nach", round(time.monotonic() - t), "s,", s["meldung"], s["platinen"])
    assert s["simulation"] and s["kanaele"] == 24
    with urllib.request.urlopen(p.adresse + "/", timeout=30) as a:
        assert "Zündpult" in a.read().decode()
    with urllib.request.urlopen(p.adresse + "/drucken", timeout=30) as a:
        assert "3490" in a.read().decode()
    p.token = p.ruf("anmelden", {})["token"]
    p.ruf("plan", {"name": "Test", "plan": [dict(kanal=k, name=f"B{k}", art="nach", dauer=3) for k in (1, 2, 20)]})
    p.ruf("scharf", {})
    p.warte(lambda s: s["zustand"] == "scharf", 20, "scharf")
    p.ruf("start", {})
    s = p.warte(lambda s: s["zustand"] == "sicher", 60, "Ablauf in Simulation")
    assert s["gezuendet"] == [1, 2, 20], s["gezuendet"]
    sag("Simulation: Ablauf ok,", s["meldung"])

    p.ruf("plan", {"name": "Test", "alt": "Test", "plan": [dict(kanal=k, name=f"B{k}", art="nach", dauer=4) for k in (3, 16)]})
    p.ruf("neu", {})
    e = dict(simulation=False, platinen="16", impuls=1, vorlauf=0, schnittstelle="auto", baud=9600, meldung24=True)
    p.ruf("einstellungen", e)
    s = p.warte(lambda s: s["platinen"] and s["platinen"][0][1], 60, "16er-Platine online")
    sag("16er-Platine online:", s["log"][-1][1])
    time.sleep(3)
    s = p.ruf("status")
    assert s["spannungen"][0][1] is not None, "GPIO17 nicht lesbar: " + str(s["log"])
    sag("GPIO17 lesbar, meldet:", s["spannungen"])
    p.ruf("einstellungen", {**e, "meldung24": False})
    p.warte(lambda s: s["zustand"] == "sicher" and s["platinen"][0][1], 60, "wieder online")
    platine.verlauf.clear()
    p.ruf("scharf", {})
    p.warte(lambda s: s["zustand"] == "scharf", 20, "scharf mit Platine")
    p.ruf("start", {})
    s = p.warte(lambda s: s["zustand"] in ("sicher", "fehler"), 90, "Ablauf mit Platine")
    an = [(k, t) for t, k, e in platine.verlauf if e]
    aus = {k: t for t, k, e in platine.verlauf if not e}
    sag("Echte Ansteuerung:", s["meldung"], [k for k, _ in an], "Impulse", [round(aus[k] - t, 2) for k, t in an])
    assert s["zustand"] == "sicher" and list(dict.fromkeys(k for k, _ in an)) == [3, 16] and not platine.ein
    assert not platine.fremd, f"Fremde Daten an der Platine: {platine.fremd}"

    # Neue Runde, Strom faellt eine Sekunde nach dem ersten Schuss aus, mitten im Zuendimpuls
    p.ruf("einstellungen", {**e, "meldung24": False, "impuls": 3})
    p.warte(lambda s: s["zustand"] == "sicher" and s["platinen"][0][1], 60, "online vor Stromausfall")
    p.ruf("neu", {})
    p.ruf("scharf", {})
    p.warte(lambda s: s["zustand"] == "scharf", 20, "scharf vor Stromausfall")
    p.ruf("start", {})
    p.warte(lambda s: s["gezuendet"] == [3], 20, "erster Schuss")
    time.sleep(1)
    sag("Strom weg, Relais ein:", sorted(platine.ein))
    assert platine.ein == {3}


def teil2(platine):
    subprocess.run("ip link set zp0 up", shell=True, check=True)
    t = time.monotonic()
    while time.monotonic() - t < 1200:
        r = subprocess.run(["busybox", "udhcpc", "-i", "zp0", "-n", "-q", "-t", "3", "-T", "2", "-s", "/tmp/dhcp.sh"],
                           capture_output=True, text=True)
        if r.returncode == 0:
            break
    else:
        raise AssertionError("Pi vergibt keine Adresse")
    sag("Laptop hat nach", round(time.monotonic() - t), "s:", r.stdout.strip())
    assert "IP=192.168.50." in r.stdout and "GW=[]" in r.stdout
    p = Pult("http://192.168.50.1")
    s = p.warte(lambda s: s["zustand"] == "sicher" and s["platinen"][0][1], 300, "Seite über Direktkabel")
    sag("Direkt am Kabel erreichbar. Nach Stromausfall:", s["planname"], "gezündet", s["gezuendet"], s["platinen"])
    assert s["planname"] == "Test" and s["gezuendet"] == [3] and not s["simulation"]
    assert not platine.ein, f"Relais nach Neustart noch ein: {platine.ein}"
    sag("Nach dem Neustart alle Relais aus, nichts läuft von selbst weiter")


def main():
    shutil.copyfile("Zuendpult.img", "test.img")
    subprocess.run(["qemu-img", "resize", "-f", "raw", "test.img", "4G"], check=True)
    with open("/tmp/dhcp.sh", "w") as f:
        f.write('#!/bin/sh\n[ "$1" = bound ] && { ip addr flush dev $interface; ip addr add $ip/24 dev $interface; '
                'echo "IP=$ip GW=[$router]"; }\nexit 0\n')
    os.chmod("/tmp/dhcp.sh", 0o755)
    platine = Platine()
    log = "pi1.log"
    q = pi("user,id=n,hostfwd=tcp:127.0.0.1:8080-:80", log)
    try:
        teil1(platine)
        q.kill()                                # Strom weg
        q.wait()
        log = "pi2.log"
        subprocess.run("ip tuntap add zp0 mode tap", shell=True, check=True)
        q = pi("tap,id=n,ifname=zp0,script=no,downscript=no", log)
        teil2(platine)
        sag("ALLES BESTANDEN")
    except BaseException:
        with open(log, errors="replace") as f:
            print("--- Konsole des Pi ---\n" + f.read()[-12000:], flush=True)
        raise
    finally:
        q.kill()
        os.remove("test.img")


if __name__ == "__main__":
    main()
