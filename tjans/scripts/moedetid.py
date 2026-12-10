#!/usr/bin/env python3
# sti: tjans/scripts/moedetid.py
"""
Mødetid på Dame 1's kampe i Holdsport.

Ved hver kørsel regner robotten mødetid og mødested ud for Dame 1's kommende kampe i Volleyball
Danmarks kampprogram og skriver dem i kampens aktivitet i Holdsport (felterne Mødetid og Mødested):
  - hjemmekampe: ved hallen 1½ time før kampstart
  - udekampe i Jylland og på Fyn: afgang fra Aalborg Katedralskole, så I er ved hallen 1½ time før
  - udekampe på Sjælland: afgang fra Hjulmagervej 30 til den seneste færge Aarhus–Odden, der
    giver mindst 1 time ved hallen før kampstart
  - søndag efter en lørdag på Sjælland (I har overnattet): ved hallen 1½ time før
Regler, afgangssteder og Molslinjens sejlplan står i data/moedetid.json. Køretiderne kommer fra
OpenStreetMap (OSRM) med et par minutter oveni, og mødetiden rundes ned til hele 5 minutter.

Robotten skriver kun, når mødetiden skal ændres – fx fordi kampen er flyttet. Står der en anden
mødetid i Holdsport, end robotten selv skrev sidst, har nogen rettet den i hånden. Den lader
robotten være og skriver det på tjansesiden. Skrivningen slås fra med MOEDETID i indstillinger.py.
"""

import json, os, re, sys, time, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

DK, UTC = ZoneInfo("Europe/Copenhagen"), timezone.utc
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))     # tjans/
OSRM = os.environ.get("OSRM_URL", "https://router.project-osrm.org").rstrip("/")
NOMINATIM = "https://nominatim.openstreetmap.org/search"
UA = "aalborg-volley-tjans/1.0 (+https://github.com/Brebnhi/Brebnhi.github.io)"
RUTE_GYLDIG = timedelta(days=60)      # så længe genbruges en køretid
MAKS_SKRIV = 15                       # højst så mange kampe rettes pr. kørsel
UGEDAGE = ("man", "tir", "ons", "tor", "fre", "lør", "søn")
POSTNR_RE = re.compile(r"^(\d{4})\s+(\S.*)$")
KL_RE = re.compile(r"(\d{1,2})[:.](\d{2})")
RESULTAT_RE = re.compile(r"\s+\d{1,2}\s*-\s*\d{1,2}(\s*\(.*\))?\s*$")


# ------------------------------------------------------------------ små hjælpere

def indstillinger(rod=ROOT):
    return json.load(open(os.path.join(rod, "data", "moedetid.json"), encoding="utf-8"))


def adresse_af(linjer):
    """Adressen i Volleyball Danmarks beskrivelse af en kamp:
    ['Volleyligaen Kvinder VLK', 'Runde 15', 'Kampnr 149262', 'Hvidovre VK - Aalborg Volleyball',
     'Frihedens Idrætscenter', 'Hvidovrevej 446', '2650 Hvidovre', '27-02-2027 11:30']
    -> {'gade': 'Hvidovrevej 446', 'postnr': '2650', 'by': 'Hvidovre'}. Tom, hvis der ingen er."""
    linjer = [str(l).strip() for l in linjer if str(l).strip()]
    for i, l in enumerate(linjer):
        m = POSTNR_RE.match(l)
        if m and i > 0:
            return {"gade": re.sub(r"\s+", " ", linjer[i - 1]), "postnr": m.group(1),
                    "by": m.group(2).strip()}
    return {}


def sjaelland(postnr):
    """Øst for Storebælt (postnumre 1000-4999) – men ikke Bornholm."""
    try:
        n = int(str(postnr).strip())
    except (TypeError, ValueError):
        return False
    return 1000 <= n <= 4999 and not 3700 <= n <= 3799


def ned(dt, minutter):
    """Rund ned til hele minutter (5: 07:38 -> 07:35)."""
    dt = dt.replace(second=0, microsecond=0)
    return dt - timedelta(minutes=dt.minute % max(1, int(minutter)))


def kl(dt):
    return dt.strftime("%H:%M")


