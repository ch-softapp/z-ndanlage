#!/usr/bin/env python3
"""Netzwaechter: haelt die Direktverbindung zum Laptop auch bei Kabelwacklern fest.

Ohne ihn sucht der NetworkManager nach jedem laengeren Abziehen erst 30 s nach einem Router.
Taucht am Kabel ein fremder Router auf, hoert der Pi auf, selbst Adressen zu verteilen.
Waehrend einer Show (nicht gesichert) wird nie umgeschaltet.
"""
import json, os, subprocess, time, urllib.request

CONF = "/run/NetworkManager/conf.d/zuendpult.conf"


def nm(*a):
    return subprocess.run(["nmcli", *a], capture_output=True, text=True, timeout=60)


def verbindung():
    """(Geraet, Profil), falls eines unserer Profile aktiv ist"""
    for z in nm("-t", "-f", "DEVICE,NAME", "con", "show", "--active").stdout.splitlines():
        dev, _, name = z.partition(":")
        if name in ("zp-kabel", "zp-heim"):
            return dev, name
    return None, None


def festhalten(dev):
    if dev and not os.path.exists(CONF):
        os.makedirs(os.path.dirname(CONF), exist_ok=True)
        with open(CONF, "w") as f:
            f.write(f"[device-zuendpult]\nmatch-device=interface-name:{dev}\nignore-carrier=1\n"
                    f"[main]\nignore-carrier=interface-name:{dev}\n")
    elif not dev and os.path.exists(CONF):
        os.remove(CONF)
    else:
        return
    nm("general", "reload", "conf")


def stecker(dev):
    try:
        with open(f"/sys/class/net/{dev}/carrier") as f:
            return f.read().strip() == "1"
    except OSError:
        return False


def gesichert():
    try:
        with urllib.request.urlopen("http://127.0.0.1/api/status", timeout=2) as r:
            return json.load(r)["zustand"] in ("sicher", "start", "fehler")
    except OSError:
        return True
    except (ValueError, KeyError):
        return False


def fremder_router(dev):
    """Fragt nach einer Adresse, ohne sie zu benutzen. Die eigene Vergabe antwortet darauf nicht."""
    r = subprocess.run(["busybox", "udhcpc", "-i", dev, "-n", "-q", "-t", "3", "-T", "1", "-s", "/bin/true"],
                       capture_output=True, timeout=30)
    return r.returncode == 0


def main():
    n = 0
    while True:
        try:
            dev, name = verbindung()
            festhalten(dev if name == "zp-kabel" else None)
            if name == "zp-kabel" and n % 4 == 0 and stecker(dev) and gesichert() and fremder_router(dev) and gesichert():
                print("Router gefunden, eigene Adressvergabe aus", flush=True)
                festhalten(None)
                if nm("con", "up", "zp-heim").returncode:
                    nm("con", "up", "zp-kabel")
        except Exception as e:
            print("Netzwächter:", e, flush=True)
        n += 1
        time.sleep(5)


if __name__ == "__main__":
    main()
