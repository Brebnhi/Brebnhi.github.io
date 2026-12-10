#!/usr/bin/env python3
"""Test af mødetiderne på Dame 1's kampe (scripts/moedetid.py) – uden net.
Køretiderne er dem, OpenStreetMap gav 10-12-2026. Kør: python3 test/test_moedetid.py"""
import os, sys
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import moedetid, holdsport, holdsport_skriv, render, build   # noqa: E402

DK, UTC = ZoneInfo("Europe/Copenhagen"), timezone.utc
FEJL = []


def tjek(navn, faktisk, ventet):
    if faktisk != ventet:
        FEJL.append(f"{navn}: fik {faktisk!r}, ventede {ventet!r}")


CFG = moedetid.indstillinger()
STEDER = {   # hal -> koordinater (OpenStreetMap)
    "Kildeskovshal 1": (55.7465550, 12.5525610), "Stadionhal 1": (55.6452210, 12.4181530),
    "Dalumhallen": (55.3565690, 10.3781040), "Ny Holtehal": (55.8248840, 12.4624930),
    "Frihedens Idrætscenter": (55.6259350, 12.4782610),
    "Hyldgårdsskolens Hal B": (56.1262570, 9.1541520)}
KOERSEL = {  # (fra, til) -> minutter (OSRM 10-12-2026)
    ("Hjulmagervej 30", "Molslinjen, Færgevej 7A, Aarhus"): 5257.8 / 60,
    ("Aalborg Katedralskole", "Dalumhallen"): 9553.1 / 60,
    ("Aalborg Katedralskole", "Hyldgårdsskolens Hal B"): 6734.6 / 60,
    ("Odden Færgehavn", "Kildeskovshal 1"): 5509.1 / 60,
    ("Odden Færgehavn", "Ny Holtehal"): 5768.7 / 60,
    ("Odden Færgehavn", "Frihedens Idrætscenter"): 5089.3 / 60,
    ("Odden Færgehavn", "Stadionhal 1"): 4788.3 / 60}
NAVN = {(round(v[0], 5), round(v[1], 5)): k for k, v in STEDER.items()}
for p in (CFG["afgang_ude"], CFG["afgang_sjaelland"], CFG["faerge"]["fra"], CFG["faerge"]["til"]):
    NAVN[(round(p["lat"], 5), round(p["lon"], 5))] = p["navn"]
KALD = []


def hent_rute(fra, til):
    a = NAVN[(round(fra["lat"], 5), round(fra["lon"], 5))]
    b = NAVN[(round(til["lat"], 5), round(til["lon"], 5))]
    KALD.append((a, b))
    return KOERSEL[(a, b)]


def find_sted(adr, sted):
    lat, lon = STEDER[sted]
    return {"lat": lat, "lon": lon, "praecision": "adresse"}


def kamp(nr, dag, kl_, hjemme, ude, sted, gade, postnr, by):
    start = datetime.strptime(f"{dag} {kl_}", "%Y-%m-%d %H:%M").replace(tzinfo=DK)
    return {"kampnr": nr, "start": start, "hjemme": hjemme, "ude": ude, "sted": sted,
            "hjemmekamp": hjemme == "Aalborg Volleyball", "raekke": "Volleyligaen Kvinder VLK",
            "klubhold": "D1" if hjemme == "Aalborg Volleyball" else "",
            "udekode": "D1" if ude == "Aalborg Volleyball" else "",
            "adresse": {"gade": gade, "postnr": postnr, "by": by}}