def klokken(v):
    """Holdsports mødetid som 'TT:MM' – den kan komme som '07:35', '07:35:00' eller et tidsstempel."""
    s = str(v or "").strip()
    if not s:
        return ""
    if "T" in s and len(s) >= 16:
        try:
            d = datetime.fromisoformat(s.replace("Z", "+00:00"))
            if d.tzinfo is None:
                d = d.replace(tzinfo=DK)
            return d.astimezone(DK).strftime("%H:%M")
        except ValueError:
            pass
    m = KL_RE.search(s)
    return f"{int(m.group(1)):02d}:{m.group(2)}" if m else s


def afgange(dato, cfg):
    """Molslinjens afgange Aarhus–Odden på datoen ('TT:MM', sorteret) – None, hvis sejlplanen i
    data/moedetid.json ikke dækker dagen."""
    f = cfg.get("faerge") or {}
    iso = dato.isoformat()
    if (f.get("datoer") or {}).get(iso):
        return sorted(f["datoer"][iso])
    dag = UGEDAGE[dato.weekday()]
    for p in f.get("sejlplan") or []:
        if str(p.get("fra", "")) <= iso <= str(p.get("til", "")):
            tider = (p.get("afgange") or {}).get(dag)
            if tider:
                return sorted(tider)
    return None


def _hent_json(url, pause=0.0):
    if pause:
        time.sleep(pause)                       # OSRM og Nominatim beder om højst ét kald i sekundet
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def osrm_minutter(fra, til):
    """Køretid i bil (minutter) fra OpenStreetMap."""
    url = (f"{OSRM}/route/v1/driving/{float(fra['lon']):.6f},{float(fra['lat']):.6f};"
           f"{float(til['lon']):.6f},{float(til['lat']):.6f}?overview=false")
    d = _hent_json(url, pause=1.1)
    if d.get("code") != "Ok" or not d.get("routes"):
        raise ValueError(f"OSRM fandt ingen rute ({d.get('code')})")
    return float(d["routes"][0]["duration"]) / 60


def nominatim(adresse, sted):
    """Koordinater til en hal: først gade + postnummer, så hallens navn, så postnummeret."""
    forsoeg = []
    if adresse.get("gade") and adresse.get("postnr"):
        forsoeg.append(("adresse", {"street": adresse["gade"], "postalcode": adresse["postnr"],
                                    "city": adresse.get("by", "")}))
    if sted and adresse.get("postnr"):
        forsoeg.append(("hallen", {"q": f"{sted}, {adresse['postnr']} {adresse.get('by', '')}"}))
    if adresse.get("postnr"):
        forsoeg.append(("postnummer", {"postalcode": adresse["postnr"]}))
    for praecision, q in forsoeg:
        q = {**q, "countrycodes": "dk", "format": "jsonv2", "limit": "1"}
        svar = _hent_json(f"{NOMINATIM}?{urllib.parse.urlencode(q)}", pause=1.1)
        if svar:
            return {"lat": float(svar[0]["lat"]), "lon": float(svar[0]["lon"]),
                    "praecision": praecision}
    raise ValueError("OpenStreetMap kunne ikke finde adressen")


class Koeretider:
    """Køretider (minutter) mellem to punkter – gemt i historikken, så de ikke hentes hver gang."""

    def __init__(self, gemt, nu, hent=None):
        self.nu, self.hent, self.fejl = nu, hent or osrm_minutter, []
        self.gemt, self.gamle = {}, {}
        for k, v in (gemt or {}).items():
            try:
                alder = nu - datetime.fromisoformat(v["tid"])
                float(v["min"])
            except (KeyError, TypeError, ValueError):
                continue
            (self.gemt if alder < RUTE_GYLDIG else self.gamle)[k] = v

    def __call__(self, fra, til):
        n = f"{float(fra['lat']):.5f},{float(fra['lon']):.5f}|{float(til['lat']):.5f},{float(til['lon']):.5f}"
        if n in self.gemt:
            return self.gemt[n]["min"]
        try:
            m = float(self.hent(fra, til))
        except Exception as e:                  # noqa: BLE001
            if n in self.gamle:                 # en gammel køretid er bedre end ingen
                self.gemt[n] = self.gamle[n]
                return self.gemt[n]["min"]
            self.fejl.append(str(e))            # så får kampen ingen mødetid i denne kørsel
            return None
        self.gemt[n] = {"min": round(m, 1), "tid": self.nu.isoformat()}
        return self.gemt[n]["min"]


