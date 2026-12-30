#!/usr/bin/env python3
"""Zuendpult: Ablaufsteuerung mit bis zu 24 Kanaelen fuer Raspberry Pi mit USB-Relaisplatinen
(16er: Modbus ASCII ueber USB-Seriell, 8er: USBRelay8 ueber HID).

Die Software ersetzt KEINEN Schluesselschalter. Der Zuendkreis muss sich in Hardware trennen lassen.
"""
import argparse, collections, fcntl, glob, hmac, json, os, re, struct, secrets, signal, socket, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HIER = os.path.dirname(os.path.abspath(__file__))
# Einstellung -> (GPIO, Name, was bei Ausfall zu pruefen ist)
SPANNUNGEN = {"meldung24": (17, "Zündspannung", "Schlüssel, Not-Aus oder Sicherung"),
              "meldung12": (27, "Steuerspannung", "12-V-Versorgung")}
SHOW = ("scharf", "laeuft", "pause", "test")
PLATINEN = {"16+8": 24, "16": 16, "8": 8}      # Bestueckung -> Kanalzahl
STANDARD = {"pin": "",      # leer = ohne PIN, Bedienung laeuft nur ueber das Kabel
            "port": 80, "simulation": True, "schnittstelle": "auto", "baud": 9600,
            "impuls": 3.0, "vorlauf": 0.0, "automatik": True, "platinen": "16+8", "meldung24": False, "meldung12": False, "funkstille": 3.0, "nachsicht": 30.0, "rueckmeldung": True}


# ---------------------------------------------------------------- Relaisplatine
def lrc(b):
    return (-sum(b)) & 0xFF


def rahmen(*b):
    return (":" + bytes(b).hex().upper() + "%02X\r\n" % lrc(b)).encode()


def bef_kanal(k, ein):
    return rahmen(0xFE, 5, 0, k - 1, 0xFF if ein else 0, 0)


# Bei diesen drei Codes nennt die Haendlertabelle eine andere Pruefsumme als der Modbus-Standard.
# Unklar, ob Druckfehler oder Eigenheit der Platine, deshalb werden beide Fassungen gesendet.
TABELLE = {(15, False): b":FE05000E0000FF\r\n", (16, True): b":FE05000FFF00FF\r\n",
           (16, False): b":FE05000F0000FE\r\n"}
ALLE_AUS = rahmen(0xFE, 0x0F, 0, 0, 0, 16, 2, 0, 0)
ALLE_AUS_TABELLE = b":FE0F000000010020000E1\r\n"      # so steht es beim Haendler, eine Null mehr
STATUS = rahmen(0xFE, 1, 0, 0, 0, 16)
# Die Haendlertabelle zeigt in der Antwort zusaetzliche Nullen (:FE0100200000FF statt :FE01020000FF),
# alle Fassungen werden gelesen. Es zaehlt nur, was zur Pruefsumme passt.
ANTWORT = re.compile(rb":FE010{1,3}2([0-9A-F]{4,5})([0-9A-F]{2})(?![0-9A-F])")


def lies_status(roh):
    m = ANTWORT.search(roh)
    if not m:
        return None
    z = m[1].decode()
    for t in ([z] if len(z) == 4 else [z[1:], z[:4]]):
        d = bytes.fromhex(t)
        if lrc(bytes([0xFE, 1, 2]) + d) == int(m[2], 16):
            return d
    return None


class Simulation:
    name = "Simulation"

    def __init__(self):
        self.ein = set()

    def kanal(self, k, ein):
        (self.ein.add if ein else self.ein.discard)(k)

    def alle_aus(self):
        self.ein.clear()

    def alles_aus_gemeldet(self):
        return not self.ein

    def eingeschaltet(self):
        return set(self.ein)

    def zu(self):
        self.ein.clear()


class Platine:
    def __init__(self, port, baud, rueck=True):
        import serial
        self.rueck, self.soll = rueck, set()
        if port == "auto":
            from serial.tools import list_ports
            p = [x.device for x in list_ports.comports() if x.vid]
            if len(p) != 1:
                raise OSError("nicht gefunden, USB-Kabel prüfen" if not p else
                              "Mehrere USB-Geräte gefunden, bitte Schnittstelle eintragen: " + ", ".join(p))
            port = p[0]
        self.name = port
        self.s = serial.Serial(port, baud, timeout=0.15, write_timeout=0.3)
        time.sleep(0.1)

    def _senden(self, b):
        self.s.reset_input_buffer()
        self.s.write(b)                         # kein flush(): haengt bei gestoertem USB ohne Zeitgrenze
        return self.s.read_until(b"\n")

    def kanal(self, k, ein):
        (self.soll.add if ein else self.soll.discard)(k)
        self._senden(bef_kanal(k, ein))
        if (k, bool(ein)) in TABELLE:
            self._senden(TABELLE[k, bool(ein)])

    def alle_aus(self):
        war = sorted(self.soll)
        self.soll.clear()
        if not self.rueck:
            # Ohne Rueckmeldung ist unbekannt, ob die Platine den Sammelbefehl versteht. Deshalb einzeln:
            # was an ist sofort, sonst (Verbinden, Scharfschalten, Ende) jeden Kanal
            if not war:
                self.s.timeout = 0.1            # 16 Kanaele muessen unter 2 s bleiben, sonst meldet die Seite einen Abriss
            for k in war or range(1, 17):
                self.kanal(k, False)
            self.s.timeout = 0.15
        self._senden(ALLE_AUS)
        try:
            rest = self.eingeschaltet() if self.rueck else {0}
        except OSError:
            rest = {0}
        if rest:                                # Sammelbefehl nicht verstanden: Fassung vom Haendler, dann einzeln
            self._senden(ALLE_AUS_TABELLE)
            for k in war if 0 in rest and self.rueck else rest - {0}:
                self.kanal(k, False)

    def eingeschaltet(self):
        if not self.rueck:                      # nur schauen, ob das USB-Geraet noch da ist
            self.s.in_waiting
            return set(self.soll)
        for _ in range(3):
            d = lies_status(self._senden(STATUS))
            if d is not None:
                return {n * 8 + b + 1 for n in (0, 1) for b in range(8) if d[n] >> b & 1}
        raise OSError("antwortet nicht, 12 V prüfen")

    def alles_aus_gemeldet(self):
        return not self.eingeschaltet()

    def zu(self):
        self.s.close()