AAV = "Aalborg Volleyball"
STADION = ("Aalborg Stadionhal 1", "Annebergvej 48", "9000", "Aalborg")
KAMPE = [
    kamp("149204", "2026-12-12", "14:30", "Gentofte Volley", AAV, "Kildeskovshal 1", "Adolphsvej 25", "2820", "Gentofte"),
    kamp("149252", "2026-12-13", "16:00", "Brøndby VK", AAV, "Stadionhal 1", "Brøndby Stadion 8", "2605", "Brøndby"),
    kamp("149245", "2027-01-10", "14:30", "DHV Odense", AAV, "Dalumhallen", "Mejerivej 1", "5260", "Odense S"),
    kamp("149225", "2027-01-16", "14:30", AAV, "ASV Elite", *STADION),
    kamp("149273", "2027-01-24", "13:00", AAV, "Team Køge", *STADION),
    kamp("149227", "2027-01-30", "16:30", "Holte IF", AAV, "Ny Holtehal", "Kongevejen 464", "2840", "Holte"),
    kamp("149237", "2027-02-20", "13:00", AAV, "Farum VK", *STADION),
    kamp("149208", "2027-02-21", "13:00", AAV, "Brøndby VK", *STADION),
    kamp("149262", "2027-02-27", "11:30", "Hvidovre VK", AAV, "Frihedens Idrætscenter", "Hvidovrevej 446", "2650", "Hvidovre"),
    kamp("149198", "2027-03-03", "20:30", "Ikast KFUM", AAV, "Hyldgårdsskolens Hal B", "Hyldgårds Alle 9", "7430", "Ikast"),
    kamp("149258", "2027-03-13", "16:00", AAV, "Gentofte Volley", "Gigantium Aalborg Hal 2", "Willy Brandts Vej 31", "9220", "Aalborg Øst"),
    kamp("149219", "2026-11-29", "13:00", AAV, "Hvidovre VK", *STADION),          # spillet
]
NU = datetime(2026, 12, 10, 9, 0, tzinfo=UTC)

# ---------------------------------------------------------------- 1. små hjælpere
tjek("adresse", moedetid.adresse_af(["Volleyligaen Kvinder VLK", "Runde 15", "Kampnr 149262", "",
                                     "Hvidovre VK - Aalborg Volleyball", "Frihedens Idrætscenter",
                                     "Hvidovrevej 446", "2650 Hvidovre", "27-02-2027 11:30"]),
     {"gade": "Hvidovrevej 446", "postnr": "2650", "by": "Hvidovre"})
tjek("adresse to linjer hal", moedetid.adresse_af(["Team Køge - Aalborg Volleyball", "Spar Nord Arena",
                                                   "Køge Hallerne", "Køge Hallerne Ved Stadion 2 B",
                                                   "4600 Køge", "31-10-2026 15:30"])["gade"],
     "Køge Hallerne Ved Stadion 2 B")
tjek("adresse dobbelt mellemrum", moedetid.adresse_af(["Aalborg Stadionhal 1", "Annebergvej  48",
                                                       "9000 Aalborg"])["gade"], "Annebergvej 48")
tjek("ingen adresse", moedetid.adresse_af(["Runde 1", "Kampnr 1"]), {})
tjek("Sjælland 2650", moedetid.sjaelland("2650"), True)
tjek("Fyn 5260", moedetid.sjaelland("5260"), False)
tjek("Bornholm", moedetid.sjaelland("3760"), False)
tjek("Jylland", moedetid.sjaelland("7430"), False)
tjek("klokken 07:35:00", moedetid.klokken("07:35:00"), "07:35")
tjek("klokken tidsstempel", moedetid.klokken("2026-12-12T06:35:00Z"), "07:35")
tjek("sejlplan lørdag vinter", moedetid.afgange(date(2026, 12, 12), CFG)[:3], ["07:30", "08:30", "09:30"])
tjek("sejlplan lørdag forår", moedetid.afgange(date(2027, 3, 20), CFG)[0], "06:30")
tjek("sejlplan ukendt", moedetid.afgange(date(2027, 4, 20), CFG), None)
tjek("sejlplan dato", moedetid.afgange(date(2027, 4, 20), {**CFG, "faerge": {
    **CFG["faerge"], "datoer": {"2027-04-20": ["10:00", "08:00"]}}}), ["08:00", "10:00"])