class Steder:
    """Koordinater til hallerne – faste i data/moedetid.json, ellers fra OpenStreetMap (gemt)."""

    def __init__(self, gemt, cfg, find=None):
        self.faste = {k: v for k, v in (cfg.get("steder") or {}).items() if isinstance(v, dict)}
        self.gemt = {k: v for k, v in (gemt or {}).items() if isinstance(v, dict) and "lat" in v}
        self.find, self.fejl = find or nominatim, []

    def __call__(self, kamp):
        sted, adr = kamp.get("sted") or "", kamp.get("adresse") or {}
        if sted in self.faste:
            return self.faste[sted]
        n = "|".join([sted, adr.get("gade", ""), adr.get("postnr", ""), adr.get("by", "")])
        if n not in self.gemt:
            try:
                self.gemt[n] = self.find(adr, sted)
            except Exception as e:              # noqa: BLE001
                self.fejl.append(f"{sted}: {e}")
                return None
        return self.gemt[n]


# ------------------------------------------------------------------ mødetiderne

def _plan(kamp, start, **felter):
    p = {"kampnr": kamp.get("kampnr", ""), "kamp": f"{kamp.get('hjemme', '')} - {kamp.get('ude', '')}",
         "start": start.strftime("%Y-%m-%d %H:%M"), "sted": kamp.get("sted", ""),
         "type": "", "moedetid": "", "moedested": "", "faerge": "", "ved_hallen": "",
         "foer_kamp": None, "advarsel": "", "fejl": ""}
    p.update(felter)
    return p