class KleinePlatine:
    """8er-Platine vom Typ USBRelay8 (USB 16c0:05df), angesprochen ueber /dev/hidraw."""
    name = "USB"

    def __init__(self, rueck=True):
        self.rueck, self.soll = rueck, set()
        t = []
        for u in glob.glob("/sys/class/hidraw/*/device/uevent"):
            with open(u) as f:
                x = f.read()
            if ":000016C0:000005DF" in x.upper() and "USBRelay8" in x:
                t.append("/dev/" + u.split("/")[4])
        if len(t) != 1:
            raise OSError("nicht gefunden, USB-Kabel prüfen" if not t else "mehr als eine gefunden")
        self.pfad = t[0]
        self.fd = os.open(t[0], os.O_RDWR)

    def _befehl(self, a, b=0):
        os.write(self.fd, bytes([0, a, b, 0, 0, 0, 0, 0, 0]))

    def _zustand(self):
        b = bytearray(9)
        b[0] = 1
        fcntl.ioctl(self.fd, 3 << 30 | len(b) << 16 | ord("H") << 8 | 7, b)     # HIDIOCGFEATURE
        return b[7]                                                             # Bit 0 = Relais 1

    def kanal(self, k, ein):
        (self.soll.add if ein else self.soll.discard)(k)
        self._befehl(0xFF if ein else 0xFD, k)

    def alle_aus(self):
        self.soll.clear()
        self._befehl(0xFC)
        if not self.rueck or self._zustand():                     # falls die Firmware „alle aus“ nicht kennt
            for k in range(1, 9):
                self._befehl(0xFD, k)

    def eingeschaltet(self):
        if not self.rueck:
            os.stat(self.pfad)
            return set(self.soll)
        z = self._zustand()
        return {b + 1 for b in range(8) if z >> b & 1}

    def alles_aus_gemeldet(self):
        for _ in range(3):
            if not self.eingeschaltet():
                return True
            time.sleep(0.02)
        return False

    def zu(self):
        os.close(self.fd)


class Offline(Exception):
    pass


class Steckplatz:
    def __init__(self, name, ab, anzahl, bau):
        self.name, self.ab, self.bau = name, ab, bau
        self.kanaele = range(ab + 1, ab + anzahl + 1)
        self.p, self.grund, self.weg_seit = None, "", time.monotonic()


class Verbund:
    """Mehrere Platinen als durchgehende Kanaele. Faellt eine aus, laufen die anderen weiter;
    suche() verbindet sie von selbst wieder und schaltet sie dabei zuerst ab."""

    def __init__(self, cfg, lock=None):
        self.lock, self.beendet = lock or threading.RLock(), False
        self.show = False                       # waehrend der Show auch mit klemmendem Relais verbinden
        sim, art = cfg["simulation"], cfg["platinen"]
        self.plaetze = []
        if "16" in art:
            self.plaetze.append(Steckplatz("16er", 0, 16, Simulation if sim else
                                           lambda: Platine(cfg["schnittstelle"], cfg["baud"], cfg["rueckmeldung"])))
        if "8" in art:
            self.plaetze.append(Steckplatz("8er", PLATINEN[art] - 8, 8, Simulation if sim else lambda: KleinePlatine(cfg["rueckmeldung"])))
        self.suche()

    def suche(self):
        """Fehlende Platinen verbinden. Der langsame Teil laeuft ohne Sperre, die Show wartet nicht darauf."""
        for s in self.plaetze:
            if s.p or self.beendet:
                continue
            p = None
            try:
                p = s.bau()
                p.alle_aus()
                if p.eingeschaltet():
                    p.alle_aus()
                    if p.eingeschaltet() and not self.show:
                        raise OSError("ein Relais lässt sich nicht abschalten")
            except Exception as e:
                s.grund = str(e)
                if p:
                    self._schliesse(p)
                continue
            with self.lock:
                if self.beendet:
                    self._schliesse(p)
                else:
                    s.p, s.grund = p, ""

    def suche_dauernd(self):
        while not self.beendet:
            time.sleep(1)
            self.suche()

    @staticmethod
    def _schliesse(p):
        """Im Hintergrund: Schliessen kann bei gestoertem USB lange dauern, die Show wartet nicht darauf."""
        def zu():
            try:
                p.zu()
            except Exception:
                pass
        threading.Thread(target=zu, daemon=True).start()

    def platz(self, k):
        return next(s for s in self.plaetze if k in s.kanaele)

    def online(self, k):
        return self.platz(k).p is not None

    def irgendwas_online(self):
        return any(s.p for s in self.plaetze)

    def _ruf(self, s, was, *a):
        if not s.p:
            raise Offline(f"{s.name} offline")
        try:
            return getattr(s.p, was)(*a)
        except Exception as e:                  # Platine abgemeldet, suche() holt sie zurueck
            self._schliesse(s.p)
            s.p, s.grund, s.weg_seit = None, str(e), time.monotonic()
            raise Offline(f"{s.name} offline: {e}")

    def kanal(self, k, ein):
        s = self.platz(k)
        self._ruf(s, "kanal", k - s.ab, ein)

    def alle_aus(self):
        for s in self.plaetze:
            try:
                self._ruf(s, "alle_aus")
            except Offline:
                pass

    def eingeschaltet(self, s):
        return {s.ab + k for k in self._ruf(s, "eingeschaltet")}

    def noch_ein(self):
        """Bezieht sich auf die erreichbaren Platinen."""
        ein = set()
        for s in self.plaetze:
            try:
                ein |= self.eingeschaltet(s)
            except Offline:
                pass
        return ein

    def alles_aus_gemeldet(self):
        return not self.noch_ein()

    def zu(self):
        self.beendet = True
        for s in self.plaetze:
            if s.p:
                self._schliesse(s.p)
                s.p = None