# ---------------------------------------------------------------- 2. mødetiderne
koeretid = moedetid.Koeretider({}, NU, hent_rute)
steder = moedetid.Steder({}, CFG, find_sted)
pl = moedetid.planer(KAMPE, CFG, koeretid, steder, NU)
pr = {p["kampnr"]: p for p in pl}
tjek("antal kommende", len(pl), 11)
tjek("spillet kamp er ikke med", "149219" in pr, False)
VENTET = {   # kampnr: (type, mødetid, mødested, færge)
    "149204": ("færge", "07:35", "Hjulmagervej 30 · færge 09.30 Aarhus–Odden", "09:30"),
    "149252": ("overnatning", "14:30", "Stadionhal 1, Brøndby", ""),
    "149245": ("ude", "10:15", "Aalborg Katedralskole", ""),
    "149225": ("hjemme", "13:00", "Aalborg Stadionhal 1", ""),
    "149273": ("hjemme", "11:30", "Aalborg Stadionhal 1", ""),
    "149227": ("færge", "09:35", "Hjulmagervej 30 · færge 11.30 Aarhus–Odden", "11:30"),
    "149237": ("hjemme", "11:30", "Aalborg Stadionhal 1", ""),
    "149208": ("hjemme", "11:30", "Aalborg Stadionhal 1", ""),
    "149262": ("færge", "05:35", "Hjulmagervej 30 · færge 07.30 Aarhus–Odden", "07:30"),
    "149198": ("ude", "17:00", "Aalborg Katedralskole", ""),
    "149258": ("hjemme", "14:30", "Gigantium Aalborg Hal 2", ""),
}
for nr, (typ, tid, sted, faerge) in VENTET.items():
    p = pr[nr]
    tjek(f"{nr} type", p["type"], typ)
    tjek(f"{nr} mødetid", p["moedetid"], tid)
    tjek(f"{nr} mødested", p["moedested"], sted)
    tjek(f"{nr} færge", p["faerge"], faerge)
    tjek(f"{nr} fejl", p["fejl"], "")
tjek("Gentofte ved hallen", pr["149204"]["ved_hallen"], "12:46")
tjek("Gentofte min før", pr["149204"]["foer_kamp"], 103)
tjek("Gentofte ingen advarsel", pr["149204"]["advarsel"], "")
tjek("Holte: 12.30-færgen er for sen", pr["149227"]["foer_kamp"] >= 60, True)
tjek("Hvidovre advarsel", pr["149262"]["advarsel"], "første færge (07.30) giver kun 50 min ved hallen")
tjek("Odense ved hallen 1½ time før", pr["149245"]["foer_kamp"] >= 90, True)
tjek("Ikast ved hallen 1½ time før", pr["149198"]["foer_kamp"] >= 90, True)
tjek("køretider hentet én gang hver", len(KALD), len(set(KALD)))
# historikken genbruges: ingen nye kald
KALD.clear()
igen = moedetid.planer(KAMPE, CFG, moedetid.Koeretider(koeretid.gemt, NU, hent_rute),
                       moedetid.Steder(steder.gemt, CFG, find_sted), NU)
tjek("ingen kald med gemte køretider", KALD, [])
tjek("samme resultat med gemte", [p["moedetid"] for p in igen], [p["moedetid"] for p in pl])
# sejlplanen dækker ikke dagen
uden = [kamp("1", "2027-04-20", "19:00", "Holte IF", AAV, "Ny Holtehal", "Kongevejen 464", "2840", "Holte")]
p = moedetid.planer(uden, CFG, koeretid, steder, NU)[0]
tjek("uden sejlplan: ingen mødetid", p["moedetid"], "")
tjek("uden sejlplan: fejl", "sejlplanen" in p["fejl"], True)
# køretiden kan ikke hentes
def fejler(fra, til):
    raise OSError("ingen forbindelse")
p = moedetid.planer([KAMPE[2]], CFG, moedetid.Koeretider({}, NU, fejler), steder, NU)[0]
tjek("uden køretid: fejl", p["fejl"], "køretiden kunne ikke hentes")
# en gammel køretid bruges, hvis den ikke kan hentes på ny
gammel = {n: {**v, "tid": "2026-08-01T00:00:00+00:00"} for n, v in koeretid.gemt.items()}
p = moedetid.planer([KAMPE[2]], CFG, moedetid.Koeretider(gammel, NU, fejler), steder, NU)[0]
tjek("gammel køretid bruges", p["moedetid"], "10:15")
KALD.clear()
moedetid.planer([KAMPE[2]], CFG, moedetid.Koeretider(gammel, NU, hent_rute), steder, NU)
tjek("gammel køretid hentes på ny", KALD, [("Aalborg Katedralskole", "Dalumhallen")])
# en hal med faste koordinater i indstillingerne bruges uden opslag
fast = moedetid.Steder({}, {**CFG, "steder": {"Dalumhallen": {"lat": 55.3, "lon": 10.4}}},
                       lambda a, s: (_ for _ in ()).throw(AssertionError("opslag")))
tjek("fast hal", fast(KAMPE[2]), {"lat": 55.3, "lon": 10.4})