def planer(kampe, cfg, koeretid, steder, nu):
    """Mødetid og mødested til hver af holdets kommende kampe.
    kampe:    holdets kampe fra kampprogrammet – {kampnr, start, hjemme, ude, sted, adresse,
              hjemmekamp} (start med tidszone)
    koeretid: (fra, til) -> minutter eller None;  steder: kamp -> {lat, lon} eller None"""
    foer = int(cfg.get("ved_hallen_foer", 90))
    foer_f = int(cfg.get("ved_hallen_foer_faerge", 60))
    ekstra = float(cfg.get("koeretid_ekstra", 5))
    afrund = int(cfg.get("afrund", 5))
    f = cfg.get("faerge") or {}
    kommende = sorted((k for k in kampe if k.get("start") and k["start"] > nu),
                      key=lambda k: k["start"])
    # dage, hvor holdet spiller ude på Sjælland – søndagen efter overnatter I
    sj_dage = {k["start"].astimezone(DK).date() for k in kampe if k.get("start")
               and not k.get("hjemmekamp") and sjaelland((k.get("adresse") or {}).get("postnr"))}
    ud = []
    for k in kommende:
        start = k["start"].astimezone(DK)
        adr = k.get("adresse") or {}
        by = adr.get("by", "")
        hal = f"{k.get('sted', '')}, {by}" if by and by.lower() not in k.get("sted", "").lower() \
            else k.get("sted", "")
        if k.get("hjemmekamp"):
            m = start - timedelta(minutes=foer)
            ud.append(_plan(k, start, type="hjemme", moedetid=kl(ned(m, afrund)),
                            moedested=k.get("sted", ""), ved_hallen=kl(m), foer_kamp=foer))
            continue
        if sjaelland(adr.get("postnr")) and (start.date() - timedelta(days=1)) in sj_dage:
            m = start - timedelta(minutes=foer)
            ud.append(_plan(k, start, type="overnatning", moedetid=kl(ned(m, afrund)),
                            moedested=hal, ved_hallen=kl(m), foer_kamp=foer))
            continue
        punkt = steder(k)
        if not punkt:
            ud.append(_plan(k, start, type="færge" if sjaelland(adr.get("postnr")) else "ude",
                            fejl="hallen kunne ikke findes på kortet"))
            continue
        if not sjaelland(adr.get("postnr")):
            afg = cfg["afgang_ude"]
            t = koeretid(afg, punkt)
            if t is None:
                ud.append(_plan(k, start, type="ude", fejl="køretiden kunne ikke hentes"))
                continue
            t += ekstra
            m = ned(start - timedelta(minutes=foer + t), afrund)
            if m.date() != start.date():
                ud.append(_plan(k, start, type="ude", fejl="mødetiden ville ligge dagen før"))
                continue
            ud.append(_plan(k, start, type="ude", moedetid=kl(m), moedested=afg["navn"],
                            ved_hallen=kl(m + timedelta(minutes=t)), koeretid=round(t),
                            foer_kamp=int((start - m).total_seconds() // 60 - t)))
            continue
        # Sjælland: seneste færge, der giver mindst foer_f minutter ved hallen
        afg = cfg["afgang_sjaelland"]
        tider = afgange(start.date(), cfg)
        if not tider:
            ud.append(_plan(k, start, type="færge",
                            fejl=f"sejlplanen i data/moedetid.json dækker ikke {start:%d-%m-%Y}"))
            continue
        t_hal = koeretid(f["til"], punkt)
        t_havn = koeretid(afg, f["fra"])
        if t_hal is None or t_havn is None:
            ud.append(_plan(k, start, type="færge", fejl="køretiden kunne ikke hentes"))
            continue
        t_hal += ekstra
        t_havn += ekstra
        efter_afgang = int(f.get("overfart", 90)) + int(f.get("fra_borde", 10)) + t_hal
        senest = start - timedelta(minutes=foer_f)
        muligheder = []
        for a in tider:
            h, mi = (int(x) for x in a.split(":"))
            afgang = start.replace(hour=h, minute=mi, second=0, microsecond=0)
            muligheder.append((afgang, afgang + timedelta(minutes=efter_afgang)))
        passer = [x for x in muligheder if x[1] <= senest]
        advarsel = ""
        if passer:
            afgang, ved = passer[-1]
        else:
            afgang, ved = muligheder[0]
            advarsel = (f"første færge ({afgang:%H.%M}) giver kun "
                        f"{max(0, int((start - ved).total_seconds() // 60))} min ved hallen")
        m = ned(afgang - timedelta(minutes=int(f.get("ved_havnen_foer", 20)) + t_havn), afrund)
        if m.date() != start.date():
            ud.append(_plan(k, start, type="færge", fejl="mødetiden ville ligge dagen før"))
            continue
        ud.append(_plan(k, start, type="færge", moedetid=kl(m),
                        moedested=f"{afg['navn']} · færge {afgang:%H.%M} Aarhus–Odden",
                        faerge=kl(afgang), ved_hallen=kl(ved), koeretid=round(t_havn + t_hal),
                        foer_kamp=int((start - ved).total_seconds() // 60), advarsel=advarsel))
    return ud


# ------------------------------------------------------------------ Holdsport

def _tjans(a):
    """En tjans – ikke selve kampen (tjanserne har 'Kampnr.' med punktum eller 'tjans' i navnet)."""
    navn, komm = (a.get("name") or "").lower(), (a.get("comment") or "").lower()
    return "tjans" in navn or "kampnr." in komm


def _robottens_sted(sted, plan, cfg):
    """Ligner mødestedet et, robotten selv skriver? Bruges kun, når historikken ikke ved, hvad
    robotten skrev sidst på aktiviteten (fx hvis den ikke kunne læses i en kørsel)."""
    if not sted:
        return False
    if sted == plan.get("moedested"):
        return True
    sj = re.escape(str((cfg.get("afgang_sjaelland") or {}).get("navn", "")))
    return (sted == str((cfg.get("afgang_ude") or {}).get("navn", ""))
            or bool(re.fullmatch(sj + r" · færge \d\d\.\d\d Aarhus–Odden", sted)))


def kampens_aktivitet(akt, plan, holdsport):
    """Kampens aktivitet i holdets Holdsport-kalender: kampnummeret i kommentaren (som Holdsport
    får det fra Volleyball Danmarks kampprogram), ellers samme navn som kampen samme dag."""
    for a in akt:
        if not _tjans(a) and holdsport._kampnr(a) == plan["kampnr"]:
            return a
    for a in akt:
        navn = holdsport._norm(RESULTAT_RE.sub("", a.get("name") or ""))
        if not _tjans(a) and navn == holdsport._norm(plan["kamp"]) \
                and holdsport._lokal(a)[:10] == plan["start"][:10]:
            return a
    return None


def skriv(planer_, hs, gemt, nu, klient, hent_akt, holdsport, kode="D1", tilladt=True, cfg=None):
    """Skriver mødetid og mødested i holdets kampe i Holdsport.
    gemt:     det, robotten skrev sidst: {aktivitet: {tid, sted, kampnr, start}}
    hent_akt: (hold_id, fra, til) -> (aktiviteter, hele) – holdsport.hent_aktiviteter
    Returnerer (rapport, nyt gemt). Hver kamp i planer_ får en status i feltet 'holdsport':
    ok, sat, rettet, gensat (robottens mødetid var væk og er skrevet igen), egen (rettet i hånden
    – røres ikke), mangler (står ikke i Holdsport), fejl, slået fra, næste kørsel eller ikke
    tjekket."""
    cfg = cfg or {}
    rapport = {"hold_id": None, "holdsport": None, "skrevet": [], "fejl": [], "egne": 0}
    gemt = {str(k): v for k, v in (gemt or {}).items() if isinstance(v, dict)}
    nu_dk = nu.astimezone(DK).strftime("%Y-%m-%d %H:%M")
    nyt = {k: v for k, v in gemt.items() if str(v.get("start", "")) > nu_dk}
    for p in planer_:
        p["holdsport"] = "ikke tjekket"
    if not hs.get("aktiveret"):
        return rapport, nyt
    if hs.get("fejl"):
        rapport["fejl"].append({"fejl": f"Holdsport kunne ikke læses: {hs['fejl']}"})
        return rapport, nyt
    hold = next((h for h in hs.get("hold") or [] if h.get("kode") == kode and h.get("id")), None)
    if hold:
        hold_id, navn = hold["id"], hold.get("holdsport")
    else:
        h, hvordan = holdsport.find_hold(kode, holdsport._konfig(ROOT), hs.get("alle_hold") or [])
        if not h:
            rapport["fejl"].append({"fejl": f"{kode} findes ikke i Holdsport: {hvordan}"})
            return rapport, nyt
        hold_id, navn = h["id"], h.get("navn")
    rapport["hold_id"], rapport["holdsport"] = hold_id, navn
    med_tid = [p for p in planer_ if p.get("moedetid")]
    if not med_tid:
        return rapport, nyt
    try:
        akt, _ = hent_akt(hold_id, med_tid[0]["start"][:10], med_tid[-1]["start"][:10])
    except Exception as e:                      # noqa: BLE001
        rapport["fejl"].append({"fejl": f"kunne ikke hente {kode}'s kalender i Holdsport ({e})"})
        return rapport, nyt
    skrevne = 0
    for p in med_tid:
        a = kampens_aktivitet(akt, p, holdsport)
        if not a:
            p["holdsport"] = "mangler"           # kampen står ikke i holdets kalender
            continue
        akt_id = str(a.get("id"))
        p["aktivitet"] = akt_id
        try:
            fuld = klient.laes(akt_id)
        except Exception as e:                  # noqa: BLE001
            p["holdsport"], p["holdsport_fejl"] = "fejl", str(e)
            rapport["fejl"].append({"kampnr": p["kampnr"], "start": p["start"], "kamp": p["kamp"],
                                    "fejl": str(e)})
            continue
        har = (klokken(fuld.get("pickup_time")), str(fuld.get("pickup_place") or "").strip())
        p["hs_moedetid"], p["hs_moedested"] = har
        skal = (p["moedetid"], p["moedested"])
        sidst = gemt.get(akt_id)
        if har == skal:
            p["holdsport"] = "ok"
            nyt[akt_id] = {"tid": skal[0], "sted": skal[1], "kampnr": p["kampnr"],
                           "start": p["start"]}
            continue
        # Står der det, robotten selv skrev sidst, må den rette det (fx fordi kampen er flyttet).
        # Ved historikken ikke, hvad robotten skrev, kendes robottens mødesteder på formen.
        robottens = (har == (sidst.get("tid", ""), sidst.get("sted", ""))) if sidst \
            else _robottens_sted(har[1], p, cfg)
        if any(har) and not robottens:
            p["holdsport"] = "egen"              # nogen har selv skrevet en mødetid – den bliver
            rapport["egne"] += 1
            if sidst:
                nyt[akt_id] = sidst
            continue
        if not tilladt:
            p["holdsport"] = "slået fra"
            continue
        if skrevne >= MAKS_SKRIV:
            p["holdsport"] = "næste kørsel"
            continue
        try:
            klient.saet_moede(akt_id, hold_id, skal[0], skal[1], fuld)
        except Exception as e:                  # noqa: BLE001
            p["holdsport"], p["holdsport_fejl"] = "fejl", str(e)
            rapport["fejl"].append({"kampnr": p["kampnr"], "start": p["start"], "kamp": p["kamp"],
                                    "fejl": str(e)})
            continue
        skrevne += 1
        nyt[akt_id] = {"tid": skal[0], "sted": skal[1], "kampnr": p["kampnr"], "start": p["start"]}
        if not any(har) and sidst and (sidst.get("tid"), sidst.get("sted")) == skal:
            # robotten havde skrevet præcis det, men det var væk igen (fx fjernet ved Holdsports
            # import af kampprogrammet) – skrevet igen, men det er ikke nyt, så ingen besked
            p["holdsport"] = "gensat"
            rapport["gensat"] = rapport.get("gensat", 0) + 1
            continue
        p["holdsport"] = "rettet" if any(har) else "sat"
        rapport["skrevet"].append({"kampnr": p["kampnr"], "kamp": p["kamp"], "start": p["start"],
                                   "moedetid": skal[0], "moedested": skal[1],
                                   "foer": har[0], "rettet": bool(any(har))})
    return rapport, nyt


def koer(kampe, hs, gemt, nu, tilladt=True, klient=None, hent_akt=None, hent_rute=None,
         find_sted=None, cfg=None, ikke_skrevet=""):
    """Hele mødetids-delen: regn ud og skriv i Holdsport. kampe: build.py's kampe (kampnr -> kamp).
    tilladt=False: regn ud og vis, men skriv ikke (ikke_skrevet: hvorfor – står på siden).
    Returnerer (til status.json, til historikken)."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import holdsport, holdsport_skriv
    cfg = cfg or indstillinger()
    kode = cfg.get("hold", "D1")
    gemt = gemt if isinstance(gemt, dict) else {}
    holdets = [k for k in kampe.values() if kode in (k.get("klubhold"), k.get("udekode"))]
    koeretid = Koeretider(gemt.get("ruter"), nu, hent_rute)
    steder = Steder(gemt.get("steder"), cfg, find_sted)
    pl = planer(holdets, cfg, koeretid, steder, nu)
    if klient is None:
        klient = holdsport_skriv.Klient(os.environ.get("HOLDSPORT_USER", "").strip(),
                                        os.environ.get("HOLDSPORT_PASSWORD", "").strip())
    if hent_akt is None:
        bruger = os.environ.get("HOLDSPORT_USER", "").strip()
        kodeord = os.environ.get("HOLDSPORT_PASSWORD", "").strip()

        def hent_akt(hold_id, fra, til):
            return holdsport.hent_aktiviteter(bruger, kodeord, hold_id, fra, til)
    rapport, skrevet = skriv(pl, hs, gemt.get("skrevet"), nu, klient, hent_akt, holdsport,
                             kode, tilladt, cfg)
    status = {"hold": kode, "slaaet_til": bool(tilladt), "ikke_skrevet": ikke_skrevet, "kampe": pl,
              "holdsport": rapport.get("holdsport"), "hold_id": rapport.get("hold_id"),
              "skrevet": rapport["skrevet"], "fejl": rapport["fejl"], "egne": rapport["egne"],
              "gensat": rapport.get("gensat", 0),
              "kortfejl": sorted(set(koeretid.fejl + steder.fejl))}
    return status, {"ruter": koeretid.gemt, "steder": steder.gemt, "skrevet": skrevet}