class Meldekontakt:
    """Koppelrelais an Zuend- oder Steuerspannung: Schliesser zieht den GPIO ueber 1 kOhm nach GND."""
    CHIP = "/dev/gpiochip0"
    ANFRAGE, WERT = 0xC250B407, 0xC010B40E          # GPIO_V2_GET_LINE, GPIO_V2_LINE_GET_VALUES

    def __init__(self, gpio):
        b = bytearray(592)                          # struct gpio_v2_line_request
        struct.pack_into("<I", b, 0, gpio)
        b[256:265] = b"zuendpult"
        struct.pack_into("<Q", b, 288, 1 << 2 | 1 << 8)     # Eingang mit Pull-up
        struct.pack_into("<I", b, 560, 1)
        chip = os.open(self.CHIP, os.O_RDWR | os.O_CLOEXEC)
        try:
            fcntl.ioctl(chip, self.ANFRAGE, b)
        finally:
            os.close(chip)
        self.fd = struct.unpack_from("<i", b, 588)[0]

    def an(self):
        b = bytearray(struct.pack("<QQ", 0, 1))
        fcntl.ioctl(self.fd, self.WERT, b)
        return not b[0] & 1                         # Kontakt zu = GND = Spannung da


# ---------------------------------------------------------------- Ablauf
def liste(kanaele):
    return "Kanal " + ", ".join(map(str, sorted(kanaele)))


class Abgelehnt(Exception):
    code = 409


class NichtAngemeldet(Abgelehnt):
    code = 401


def zahl(v, a, b, was):
    try:
        v = float(v)
    except (TypeError, ValueError):
        raise Abgelehnt(was + ": keine gültige Zahl")
    if not a <= v <= b:          # faengt auch NaN ab
        raise Abgelehnt(f"{was}: erlaubt sind {a:g} bis {b:g}")
    return v


def pruefe_plan(p, kanaele):
    if not isinstance(p, list) or len(p) > kanaele:
        raise Abgelehnt(f"Der Plan passt nicht auf {kanaele} Kanäle")
    aus, belegt = [], set()
    for z in p:
        if not isinstance(z, dict):
            raise Abgelehnt("Plan ungültig")
        k = int(zahl(z.get("kanal"), 1, kanaele, "Kanal"))
        if k in belegt:
            raise Abgelehnt(f"Kanal {k} ist doppelt belegt")
        belegt.add(k)
        art = z.get("art")
        if art not in ("nach", "mit", "weiter"):
            raise Abgelehnt("Startart ungültig")
        aus.append({"kanal": k, "name": str(z.get("name") or f"Kanal {k}")[:80], "art": art,
                    "dauer": zahl(z.get("dauer"), 0, 900, "Laufzeit"),
                    "schuss": int(zahl(z.get("schuss") or 0, 0, 5000, "Schusszahl")),
                    "lunte": zahl(z.get("lunte") or 0, 0, 60, "Zündschnur"),
                    "fw": zahl(z.get("fw") or 0, 0, 900, "FWsim-Zeit"),
                    "orig": zahl(z.get("orig") or 0, 0, 900, "Originalzeit"),
                    "abstand": zahl(z.get("abstand", 0), -60 if art == "nach" else 0, 900, "Abstand")})
    return aus


def pruefe_name(n):
    n = " ".join(str(n or "").split())
    if not 1 <= len(n) <= 60:
        raise Abgelehnt("Bitte dem Plan einen Namen geben (höchstens 60 Zeichen)")
    return n