# ---------------------------------------------------------------- 3. Holdsport
HOLD = 229315
HS = {"aktiveret": True, "fejl": None,
      "hold": [{"kode": "D1", "id": HOLD, "holdsport": "Dame 1 - Volleyliga"}], "alle_hold": []}


def akt(i, navn, komm, start):
    return {"id": i, "name": navn, "comment": komm, "starttime": start}


AKT = [akt(56810765, "Hvidovre VK - Aalborg Volleyball",
           "Volleyligaen Kvinder VLK\nRunde 15\nKampnr 149262\n\nHvidovre VK - Aalborg Volleyball",
           "2027-02-27T10:30:00Z"),
       akt(99, "Tjans (4 pers.): D1 mod Hvidovre", "Kampnr. 149262", "2027-02-27T10:00:00Z"),
       akt(56810755, "Gentofte Volley - Aalborg Volleyball", "Runde 3\nKampnr 149204",
           "2026-12-12T13:30:00Z")]


class Klient:
    def __init__(self, felter):
        self.felter, self.skrevet = felter, []

    def laes(self, i):
        return {"id": i, "teams": [{"id": HOLD}], "pickup_time": self.felter.get(str(i), ("", ""))[0],
                "pickup_place": self.felter.get(str(i), ("", ""))[1]}

    def saet_moede(self, i, hold, tid, sted, a=None):
        self.skrevet.append((str(i), hold, tid, sted))
        self.felter[str(i)] = (tid, sted)


def hent(hold_id, fra, til):
    tjek("henter Dame 1's kalender", hold_id, HOLD)
    return AKT, True


def kopi():
    return [dict(p) for p in pl]


k = Klient({})
p1 = kopi()
rap, gemt = moedetid.skriv(p1, HS, {}, NU, k, hent, holdsport, cfg=CFG)
q = {p["kampnr"]: p for p in p1}
tjek("Hvidovre sat", q["149262"]["holdsport"], "sat")
tjek("Gentofte sat", q["149204"]["holdsport"], "sat")
tjek("tjansen røres ikke", any(s[0] == "99" for s in k.skrevet), False)
tjek("kampe uden aktivitet", q["149245"]["holdsport"], "mangler")
tjek("skrevet to", len(k.skrevet), 2)
tjek("skrevet Hvidovre", ("56810765", HOLD, "05:35", "Hjulmagervej 30 · færge 07.30 Aarhus–Odden")
     in k.skrevet, True)
tjek("rapport skrevet", len(rap["skrevet"]), 2)
tjek("gemt", gemt["56810765"]["tid"], "05:35")
# næste kørsel: står rigtigt – intet skrives
k.skrevet = []
p2 = kopi()
rap, gemt = moedetid.skriv(p2, HS, gemt, NU, k, hent, holdsport, cfg=CFG)
tjek("uændret: ok", {p["kampnr"]: p["holdsport"] for p in p2}["149262"], "ok")
tjek("uændret: intet skrevet", k.skrevet, [])
# mødetiden er væk igen (fx fjernet af Holdsports import): skrives igen, men uden besked
k.felter["56810765"] = ("", "")
k.skrevet = []
pg = kopi()
rap, gemt = moedetid.skriv(pg, HS, gemt, NU, k, hent, holdsport, cfg=CFG)
tjek("væk igen: gensat", {p["kampnr"]: p for p in pg}["149262"]["holdsport"], "gensat")
tjek("væk igen: skrevet", [s[0] for s in k.skrevet], ["56810765"])
tjek("væk igen: ingen besked", rap["skrevet"], [])
tjek("væk igen: talt", rap.get("gensat"), 1)
# nogen retter mødetiden i hånden: robotten lader den være
k.felter["56810765"] = ("05:15", "Hjulmagervej 30 · færge 07.30 Aarhus–Odden")
k.skrevet = []
p3 = kopi()
rap, gemt3 = moedetid.skriv(p3, HS, gemt, NU, k, hent, holdsport, cfg=CFG)
tjek("i hånden: egen", {p["kampnr"]: p for p in p3}["149262"]["holdsport"], "egen")
tjek("i hånden: intet skrevet", k.skrevet, [])
tjek("i hånden: husker robottens", gemt3["56810765"]["tid"], "05:35")
tjek("i hånden: står på siden", {p["kampnr"]: p for p in p3}["149262"]["hs_moedetid"], "05:15")
# kampen flyttes: robottens gamle mødetid rettes
k.felter["56810765"] = ("05:35", "Hjulmagervej 30 · færge 07.30 Aarhus–Odden")
p4 = kopi()
for p in p4:
    if p["kampnr"] == "149262":
        p.update(moedetid="09:35", moedested="Hjulmagervej 30 · færge 11.30 Aarhus–Odden")
rap, _ = moedetid.skriv(p4, HS, gemt, NU, k, hent, holdsport, cfg=CFG)
tjek("flyttet: rettet", {p["kampnr"]: p for p in p4}["149262"]["holdsport"], "rettet")
tjek("flyttet: rapport", rap["skrevet"][0]["rettet"], True)
# historikken mangler, men mødestedet er robottens: rettes
k.felter["56810765"] = ("05:35", "Hjulmagervej 30 · færge 07.30 Aarhus–Odden")
k.skrevet = []
p5 = kopi()
for p in p5:
    if p["kampnr"] == "149262":
        p.update(moedetid="09:35", moedested="Hjulmagervej 30 · færge 11.30 Aarhus–Odden")
moedetid.skriv(p5, HS, {}, NU, k, hent, holdsport, cfg=CFG)
tjek("uden historik, robottens sted: rettet", {p["kampnr"]: p for p in p5}["149262"]["holdsport"], "rettet")
# historikken mangler, og mødestedet er et andet: røres ikke
k.felter["56810765"] = ("06:00", "P-pladsen ved Gigantium")
k.skrevet = []
p6 = kopi()
moedetid.skriv(p6, HS, {}, NU, k, hent, holdsport, cfg=CFG)
tjek("uden historik, eget sted: egen", {p["kampnr"]: p for p in p6}["149262"]["holdsport"], "egen")
tjek("uden historik, eget sted: intet skrevet", [s for s in k.skrevet if s[0] == "56810765"], [])
# slået fra
k2 = Klient({})
p7 = kopi()
moedetid.skriv(p7, HS, {}, NU, k2, hent, holdsport, tilladt=False, cfg=CFG)
tjek("slået fra", {p["kampnr"]: p for p in p7}["149262"]["holdsport"], "slået fra")
tjek("slået fra: intet skrevet", k2.skrevet, [])
# Holdsport ikke slået til
p8 = kopi()
rap, _ = moedetid.skriv(p8, {"aktiveret": False}, {}, NU, Klient({}), hent, holdsport, cfg=CFG)
tjek("uden Holdsport", p8[0]["holdsport"], "ikke tjekket")

# ---------------------------------------------------------------- 4. Klient.saet_moede mod Holdsport
SENDT = []


def post(url, krop, hoveder):
    q = krop["query"]
    SENDT.append(krop)
    if "SignIn" in q:
        return {"data": {"SignIn": {"access_token": "t"}}}
    if "ChangeCurrentTeam" in q:
        return {"data": {"ChangeCurrentTeam": {"team": {"id": HOLD}}}}
    if "UpdateActivity" in q:
        ind = krop["variables"]["input"]
        return {"data": {"UpdateActivity": {"activity": {
            "id": ind["id"], "starttime": {"iso8601": "2027-02-27T10:30:00Z"},
            "pickup_time": SVAR_TID.get("v", ind.get("pickup_time")),
            "pickup_place": ind.get("pickup_place")}}}}
    raise AssertionError(q)


SVAR_TID = {}
A = {"id": "56810765", "name": "Hvidovre VK - Aalborg Volleyball", "place": "Frihedens Idrætscenter",
     "comment": "Kampnr 149262", "pickup_time": None, "pickup_place": None, "teams": [{"id": HOLD}],
     "starttime": {"iso8601": "2027-02-27T10:30:00Z"}, "endtime": {"iso8601": "2027-02-27T12:00:00Z"},
     "event_type": {"id": 7}, "reminder2": True, "reminder5": False, "type": 2, "max_attender": 0,
     "absolute_registration_deadline": {"iso8601": "2027-02-26T22:00:00Z"}}