class Pult:
    """Jeder Zugriff auf Zustand und Platine laeuft unter self.lock."""

    def __init__(self, ordner):
        self.ordner = ordner
        self.lock = threading.RLock()
        self.cfg = {**STANDARD, **self._lade("config.json", {})}
        self.plaene = self._lade("plaene.json", None)       # Name -> Plan
        if self.plaene is None:                             # Uebernahme aus der Fassung mit nur einem Plan
            alt = self._lade("plan.json", [])
            self.plaene = {"Mein Plan": alt} if alt else {}
            if alt:
                self._speicher("plaene.json", self.plaene, True)
        self.planname = self.cfg.get("planname") or next(iter(self.plaene), "")
        try:
            self.plan = pruefe_plan(self.plaene.get(self.planname, []), self.kanaele)
        except Abgelehnt:
            self.plan, self.planname = [], ""
        self.gezuendet = set(self._lade("gezuendet.json", []))
        self.log = collections.deque(maxlen=300)
        self.zustand, self.meldung = "start", ""
        self.board = None
        self.lage = {}                    # "16er"/"8er" -> online, wie zuletzt gemeldet
        self.haengt = {}                  # Platine -> Kanaele, die beim Ausfall gerade ein waren
        self.im_hintergrund = False
        self.an = {}                      # Kanal -> Ausschaltzeit
        self.brennt = {}                  # Kanal -> (erster Schuss, Ende), geschätzt, nur Anzeige
        self.aus_noetig = True
        self.geprueft, self.pruef_ein, self.reihenfolge_gemeldet = 0.0, False, False
        self.klemmt = set()               # Kanaele, die sich waehrend der Show nicht abschalten lassen
        self.versagt, self.test_fehl = [], []      # Kanaele, deren Relais nicht angezogen hat
        self.token, self.funk = None, 0.0
        self.kontakt = dict.fromkeys(SPANNUNGEN)
        self.spannung = dict.fromkeys(SPANNUNGEN)           # True, False oder None = nicht lesbar
        self.wechsel = dict.fromkeys(SPANNUNGEN)
        self.schreiber, self.zu_schreiben = None, threading.Event()
        self.fehlversuche, self.sperre_bis = 0, 0.0
        self.seit = time.monotonic()
        self._reset_ablauf()

    @property
    def kanaele(self):
        return PLATINEN[self.cfg["platinen"]]

    # Dateien
    def _lade(self, n, sonst):
        """Liest die Datei; ist sie nach einem Stromausfall kaputt, die vorige Fassung."""
        for p in (os.path.join(self.ordner, n), os.path.join(self.ordner, n + ".alt")):
            try:
                with open(p, encoding="utf-8") as f:
                    return json.load(f)
            except FileNotFoundError:
                pass
            except ValueError:
                print("Datei beschädigt:", p, file=sys.stderr, flush=True)
        return sonst

    def _speicher(self, n, d, fest=False):
        p = os.path.join(self.ordner, n)
        with open(p + ".neu", "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
            if fest:                            # wirklich auf die SD-Karte, vorige Fassung aufheben
                f.flush()
                os.fsync(f.fileno())
        os.chmod(p + ".neu", 0o600)
        if fest and os.path.exists(p):
            os.replace(p, p + ".alt")
        os.replace(p + ".neu", p)
        if fest:                                # auch das Umbenennen, sonst fehlt nach Stromausfall der letzte Schuss
            o = os.open(self.ordner, os.O_RDONLY)
            try:
                os.fsync(o)
            finally:
                os.close(o)

    def _merke_gezuendet(self):
        """Schreibt im Hintergrund: eine langsame oder defekte SD-Karte darf das Zuenden nicht stoeren."""
        if self.schreiber is None:
            self.schreiber = threading.Thread(target=self._schreibe, daemon=True)
            self.schreiber.start()
        self.zu_schreiben.set()

    def _schreibe(self):
        while True:
            self.zu_schreiben.wait()
            self.zu_schreiben.clear()
            with self.lock:
                stand = sorted(self.gezuendet)
            try:
                self._speicher("gezuendet.json", stand, True)
            except OSError as e:
                print("Gezündete Kanäle nicht gespeichert:", e, file=sys.stderr, flush=True)

    def notiz(self, t):
        self.log.append([time.strftime("%H:%M:%S"), t])
        print(t, flush=True)

    def _reset_ablauf(self):
        self.zweitversuch = set()
        self.folge = []                   # Eintraege dieses Ablaufs, Wartendes rueckt ans Ende
        self.idx, self.start_letzter, self.ende_max = 0, None, None
        self.faellig, self.rest, self.test_k = None, None, 0
        self.abriss = None                # (Beginn, faellig), solange nur die Verbindung fehlt

    def _setze(self, z, m=""):
        self.zustand, self.meldung, self.seit = z, m, time.monotonic()

    def _sichern(self, grund):
        self.aus_noetig = True
        self._reset_ablauf()
        self._setze("sicher", grund)
        self.notiz("Gesichert: " + grund)

    def _fehler(self, t):
        self.aus_noetig = False
        self._reset_ablauf()
        self._setze("fehler", t)
        self.notiz("FEHLER: " + t)
        try:
            if self.board:
                self.board.alle_aus()
                if self.board.alles_aus_gemeldet():
                    self.an.clear()
        except Exception:
            pass

    # Ablauf
    def _verbinden(self):
        if self.board:
            self.board.alle_aus()
            self.board.zu()
        self.board = Verbund(self.cfg, self.lock)
        self.an.clear()
        self.lage, self.haengt = {}, {}
        self.klemmt.clear()
        self.aus_noetig = False
        if self.im_hintergrund:
            threading.Thread(target=self.board.suche_dauernd, daemon=True).start()
        self._reset_ablauf()
        self._setze("sicher", "Bereit")

    def _gleiche_platinen_ab(self):
        """Aenderungen protokollieren. Was auf einer verlorenen Platine ein war, laesst sich nicht abschalten."""
        for s in self.board.plaetze:
            da = s.p is not None
            if not da:
                ein = [k for k in self.an if k in s.kanaele]
                for k in ein:
                    del self.an[k]
                if ein:
                    self.haengt[s.name] = sorted(set(self.haengt.get(s.name, []) + ein))
            if self.lage.get(s.name) == da:
                continue
            self.lage[s.name] = da
            if da:
                self.haengt.pop(s.name, None)   # beim Verbinden wurde alles abgeschaltet und geprueft
                self.notiz(f"{s.name} online" + ("" if self.cfg["simulation"] else f" an {s.p.name}"))
            else:
                self.notiz(f"{s.name} offline: {s.grund}")

    def _zuenden(self, k, jetzt, warum, merken=True):
        self.an[k] = jetzt + 9e9      # schon vor dem Senden merken, damit es sicher wieder abgeschaltet wird
        try:
            self.board.kanal(k, True)
        except Offline:
            self._gleiche_platinen_ab()
            raise
        self.pruef_ein = True
        if k in self.versagt:
            self.versagt.remove(k)
        self.an[k] = time.monotonic() + (0.5 if not merken else self.cfg["impuls"])
        if merken:
            self.gezuendet.add(k)
            z = next((z for z in self.plan if z["kanal"] == k), {"lunte": 0, "dauer": 0})
            self.brennt[k] = (jetzt + z["lunte"], jetzt + z["lunte"] + z["dauer"])
            self._merke_gezuendet()
        self.notiz(f"Kanal {k} {warum}")

    def _kontrolle(self, jetzt):
        """Meldet jede Platine genau so viele Relais ein, wie es sein sollen?"""
        self.pruef_ein = False
        for s in self.board.plaetze:
            if s.p:
                try:
                    self._kontrolliere(s, jetzt)
                except Offline:
                    pass
        self.geprueft = time.monotonic()

    def _kontrolliere(self, s, jetzt):
        for k in self.klemmt:                   # weiter versuchen
            if k in s.kanaele:
                self.board.kanal(k, False)
        ist = self.board.eingeschaltet(s)
        self.klemmt -= {k for k in self.klemmt if k in s.kanaele and k not in ist}
        fest = {k for k in self.klemmt if k in s.kanaele}
        soll = {k for k in self.an if k in s.kanaele} | fest
        if len(ist) < len(soll):                # Befehl verloren? Einmal wiederholen
            for k in soll - fest:
                self.board.kanal(k, True)
            ist = self.board.eingeschaltet(s)
        elif len(ist) > len(soll):              # Aus-Befehl verloren? Einmal wiederholen
            for k in ist - soll:
                self.board.kanal(k, False)
            ist = self.board.eingeschaltet(s)
        if len(ist) > len(soll):
            zuviel = ist - soll
            if self.zustand not in SHOW:
                raise OSError("Relais lässt sich nicht abschalten: " + liste(zuviel))
            for k in sorted(zuviel):            # die Show geht weiter, danach wird es zum Fehler
                self.klemmt.add(k)
                self.notiz(f"Kanal {k} LÄSST SICH NICHT ABSCHALTEN")
                if k not in self.gezuendet and self.zustand != "test":
                    self.gezuendet.add(k)       # hat Spannung bekommen, also gilt er als gezuendet
                    self.brennt.setdefault(k, (jetzt, jetzt + next(
                        (z["dauer"] for z in self.plan if z["kanal"] == k), 0)))
                    self._merke_gezuendet()
            return
        n = len(soll) - len(ist)
        if n:
            fehlt = sorted(soll - ist)
            for k in fehlt if len(fehlt) == n else [k for k in self.an if k in soll][-n:]:
                self._nicht_geschaltet(k, jetzt)
        elif ist != soll and not self.reihenfolge_gemeldet:
            self.reihenfolge_gemeldet = True
            self.notiz(f"Hinweis: geschaltet {sorted(soll)}, Platine meldet {sorted(ist)}")

    def _nicht_geschaltet(self, k, jetzt):
        self.an.pop(k, None)
        self.brennt.pop(k, None)
        try:
            self.board.kanal(k, False)
        except Offline:
            pass
        self.notiz(f"Kanal {k} HAT NICHT GESCHALTET")
        if self.zustand == "test":
            self.test_fehl.append(k)
            return
        self.gezuendet.discard(k)
        self._merke_gezuendet()
        self.versagt.append(k)
        if self.zustand in ("laeuft", "pause"):     # nicht auf eine Batterie warten, die gar nicht brennt
            self.start_letzter = jetzt
            self.ende_max = max([jetzt] + [e for _, e in self.brennt.values()])
            z = next((z for z in self.plan if z["kanal"] == k), None)
            if z and self.zustand == "laeuft" and k not in self.zweitversuch:
                self.zweitversuch.add(k)            # am Ende noch einmal versuchen
                self.folge.append({**z, "art": "nach", "abstand": 0})
            self._plane(jetzt)
            if self.zustand == "pause":
                self._pause_ab = jetzt
                self.rest = None if self.faellig is None else self.faellig - jetzt

    def _plane(self, jetzt):
        """Zeitpunkt des naechsten Eintrags berechnen. Gerechnet wird mit dem ersten Schuss,
        gezuendet wird also um die Zuendschnurzeit frueher."""
        while self.idx < len(self.folge) and self.folge[self.idx]["kanal"] in self.gezuendet:
            self.notiz(f"Kanal {self.folge[self.idx]['kanal']} schon gezündet, übersprungen")
            self.idx += 1
        self.faellig = None
        if self.idx >= len(self.folge):
            return
        z = self.folge[self.idx]
        if self.start_letzter is None:
            self.faellig = jetzt + self.cfg["vorlauf"]
        elif z["art"] == "nach":
            self.faellig = max(jetzt, self.ende_max + z["abstand"] - z["lunte"])
        elif z["art"] == "mit":
            self.faellig = max(jetzt, self.start_letzter + z["abstand"] - z["lunte"])

    def _naechster(self, jetzt):
        z = self.folge[self.idx]
        self._zuenden(z["kanal"], jetzt, "gezündet: " + z["name"])
        self.start_letzter = jetzt + z["lunte"]
        self.ende_max = max(self.ende_max or 0, self.start_letzter + z["dauer"])
        self.idx += 1
        self._plane(jetzt)

    def _platine_fehlt(self, jetzt):
        """Der naechste Kanal haengt an einer Platine, die gerade weg ist. Die Show geht mit den anderen weiter."""
        z = self.folge[self.idx]
        s = self.board.platz(z["kanal"])
        if jetzt - s.weg_seit > 3 and any(
                x["kanal"] not in self.gezuendet and self.board.online(x["kanal"]) for x in self.folge[self.idx + 1:]):
            self.notiz(f"Kanal {z['kanal']} zurückgestellt, {s.name} offline")
            self.folge.append({**z, "art": "nach", "abstand": 0})
            self.idx += 1
            if self.start_letzter is None:
                self.start_letzter = self.ende_max = jetzt
            self._plane(jetzt)
        elif jetzt - max(self.faellig, s.weg_seit) > self.cfg["nachsicht"]:
            if self.board.irgendwas_online():
                self._fertig()                  # alles andere ist gezuendet
            else:
                self._pausieren(jetzt, "Alle Platinen zu lange offline")

    def _fertig(self):
        offen = [z["kanal"] for z in self.plan if z["kanal"] not in self.gezuendet]
        self._sichern("Ablauf fertig" + (", nicht gezündet: " + liste(offen) if offen else ""))

    def _pausieren(self, jetzt, grund):
        self.rest = None if self.faellig is None else max(0.0, self.faellig - jetzt)
        self._pause_ab, self.abriss = jetzt, None
        self._setze("pause", grund)
        self.notiz("Pause: " + grund)

    def tick(self):
        with self.lock:
            try:
                self._tick(time.monotonic())
            except Exception as e:
                self._fehler(f"{e} – Schlüssel abziehen!" if not self.cfg["simulation"] else str(e))

    def _lies_spannungen(self, jetzt):
        """Meldekontakte, 1 s entprellt. Reine Anzeige: haelt nie etwas an und sperrt nichts."""
        for m, (gpio, name, _) in SPANNUNGEN.items():
            if not self.cfg[m]:
                continue
            try:
                if self.kontakt[m] is None:
                    self.kontakt[m] = Meldekontakt(gpio)
                roh = self.kontakt[m].an()
            except OSError as e:
                self.kontakt[m], roh = None, None
                if self.spannung[m] is not None:
                    self.notiz(f"{name}: Meldung nicht lesbar: {e}")
            if roh == self.spannung[m]:
                self.wechsel[m] = None
            elif self.wechsel[m] is None or self.wechsel[m][0] != roh:
                self.wechsel[m] = (roh, jetzt)
            elif jetzt - self.wechsel[m][1] >= 1:
                self.spannung[m], self.wechsel[m] = roh, None
                self.notiz(f"{name} da" if roh else f"{name} nicht mehr gemeldet")

    def _tick(self, jetzt):
        self._lies_spannungen(jetzt)
        if self.zustand == "start":
            return self._verbinden()
        self.board.show = self.zustand in SHOW
        self._gleiche_platinen_ab()
        if self.zustand == "fehler":
            if self.an and jetzt - self.seit > 1:          # weiter versuchen abzuschalten
                self.seit = jetzt
                self.board.alle_aus()
                if self.board.alles_aus_gemeldet():
                    self.an.clear()
            return
        if self.aus_noetig:
            self.board.alle_aus()
            self.an.clear()
            if not self.board.alles_aus_gemeldet():
                self.board.alle_aus()
                fest = self.board.noch_ein()
                if fest:
                    raise OSError("Relais lässt sich nicht abschalten: " + liste(fest))
            self.klemmt.clear()
            self.aus_noetig = False
        weg = [k for k, t in self.an.items() if t <= jetzt]
        for k in weg:
            try:
                self.board.kanal(k, False)
                del self.an[k]
            except Offline:
                self._gleiche_platinen_ab()
            self.geprueft = jetzt
        if weg and not self.an:
            self._kontrolle(jetzt)

        if self.zustand in ("sicher", "scharf", "laeuft", "pause", "test"):
            bald = self.faellig - jetzt if self.zustand == "laeuft" and self.faellig is not None else 9
            if (self.pruef_ein and bald > 0.06) or (jetzt - self.geprueft > 1 and bald > 0.5):
                self._kontrolle(jetzt)

        still = jetzt - self.funk > self.cfg["funkstille"]
        if self.zustand == "pruefen":
            self.board.alle_aus()
            if not self.board.alles_aus_gemeldet():
                raise OSError("Relaisprüfung fehlgeschlagen")
            if not self.board.irgendwas_online():
                return self._sichern("Keine Platine online")
            self._setze("scharf", "Scharf")
            self.notiz("SCHARF geschaltet")
        elif self.zustand == "laeuft":
            if still:
                self._pausieren(jetzt, "Verbindung zum Bediengerät verloren")
                self.abriss = (jetzt, self.faellig)
            elif self.idx >= len(self.folge):
                if not self.an:
                    self._fertig()
            elif self.faellig is not None and jetzt >= self.faellig:
                if self.board.online(self.folge[self.idx]["kanal"]):
                    try:
                        self._naechster(jetzt)
                    except Offline:
                        pass                    # bleibt faellig, siehe _platine_fehlt
                else:
                    self._platine_fehlt(jetzt)
        elif self.zustand == "test":
            if still:
                self._sichern("Verbindung im Test verloren")
            elif not self.an:
                self.test_k += 1
                if self.test_k > self.kanaele:
                    self._sichern("Lampentest fertig" + (", nicht geschaltet: Kanal " + ", ".join(map(str, self.test_fehl))
                                                         if self.test_fehl else ", alle Relais gemeldet" if self.cfg["rueckmeldung"]
                                                         else ", ohne Rückmeldung: selbst kontrollieren"))
                else:
                    try:
                        self._zuenden(self.test_k, jetzt, "Lampentest", merken=False)
                    except Offline:
                        self.test_fehl.append(self.test_k)
        elif self.abriss and not still:
            # Kurzer Abriss: im urspruenglichen Zeitplan weiter, Verpasstes nach 2 s nachholen
            (seit, faellig), self.abriss = self.abriss, None
            if jetzt - seit <= self.cfg["nachsicht"]:
                self.faellig = None if faellig is None else max(faellig, jetzt + 2.0)
                self._setze("laeuft")
                self.notiz(f"Verbindung nach {jetzt - seit + self.cfg['funkstille']:.0f} s wieder da, Ablauf läuft weiter")
        elif self.zustand == "scharf" and jetzt - self.funk > 60:      # Pause bleibt Pause
            self._sichern("60 Sekunden keine Verbindung")

    def schleife(self, ende):
        self.im_hintergrund = True
        while not ende.is_set():
            self.tick()
            melde_systemd("WATCHDOG=1")
            ende.wait(0.02)

    # Bedienung (HTTP)
    def anmelden(self, d):
        jetzt = time.monotonic()
        if jetzt < self.sperre_bis:
            raise Abgelehnt("Zu viele falsche PINs, bitte 30 Sekunden warten")
        self._pin(d)
        if self.zustand == "test":
            self._sichern("Bedienung von anderem Gerät übernommen")
        self.token, self.funk = secrets.token_hex(16), jetzt
        self.notiz("Bedienung angemeldet")
        return {"token": self.token}

    def _pin(self, d):
        if not self.cfg["pin"]:
            return
        if not hmac.compare_digest(str(d.get("pin", "")).encode(), str(self.cfg["pin"]).encode()):
            self.fehlversuche += 1
            if self.fehlversuche >= 5:
                self.fehlversuche, self.sperre_bis = 0, time.monotonic() + 30
            raise Abgelehnt("PIN falsch")
        self.fehlversuche = 0

    def _plaene(self, neu):
        self._speicher("plaene.json", neu, True)
        self.plaene = neu

    def _oeffne(self, name, plan):
        self.plan, self.planname, self.cfg["planname"] = plan, name, name
        self._speicher("config.json", self.cfg, True)

    def _nur(self, *z):
        if self.zustand not in z:
            raise Abgelehnt("Im Zustand „" + self.zustand + "“ nicht möglich")

    def befehl(self, was, d):
        jetzt = time.monotonic()
        if self.zustand == "pause" and was != "plaene_holen":
            self.abriss = None                # der Bediener entscheidet selbst
        if was == "stopp":                       # darf jeder im Netz, ohne PIN
            if self.zustand not in ("start", "fehler"):
                self._sichern("STOPP gedrückt")
        elif was == "scharf":
            self._nur("sicher")
            if jetzt < self.sperre_bis:
                raise Abgelehnt("Zu viele falsche PINs, bitte 30 Sekunden warten")
            self._pin(d)
            if not self.board.irgendwas_online():
                raise Abgelehnt("Keine Platine online")
            self._setze("pruefen", "Prüfe Relais")
        elif was == "start":
            self._nur("scharf")
            if not self.cfg["automatik"]:
                raise Abgelehnt("Im Handbetrieb gibt es keinen Ablauf")
            self._reset_ablauf()
            self.folge = list(self.plan)
            self._plane(jetzt)
            if self.idx >= len(self.folge):
                raise Abgelehnt("Kein offener Eintrag im Plan")
            self._setze("laeuft")
            self.notiz("Ablauf gestartet")
        elif was == "pause":
            self._nur("laeuft")
            self._pausieren(jetzt, "Pause gedrückt")
        elif was == "fortsetzen":
            self._nur("pause")
            v = jetzt - self._pause_ab
            if self.start_letzter is not None:
                self.start_letzter += v
                self.ende_max += v
            if self.idx < len(self.folge) and self.folge[self.idx]["kanal"] in self.gezuendet:
                self._plane(jetzt)               # waehrend der Pause von Hand gezuendet
                if self.faellig is not None:
                    self.faellig = max(self.faellig, jetzt + 2.0)
            elif self.rest is not None:
                self.faellig = jetzt + max(self.rest, 2.0)
            self._setze("laeuft")
            self.notiz("Fortgesetzt")
        elif was == "weiter":
            self._nur("laeuft")
            if d.get("kanal") != (self.folge[self.idx]["kanal"] if self.idx < len(self.folge) else None):
                raise Abgelehnt("Der nächste Kanal hat inzwischen gewechselt")
            self.faellig = jetzt
        elif was == "ueberspringen":
            self._nur("laeuft", "pause")
            if self.idx >= len(self.folge) or d.get("kanal") != self.folge[self.idx]["kanal"]:
                raise Abgelehnt("Der nächste Kanal hat inzwischen gewechselt")
            self.notiz(f"Kanal {d['kanal']} von Hand übersprungen")
            self.idx += 1
            bezug = self._pause_ab if self.zustand == "pause" else jetzt
            self._plane(bezug)
            if self.zustand == "pause":
                self.rest = None if self.faellig is None else self.faellig - bezug
        elif was == "hand":
            self._nur("scharf", "pause")
            k = int(zahl(d.get("kanal"), 1, self.kanaele, "Kanal"))
            if k in self.gezuendet:
                raise Abgelehnt(f"Kanal {k} ist schon gezündet")
            self.seit = jetzt
            try:
                self._zuenden(k, jetzt, "von Hand gezündet")
            except Offline as e:
                raise Abgelehnt(f"Kanal {k} nicht gezündet, {e}")
            if self.zustand == "pause":          # Restzeit ab dieser Batterie neu rechnen
                self.start_letzter, ende = self.brennt[k]
                self.ende_max = max(self.ende_max or 0, ende)
                self._pause_ab = jetzt
                self._plane(jetzt)
                self.rest = None if self.faellig is None else self.faellig - jetzt
        elif was == "lampentest":
            self._nur("scharf")
            self.test_k, self.test_fehl = 0, []
            self._setze("test", "Lampentest")
        elif was == "modus":
            self._nur("sicher", "scharf")
            self.cfg["automatik"] = bool(d.get("automatik"))
            self._speicher("config.json", self.cfg, True)
            self.notiz("Betriebsart: " + ("Automatik" if self.cfg["automatik"] else "Von Hand"))
        elif was == "neu":
            self._nur("sicher")
            self.gezuendet.clear()
            self.brennt.clear()
            self.versagt.clear()
            self._merke_gezuendet()
            self.notiz("Alle Kanäle als neu geladen markiert")
        elif was == "plan":
            self._nur("sicher")
            name, alt = pruefe_name(d.get("name")), d.get("alt")
            plan = pruefe_plan(d.get("plan"), self.kanaele)
            if name != alt and name in self.plaene:
                raise Abgelehnt(f"Einen Plan „{name}“ gibt es schon. Bitte anders nennen.")
            if alt not in self.plaene and len(self.plaene) >= 50:
                raise Abgelehnt("Mehr als 50 Pläne gehen nicht. Bitte einen löschen.")
            self._plaene({name if n == alt else n: p for n, p in self.plaene.items()} | {name: plan})
            self._oeffne(name, plan)
        elif was == "plan_oeffnen":
            self._nur("sicher")
            if d.get("name") not in self.plaene:
                raise Abgelehnt("Diesen Plan gibt es nicht mehr")
            self._oeffne(d["name"], pruefe_plan(self.plaene[d["name"]], self.kanaele))
        elif was == "plan_loeschen":
            self._nur("sicher")
            if d.get("name") not in self.plaene:
                raise Abgelehnt("Diesen Plan gibt es nicht mehr")
            self._plaene({n: p for n, p in self.plaene.items() if n != d["name"]})
            if d["name"] == self.planname:
                self._oeffne("", [])
        elif was == "plaene_holen":
            return {"plaene": [{"name": n, "plan": p} for n, p in self.plaene.items()]}
        elif was == "plaene_laden":
            self._nur("sicher")
            neu, namen = dict(self.plaene), []
            if not isinstance(d.get("plaene"), list) or not d["plaene"]:
                raise Abgelehnt("In der Datei ist kein Plan")
            for x in d["plaene"]:
                if not isinstance(x, dict):
                    raise Abgelehnt("Das ist keine Plan-Datei vom Zündpult")
                grund = name = pruefe_name(x.get("name"))
                plan, n = pruefe_plan(x.get("plan"), max(PLATINEN.values())), 2
                while name in neu and neu[name] != plan:        # nie einen vorhandenen Plan ueberschreiben
                    name, n = f"{grund[:54]} ({n})", n + 1
                neu[name] = plan
                namen.append(name)
            if len(neu) > 50:
                raise Abgelehnt("Mehr als 50 Pläne gehen nicht. Bitte einen löschen.")
            self._plaene(neu)
            if len(namen) == 1:
                self._oeffne(namen[0], pruefe_plan(neu[namen[0]], self.kanaele))
            return {"namen": namen}
        elif was == "einstellungen":
            self._nur("sicher", "fehler")
            pl = str(d.get("platinen", self.cfg["platinen"]))
            if pl not in PLATINEN:
                raise Abgelehnt("Platinen ungültig")
            if any(z["kanal"] > PLATINEN[pl] for z in self.plan):
                raise Abgelehnt(f"Der Plan nutzt Kanäle über {PLATINEN[pl]}. Bitte zuerst den Plan ändern.")
            neu = {**self.cfg, "platinen": pl, **{m: bool(d.get(m, self.cfg[m])) for m in SPANNUNGEN}, "simulation": bool(d.get("simulation")),
                   "rueckmeldung": bool(d.get("rueckmeldung", self.cfg["rueckmeldung"])),
                   "impuls": zahl(d.get("impuls"), 0.1, 5, "Zündimpuls"),
                   "vorlauf": zahl(d.get("vorlauf"), 0, 60, "Vorlauf"),
                   "schnittstelle": str(d.get("schnittstelle") or "auto")[:60],
                   "baud": int(zahl(d.get("baud"), 1200, 115200, "Baudrate"))}
            self.cfg = neu
            self._speicher("config.json", neu, True)
            self._setze("start", "Verbinde")
        elif was == "quittieren":
            self._nur("fehler")
            self._setze("start", "Prüfe neu")
        else:
            raise Abgelehnt("Unbekannter Befehl")
        return {}

    def status(self, token):
        jetzt = time.monotonic()
        ich = self.ist_bediener(token)
        if ich:
            self.funk = jetzt
        rest = (self.rest if self.zustand == "pause" else
                None if self.faellig is None else max(0.0, self.faellig - jetzt))
        s = {"zustand": self.zustand, "meldung": self.meldung, "ich": ich, "plan": self.plan, "planname": self.planname,
             "plaene": [[n, len(p)] for n, p in self.plaene.items()], "idx": self.idx,
             "rest": rest, "an": sorted(self.an), "gezuendet": sorted(self.gezuendet), "log": list(self.log)[-40:],
             "simulation": self.cfg["simulation"], "test_k": self.test_k,
             "versagt": self.versagt[:], "klemmt": sorted(self.klemmt), "pin": bool(self.cfg["pin"]), "frei": not self.token or jetzt - self.funk > 5,
             "automatik": self.cfg["automatik"], "kanaele": self.kanaele, 
             "platinen": [[s.name, None if self.cfg["simulation"] else s.p is not None, s.grund,
                           s.kanaele[0], s.kanaele[-1]] for s in self.board.plaetze] if self.board else [],
             "haengt": sorted(k for ks in self.haengt.values() for k in ks),
             "naechster": self.folge[self.idx]["kanal"] if self.idx < len(self.folge) else None,
             "folge": [z["kanal"] for z in self.folge[self.idx:]],
             "spannungen": [[n, self.spannung[m], u] for m, (_, n, u) in SPANNUNGEN.items() if self.cfg[m]], "vorlauf": self.cfg["vorlauf"],
             "brennt": [[k, e - jetzt, max(0, s - jetzt)] for k, (s, e) in self.brennt.items() if e > jetzt]}
        if ich:
            s["cfg"] = {k: self.cfg[k] for k in ("platinen", "rueckmeldung", "meldung24", "meldung12", "simulation", "impuls", "vorlauf", "schnittstelle", "baud")}
        return s

    def ist_bediener(self, t):
        return bool(self.token and t and hmac.compare_digest(self.token.encode(), t.encode()))


# ---------------------------------------------------------------- Webserver
def macher(pult):
    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        timeout = 20

        def _aus(self, code, inhalt, typ="application/json"):
            if not isinstance(inhalt, bytes):
                inhalt = json.dumps(inhalt, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", typ + "; charset=utf-8")
            self.send_header("Content-Length", str(len(inhalt)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(inhalt)

        def do_GET(self):
            p = self.path.split("?")[0]
            if p == "/api/status":
                with pult.lock:
                    s = pult.status(self.headers.get("X-Token"))
                return self._aus(200, s)
            dateien = {"/": ("index.html", "text/html"), "/batterien.json": ("batterien.json", "application/json"),
                       "/drucken": ("drucken.html", "text/html")}
            if p not in dateien:
                return self._aus(404, {"fehler": "Nicht gefunden"})
            with open(os.path.join(HIER, dateien[p][0]), "rb") as f:
                self._aus(200, f.read(), dateien[p][1])

        def do_POST(self):
            try:
                n = int(self.headers.get("Content-Length") or 0)
                if not 0 <= n <= 1000000:
                    raise ValueError
                d = json.loads(self.rfile.read(n) or b"{}")
                if not isinstance(d, dict):
                    raise ValueError
            except ValueError:
                self.close_connection = True
                return self._aus(400, {"fehler": "Ungültige Anfrage"})
            # Eigener Kopf noetig: fremde Webseiten koennen so nichts ausloesen
            if self.headers.get("X-Zuendpult") != "1" or not self.path.startswith("/api/"):
                return self._aus(403, {"fehler": "Nicht erlaubt"})
            was = self.path[5:]
            try:
                with pult.lock:
                    if was == "anmelden":
                        r = pult.anmelden(d)
                    elif was != "stopp" and not pult.ist_bediener(self.headers.get("X-Token")):
                        raise NichtAngemeldet("Bitte zuerst die Bedienung übernehmen")
                    else:
                        r = pult.befehl(was, d)
                self._aus(200, r)
            except Abgelehnt as e:
                self._aus(e.code, {"fehler": str(e)})
            except (BrokenPipeError, ConnectionResetError, TimeoutError):
                self.close_connection = True
            except OSError as e:
                self._aus(500, {"fehler": f"Speichern auf der SD-Karte fehlgeschlagen: {e}"})
            except Exception as e:
                self._aus(400, {"fehler": f"Ungültige Anfrage: {e}"})

        def log_message(self, *a):
            pass
    return H


def melde_systemd(t):
    a = os.environ.get("NOTIFY_SOCKET")
    if a:
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as s:
                s.sendto(t.encode(), "\0" + a[1:] if a[0] == "@" else a)
        except OSError:
            pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--daten", default=os.path.join(HIER, "daten"))
    ap.add_argument("--port", type=int)
    ap.add_argument("--alles-aus", action="store_true", help="nur alle Relais abschalten und beenden")
    a = ap.parse_args()
    os.makedirs(a.daten, exist_ok=True)
    pult = Pult(a.daten)
    if a.alles_aus:
        if not pult.cfg["simulation"]:
            Verbund(pult.cfg)                       # schaltet jede erreichbare Platine beim Verbinden ab
        return
    ende = threading.Event()
    ThreadingHTTPServer.handle_error = lambda *_: None      # abgerissene Verbindungen nicht protokollieren
    srv = ThreadingHTTPServer(("0.0.0.0", a.port or pult.cfg["port"]), macher(pult))
    srv.daemon_threads = True
    for s in (signal.SIGTERM, signal.SIGINT):
        signal.signal(s, lambda *_: ende.set())
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    melde_systemd("READY=1")
    pult.schleife(ende)
    try:
        if pult.board:
            pult.board.alle_aus()
    except Exception as e:
        print("Abschalten beim Beenden fehlgeschlagen:", e, file=sys.stderr)


if __name__ == "__main__":
    main()