kl_ = holdsport_skriv.Klient("bruger", "kode", post=post)
gl = kl_.saet_moede("56810765", HOLD, "05:35", "Hjulmagervej 30 · færge 07.30 Aarhus–Odden", dict(A))
ind = [s for s in SENDT if "UpdateActivity" in s["query"]][-1]["variables"]["input"]
tjek("input mødetid", ind["pickup_time"], "05:35")
tjek("input mødested", ind["pickup_place"], "Hjulmagervej 30 · færge 07.30 Aarhus–Odden")
tjek("input start bevaret", ind["start_time"], "2027-02-27 11:30")
tjek("input slut bevaret", ind["end_time"], "2027-02-27 13:00")
tjek("input kommentar bevaret", ind["comment"], "Kampnr 149262")
tjek("input sted bevaret", ind["place"], "Frihedens Idrætscenter")
tjek("input påmindelse bevaret", ind["reminder2"], True)
tjek("input type bevaret", ind["event_type_id"], 7)
tjek("input tilmeldingsfrist bevaret", (ind["absolute_registration_deadline_date"],
                                        ind["absolute_registration_deadline_time"]), ("2027-02-26", "23:00"))
tjek("mutation beder om mødetid", "pickup_time" in [s for s in SENDT if "UpdateActivity" in s["query"]][-1]["query"], True)
tjek("gammel værdi", gl, ("", ""))
SVAR_TID["v"] = "2027-02-27T04:35:00Z"            # tidsstempel i UTC = 05:35 dansk tid
kl_.saet_moede("56810765", HOLD, "05:35", "x", dict(A))
SVAR_TID["v"] = "06:00"
try:
    kl_.saet_moede("56810765", HOLD, "05:35", "x", dict(A))
    FEJL.append("forkert gemt mødetid gav ingen fejl")
except holdsport_skriv.SkriveFejl:
    pass
SVAR_TID.clear()
try:
    kl_.saet_moede("1", HOLD, "05:35", "x", {**A, "teams": [{"id": 1}]})
    FEJL.append("andet hold gav ingen fejl")
except holdsport_skriv.SkriveFejl:
    pass
try:
    kl_.saet_moede("1", HOLD, "05:35", "x", {**A, "is_repeated_activity": True})
    FEJL.append("gentaget aktivitet gav ingen fejl")
except holdsport_skriv.SkriveFejl:
    pass

# ---------------------------------------------------------------- 5. siden og alarmen
html = render.moede_html({"kampe": p3, "fejl": []}, lambda rows, cols, tom: "".join(rows) or tom)
tjek("siden viser mødetiden", "05.35" in html, True)
tjek("siden viser egen rettelse", "rettet i hånden" in html, True)
tjek("siden viser advarsel", "giver kun 50 min" in html, True)
tjek("siden viser færgen", "færge 09.30 Aarhus–Odden" in html, True)
st = {"huller": [], "forsvundne": [], "holdsport": {}, "tjanskilde": "",
      "moedetid": {"kampe": p1, "skrevet": rap["skrevet"] if False else [
          {"kampnr": "149262", "kamp": "Hvidovre VK - Aalborg Volleyball", "start": "2027-02-27 11:30",
           "moedetid": "05:35", "moedested": "Hjulmagervej 30 · færge 07.30 Aarhus–Odden", "rettet": False}],
          "fejl": []}}
al, _ = build.alarm(st, {"_alarm": {"noegler": []}}, NU)
tjek("alarm: besked om skrevet", any("Mødetid sat: Dame 1 lør 27/2" in l for l in al["linjer"]), True)
tjek("alarm: advarsel om færgen", any("giver kun 50 min" in l for l in al["linjer"]), True)
tjek("alarm: mangler i Holdsport", any("står ikke i Dame 1's kalender" in l for l in al["linjer"]), True)
# describe() giver adressen med
ev = {"DESCRIPTION": "Volleyligaen Kvinder VLK\nRunde 15\nKampnr 149262\n\nHvidovre VK - Aalborg Volleyball\n"
                     "Frihedens Idrætscenter\nHvidovrevej 446\n2650 Hvidovre\n27-02-2027 11:30",
      "SUMMARY": "Hvidovre VK - Aalborg Volleyball", "LOCATION": "Frihedens Idrætscenter",
      "DTSTART": datetime(2027, 2, 27, 10, 30, tzinfo=UTC), "DTEND": None}
tjek("describe adresse", build.describe(ev)["adresse"]["postnr"], "2650")

if FEJL:
    print("\n".join(f"FEJL: {f}" for f in FEJL))
    print(f"{len(FEJL)} FEJL")
    sys.exit(1)
print("ALT OK")
