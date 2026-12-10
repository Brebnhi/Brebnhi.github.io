#!/usr/bin/env python3
# sti: tjans/scripts/holdsport_skriv.py
"""
Robotten retter selv i Holdsport.

Ved hver kørsel har holdsport.py læst Holdsport og fundet hver tjans' aktivitet. Her retter
robotten det, der står forkert:
  - en tjans på et forkert tidspunkt flyttes til det rigtige (mødetiden)
  - en tjans, der mangler, oprettes
  - en tjans, der ikke har holdets aktivitetstype til tjanser ("Tjans"), får den – så den ikke
    ligner en kamp i kalenderen
  - en tjans med for få pladser (fx en ligakamp, der nu skal have 7) får flere, og står
    robottens tekst "Der skal stilles 6 personer …" og "(6 pers.)" i navnet stadig, rettes tallet
Robotten sletter aldrig noget, og ellers ændrer den ikke navnet på en tjans: holdene må gerne
skrive deres egne. Flytter den en tjans, ændres kun tidspunktet (og linjen "Kampstart kl. …").

Holdsports officielle API (api.holdsport.dk/v1) kan kun læse aktiviteter. Robotten skriver
derfor gennem det API, Holdsports egen app bruger (www.holdsport.dk/graphql), med samme login
som tjekket (hemmelighederne HOLDSPORT_USER og HOLDSPORT_PASSWORD). Det login kræver dit
Holdsport-brugernavn – ikke din e-mail. Slå det fra med HOLDSPORT_RETTER i indstillinger.py.

Sikkerhed:
  - robotten skifter til holdet og skriver først, når Holdsport har bekræftet skiftet
  - en aktivitet læses, før den ændres, og alle dens indstillinger sendes med tilbage – Holdsport
    nulstiller ellers de felter, der ikke kommer med (påmindelser, tilmeldingstype osv.)
  - gentagne aktiviteter og betalingsaktiviteter røres ikke
  - højst MAKS_FLYT flytninger, MAKS_OPRET nye aktiviteter og MAKS_TYPE typeskift pr. kørsel –
    de første tjanser først
  - en tjans oprettes ikke, hvis der ligger en anden aktivitet på tidspunktet – den kan være
    tjansen i en skikkelse, robotten ikke kender; så får du besked i stedet
  - en tjans, robotten har oprettet, oprettes ikke igen inden for GENOPRET; er den væk igen,
    slår robotten alarm i stedet
  - en aktivitet, robotten har flyttet MAKS_SAMME gange inden for SAMME_VINDUE, flyttes ikke
    igen – så er der noget, der flytter den tilbage, og robotten slår alarm
  - Holdsports svar tjekkes efter hver ændring, og bagefter læser build.py Holdsport igen
"""

import json, re, urllib.error, urllib.request
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from holdsport import ROBOT_MAERKE        # sidste linje i kommentaren på robottens egne

DK, UTC = ZoneInfo("Europe/Copenhagen"), timezone.utc

GRAPHQL = "https://www.holdsport.dk/graphql"
APP_VERSION = "8.0.199"          # app-API'et svarer kun, når der står en app-version
TIMEOUT = 45
MAKS_FLYT = 12
MAKS_OPRET = 8
GENOPRET = timedelta(days=7)
MAKS_SAMME = 3
SAMME_VINDUE = timedelta(hours=72)
MAKS_TYPE = 25                   # aktiviteter, robotten retter type eller pladser på pr. kørsel
MAKS_TYPE_LAES = 80              # aktiviteter, robotten læser for at tjekke dem pr. kørsel
TYPE_TJEKKET = timedelta(hours=20)   # så længe stoler robotten på en aktivitet, den har tjekket

LOG_IND = """mutation SignIn($username: String, $password: String) {
  SignIn(input: {username: $username, password: $password}) { access_token }
}"""
SKIFT_HOLD = """mutation ChangeCurrentTeam($team: Int!) {
  ChangeCurrentTeam(input: {team_id: $team}) { team { id name } }
}"""
TYPER = """query ListEventTypes($team: Int) {
  activities_event_types(team_id: $team) { id name }
}"""
LAES = """query ShowActivityForEdit($id: Int!) {
  activity(id: $id) {
    id name place comment pickup_time
    starttime { iso8601 } endtime { iso8601 }
    event_type { id } max_attender teams { id name }
    is_repeated_activity is_root_of_repeated_activities has_future_repeated_activities
    is_payment_activity type reminder2 reminder5 hide_unattend ride_enabled ride_comment
    only_player_participation_counts has_waiting_list hide_activity_players_registration
    pickup_place rating
    absolute_registration_deadline { iso8601 } registration_start_at { iso8601 }
  }
}"""
SVAR = ("id name starttime { iso8601 } endtime { iso8601 } event_type { id name } max_attender "
        "teams { id name }")
RET = ("mutation UpdateActivity($input: UpdateActivityInput!) {\n"
       "  UpdateActivity(input: $input) { activity { " + SVAR + " } }\n}")
OPRET = ("mutation CreateActivity($input: CreateActivityInput!) {\n"
         "  CreateActivity(input: $input) { activity { " + SVAR + " } }\n}")
# Som RET, men svaret har også mødetid og mødested, så robotten kan se, at de blev gemt
RET_MOEDE = ("mutation UpdateActivity($input: UpdateActivityInput!) {\n"
             "  UpdateActivity(input: $input) { activity { " + SVAR
             + " pickup_time pickup_place } }\n}")

# Indstillinger, Holdsport nulstiller, hvis de ikke sendes med: (felt i svaret, felt i input)
INDSTILLINGER = (("type", "activity_type"), ("reminder2", "reminder2"),
                 ("reminder5", "reminder5"), ("hide_unattend", "hide_unattend"),
                 ("ride_enabled", "ride"), ("ride_comment", "ride_comment"),
                 ("only_player_participation_counts", "only_player_participation_counts"),
                 ("has_waiting_list", "has_waiting_list"),
                 ("hide_activity_players_registration", "hide_activity_players_registration"),
                 ("pickup_place", "pickup_place"), ("rating", "rating"))
TIDSFELTER = (("absolute_registration_deadline", "absolute_registration_deadline_date",
               "absolute_registration_deadline_time"),
              ("registration_start_at", "registration_start_date", "registration_start_time"))
# Det, en ny tjans arver fra holdets andre tjanser: tilmeldingstype og påmindelser
ARVES = ("activity_type", "reminder2", "reminder5", "hide_unattend",
         "only_player_participation_counts", "has_waiting_list",
         "hide_activity_players_registration")
UGEDAGE = ("man", "tir", "ons", "tor", "fre", "lør", "søn")


class SkriveFejl(Exception):
    """Holdsport ville ikke – teksten kommer på siden og i alarmen. kun_aktiviteten: det er noget
    ved netop den aktivitet (fx en gentagen aktivitet), ikke ved holdet eller Holdsport."""

    def __init__(self, tekst, kun_aktiviteten=False):
        super().__init__(tekst)
        self.kun_aktiviteten = kun_aktiviteten


# "(6 pers.)" i robottens navn på en tjans: "Tjans (6 pers.): D1 mod Holte IF"
PERS_RE = re.compile(r"\((\d+) pers\.\)")


def _tilpas(a, ind, type_id=None, antal=None, rolle="", roller=()):
    """Retter ind (input til UpdateActivity for aktiviteten a), så den har holdets tjans-type
    (type_id), mindst antal pladser og det rigtige antal i robottens tekst: linjen "Der skal stilles
    … personer til rådighed …" skiftes til rolle, hvis den står præcis, som robotten skrev den (en
    af roller), og så rettes også "(N pers.)" i navnet. Pladser sættes kun op – ubegrænset eller
    flere end antal er i orden. Returnerer {hvad: (før, efter)} for det, der er rettet."""
    aendret = {}
    gl_type = (a.get("event_type") or {}).get("id")
    if type_id is not None and str(gl_type) != str(type_id):
        aendret["type"] = (gl_type, type_id)
        ind["event_type_id"] = _tal(type_id)
    try:
        pladser = int(a.get("max_attender") or 0)
    except (TypeError, ValueError):
        pladser = 0
    if antal and 0 < pladser < int(antal):
        aendret["antal"] = (pladser, int(antal))
        ind["max_number_of_attendees"] = int(antal)
    if rolle and ind.get("comment"):
        linjer = ind["comment"].split("\n")
        nye = [rolle if l.strip() in roller and l.strip() != rolle else l for l in linjer]
        if nye != linjer:
            aendret["tekst"] = (next(l.strip() for l, n in zip(linjer, nye) if l != n), rolle)
            ind["comment"] = "\n".join(nye)
            m = PERS_RE.search(ind.get("name") or "")
            if antal and m and int(m.group(1)) != int(antal):
                ny = PERS_RE.sub(f"({int(antal)} pers.)", ind["name"], count=1)
                aendret["navn"] = (ind["name"], ny)
                ind["name"] = ny
    return aendret


def vaegur(iso):
    """'2026-10-11T08:30:00Z' -> '2026-10-11 10:30' (dansk tid). Tom ved intet."""
    if not iso:
        return ""
    try:
        d = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    except ValueError:
        return ""
    if d.tzinfo is None:                  # app-API'et svarer i UTC
        d = d.replace(tzinfo=UTC)
    return d.astimezone(DK).strftime("%Y-%m-%d %H:%M")


def _dt(s):
    return datetime.strptime(str(s)[:16], "%Y-%m-%d %H:%M")


def _klokken(v):
    """En mødetid som 'TT:MM' – Holdsport kan svare '07:35', '07:35:00' eller et tidsstempel."""
    s = str(v or "").strip()
    if "T" in s and len(s) >= 16:
        try:
            d = datetime.fromisoformat(s.replace("Z", "+00:00"))
            if d.tzinfo is None:
                d = d.replace(tzinfo=DK)
            return d.astimezone(DK).strftime("%H:%M")
        except ValueError:
            pass
    m = re.search(r"(\d{1,2})[:.](\d{2})", s)
    return f"{int(m.group(1)):02d}:{m.group(2)}" if m else s


def _tal(v):
    """Holdsports id'er er tal – også hvis de kommer tilbage som tekst."""
    return int(v) if isinstance(v, str) and v.isdigit() else v


def _post(url, krop, hoveder):
    req = urllib.request.Request(url, data=json.dumps(krop).encode("utf-8"),
                                 headers=hoveder, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            tekst = r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        raise SkriveFejl(f"Holdsport svarede {e.code}") from None
    except Exception as e:                         # noqa: BLE001
        raise SkriveFejl(f"kunne ikke nå Holdsport ({e})") from None
    try:
        return json.loads(tekst)
    except ValueError:
        raise SkriveFejl("Holdsport svarede ikke med data") from None


class Klient:
    """Holdsports app-API. Alle fejl kommer som SkriveFejl."""

    def __init__(self, bruger, kode, post=None):
        self.bruger, self.kode = bruger, kode
        self.post = post or _post
        self.token = None
        self.hold = None

    def gql(self, forespoergsel, variabler=None, login=True):
        hoveder = {"Content-Type": "application/json", "Accept": "application/json",
                   "X-App-Version": APP_VERSION, "User-Agent": "aalborg-volley-tjans/1.0"}
        if login:
            hoveder["Authorization"] = self.log_ind()
        svar = self.post(GRAPHQL, {"query": forespoergsel, "variables": variabler or {}}, hoveder)
        if not isinstance(svar, dict):
            raise SkriveFejl("uventet svar fra Holdsport")
        if svar.get("errors"):
            tekst = "; ".join(str((e or {}).get("message") or "?") if isinstance(e, dict)
                              else str(e) for e in svar["errors"])
            raise SkriveFejl(f"Holdsport: {tekst[:300]}")
        data = svar.get("data")
        if not isinstance(data, dict) or not data:
            raise SkriveFejl("Holdsport svarede tomt – app-API'et afviste robotten")
        return data

    def log_ind(self):
        if self.token:
            return self.token
        try:
            data = self.gql(LOG_IND, {"username": self.bruger, "password": self.kode}, login=False)
        except SkriveFejl as e:
            raise SkriveFejl(f"login til Holdsports app blev afvist ({e})") from None
        token = str((data.get("SignIn") or {}).get("access_token") or "").strip()
        if not token:
            raise SkriveFejl("login til Holdsports app blev afvist – hemmeligheden HOLDSPORT_USER "
                             "skal være dit Holdsport-brugernavn, ikke din e-mail")
        self.token = token
        return token

    def skift_hold(self, hold_id):
        """Holdsport skriver altid på 'det aktuelle hold'. Skift, og tjek at det lykkedes."""
        if self.hold == str(hold_id):
            return
        self.hold = None
        try:
            data = self.gql(SKIFT_HOLD, {"team": int(hold_id)})
        except SkriveFejl as e:
            raise SkriveFejl(f"Holdsport skiftede ikke til hold {hold_id} ({e}) – intet er "
                             "skrevet") from None
        hold = ((data.get("ChangeCurrentTeam") or {}).get("team") or {})
        if str(hold.get("id")) != str(hold_id):
            raise SkriveFejl(f"Holdsport skiftede ikke til hold {hold_id} "
                             f"(svarede {hold.get('id') or 'intet'}) – intet er skrevet")
        self.hold = str(hold_id)

    def typer(self, hold_id):
        data = self.gql(TYPER, {"team": int(hold_id)})
        return [t for t in data.get("activities_event_types") or [] if isinstance(t, dict)]

    def laes(self, akt_id):
        a = self.gql(LAES, {"id": int(akt_id)}).get("activity")
        if not isinstance(a, dict) or not a.get("id"):
            raise SkriveFejl(f"aktivitet {akt_id} findes ikke i Holdsport")
        return a

    def flyt(self, akt_id, hold_id, start, slut, nyt=None, kampstart=""):
        """Flytter aktiviteten til start–slut ('ÅÅÅÅ-MM-DD TT:MM', dansk tid; slut None: aktiviteten
        beholder sin længde). nyt: andre felter,
        der skal ændres (fx event_type_id). kampstart: den nye linje "Kampstart kl. …", som
        erstatter den gamle i kommentaren – resten af kommentaren og navnet røres ikke.
        Returnerer (gammel start, ny start)."""
        a = self.laes(akt_id)
        hold = {str(h.get("id")) for h in a.get("teams") or [] if isinstance(h, dict)}
        if str(hold_id) not in hold:
            raise SkriveFejl(f"aktivitet {akt_id} hører ikke til holdet – robotten rører den ikke")
        if (a.get("is_repeated_activity") or a.get("is_root_of_repeated_activities")
                or a.get("has_future_repeated_activities")):
            raise SkriveFejl(f"aktivitet {akt_id} gentages – robotten rører den ikke")
        if a.get("is_payment_activity"):
            raise SkriveFejl(f"aktivitet {akt_id} er en betalingsaktivitet – robotten rører den ikke")
        ind = _input(a)
        gl_start = ind.get("start_time", "")
        try:
            delta = _dt(start) - _dt(gl_start)
        except ValueError:
            delta = timedelta(0)
        if delta:
            # mødetid og tilmeldingsfrist følger med aktiviteten
            if ind.get("pickup_time"):
                try:
                    ind["pickup_time"] = (_dt(f"{gl_start[:10]} {ind['pickup_time'][:5]}")
                                          + delta).strftime("%H:%M")
                except ValueError:
                    pass
            for _, dato, kl in TIDSFELTER:
                if ind.get(dato) and ind.get(kl):
                    try:
                        ny = _dt(f"{ind[dato]} {ind[kl]}") + delta
                        ind[dato], ind[kl] = ny.strftime("%Y-%m-%d"), ny.strftime("%H:%M")
                    except ValueError:
                        pass
        gl_slut = ind.get("end_time") or ""
        ind["start_time"] = start
        if slut:
            ind["end_time"] = slut
        elif gl_slut:
            try:
                ind["end_time"] = (_dt(gl_slut) + delta).strftime("%Y-%m-%d %H:%M")
            except ValueError:
                pass
        if kampstart and ind.get("comment"):
            ind["comment"] = "\n".join(kampstart if l.strip().startswith("Kampstart kl.") else l
                                       for l in ind["comment"].split("\n"))
        ind.update(nyt or {})
        self.skift_hold(hold_id)
        ny = (self.gql(RET, {"input": ind}).get("UpdateActivity") or {}).get("activity") or {}
        faar = vaegur((ny.get("starttime") or {}).get("iso8601"))
        if faar != start:
            raise SkriveFejl(f"Holdsport gemte ikke det nye tidspunkt for aktivitet {akt_id} "
                             f"(svarede {faar or 'intet'})")
        if "event_type_id" in (nyt or {}) and str((ny.get("event_type") or {}).get("id")) \
                != str(nyt["event_type_id"]):
            raise SkriveFejl(f"Holdsport flyttede aktivitet {akt_id}, men gemte ikke "
                             "aktivitetstypen")
        return gl_start, faar

    def ret_felter(self, akt_id, hold_id, type_id=None, antal=None, rolle="", roller=()):
        """Retter aktivitetens type, antal pladser og antallet i robottens tekst (se _tilpas) og
        intet andet. Returnerer {hvad: (før, efter)} – tom, når alt passede (så skrives intet)."""
        a = self.laes(akt_id)
        ind = _input(a)
        aendret = _tilpas(a, ind, type_id, antal, rolle, roller)
        if not aendret:
            return {}
        hold = {str(h.get("id")) for h in a.get("teams") or [] if isinstance(h, dict)}
        if str(hold_id) not in hold:
            raise SkriveFejl(f"aktivitet {akt_id} hører ikke til holdet – robotten rører den ikke",
                             kun_aktiviteten=True)
        if (a.get("is_repeated_activity") or a.get("is_root_of_repeated_activities")
                or a.get("has_future_repeated_activities")):
            raise SkriveFejl(f"aktivitet {akt_id} gentages – robotten rører den ikke",
                             kun_aktiviteten=True)
        if a.get("is_payment_activity"):
            raise SkriveFejl(f"aktivitet {akt_id} er en betalingsaktivitet – robotten rører den ikke",
                             kun_aktiviteten=True)
        self.skift_hold(hold_id)
        ny = (self.gql(RET, {"input": ind}).get("UpdateActivity") or {}).get("activity") or {}
        if "type" in aendret and str((ny.get("event_type") or {}).get("id")) != str(type_id):
            raise SkriveFejl(f"Holdsport gemte ikke aktivitetstypen for aktivitet {akt_id}")
        if "antal" in aendret and ny.get("max_attender") is not None \
                and str(ny.get("max_attender")) != str(aendret["antal"][1]):
            raise SkriveFejl(f"Holdsport gemte ikke antal pladser for aktivitet {akt_id} "
                             f"(svarede {ny.get('max_attender')})")
        if vaegur((ny.get("starttime") or {}).get("iso8601")) != ind.get("start_time", ""):
            raise SkriveFejl(f"Holdsport ændrede tidspunktet for aktivitet {akt_id}, da den blev "
                             "rettet – tjek den")
        return aendret

    def saet_type(self, akt_id, hold_id, type_id):
        """Giver aktiviteten aktivitetstypen type_id og ændrer intet andet. Returnerer den gamle
        types id – eller None, hvis den allerede havde typen (så skrives der intet)."""
        aendret = self.ret_felter(akt_id, hold_id, type_id)
        if "type" not in aendret:
            return None
        gl = aendret["type"][0]
        return gl if gl is not None else ""

    def saet_moede(self, akt_id, hold_id, tid, sted, a=None):
        """Skriver mødetid ('TT:MM') og mødested på aktiviteten og ændrer intet andet (bruges til
        Dame 1's kampe, se moedetid.py). a: aktiviteten fra laes, hvis den allerede er læst.
        Returnerer den gamle (mødetid, mødested)."""
        a = a or self.laes(akt_id)
        hold = {str(h.get("id")) for h in a.get("teams") or [] if isinstance(h, dict)}
        if str(hold_id) not in hold:
            raise SkriveFejl(f"aktivitet {akt_id} hører ikke til holdet – robotten rører den ikke",
                             kun_aktiviteten=True)
        if (a.get("is_repeated_activity") or a.get("is_root_of_repeated_activities")
                or a.get("has_future_repeated_activities")):
            raise SkriveFejl(f"aktivitet {akt_id} gentages – robotten rører den ikke",
                             kun_aktiviteten=True)
        if a.get("is_payment_activity"):
            raise SkriveFejl(f"aktivitet {akt_id} er en betalingsaktivitet – robotten rører den ikke",
                             kun_aktiviteten=True)
        ind = _input(a)
        gl = (str(a.get("pickup_time") or "").strip(), str(a.get("pickup_place") or "").strip())
        ind["pickup_time"] = tid
        ind["pickup_place"] = sted
        self.skift_hold(hold_id)
        ny = (self.gql(RET_MOEDE, {"input": ind}).get("UpdateActivity") or {}).get("activity") or {}
        if not ny.get("id"):
            raise SkriveFejl(f"Holdsport gemte ikke mødetiden for aktivitet {akt_id} (svarede intet)",
                             kun_aktiviteten=True)
        if "pickup_time" in ny and _klokken(ny.get("pickup_time")) != tid:
            raise SkriveFejl(f"Holdsport gemte ikke mødetiden for aktivitet {akt_id} "
                             f"(svarede {ny.get('pickup_time') or 'intet'})", kun_aktiviteten=True)
        if vaegur((ny.get("starttime") or {}).get("iso8601")) != ind.get("start_time", ""):
            raise SkriveFejl(f"Holdsport ændrede tidspunktet for aktivitet {akt_id}, da mødetiden "
                             "blev skrevet – tjek den", kun_aktiviteten=True)
        return gl

    def opret(self, hold_id, felter, skabelon=None):
        """Opretter en aktivitet på holdet. felter: name, start_time, end_time, place, comment,
        max_number_of_attendees (og evt. event_type_id). skabelon: en af holdets andre tjanser
        (fra laes); den nye arver dens tilmeldingstype og påmindelser.
        Returnerer (aktivitetens nummer, advarsel) – advarsel er tom, når alt passer. Fejler det,
        før noget er oprettet, kommer en SkriveFejl."""
        ind, ekstra = dict(felter), {}
        if skabelon:
            s = _input(skabelon)
            ekstra = {k: s[k] for k in ARVES if k in s}
            if "event_type_id" not in ind and "event_type_id" in s:
                ind["event_type_id"] = s["event_type_id"]
        self.skift_hold(hold_id)
        try:
            data = self.gql(OPRET, {"input": {**ind, **ekstra}})
        except SkriveFejl as e:
            # Kender Holdsport ikke et af de arvede felter, afvises hele forespørgslen, før noget
            # er oprettet – så prøves igen uden dem. Andre fejl prøves ikke igen.
            tekst = str(e).lower()
            if not ekstra or not any(k.lower() in tekst
                                     for k in list(ekstra) + ["input", "argument", "variable"]):
                raise
            data = self.gql(OPRET, {"input": ind})
        ny = (data.get("CreateActivity") or {}).get("activity") or {}
        if not ny.get("id"):
            raise SkriveFejl("Holdsport oprettede ikke aktiviteten (svarede intet)")
        hold = {str(h.get("id")) for h in ny.get("teams") or [] if isinstance(h, dict)}
        if hold and str(hold_id) not in hold:
            return ny["id"], (f"Holdsport lagde den på et andet hold ({', '.join(sorted(hold))})"
                              " – slet den dér")
        faar = vaegur((ny.get("starttime") or {}).get("iso8601"))
        if faar and faar != felter["start_time"]:
            return ny["id"], f"Holdsport lagde den på et andet tidspunkt ({faar})"
        return ny["id"], ""


def _input(a):
    """Alt det, en aktivitet har, som input til UpdateActivity – Holdsport nulstiller de felter,
    der ikke kommer med."""
    ind = {"id": _tal(a["id"]), "name": (a.get("name") or "").strip()}
    for felt, navn in INDSTILLINGER:
        if a.get(felt) is not None:
            ind[navn] = a[felt]
    for felt, dato, kl in TIDSFELTER:
        v = vaegur((a.get(felt) or {}).get("iso8601"))
        if v:
            ind[dato], ind[kl] = v[:10], v[11:]
    st = vaegur((a.get("starttime") or {}).get("iso8601"))
    sl = vaegur((a.get("endtime") or {}).get("iso8601"))
    if st:
        ind["start_time"] = st
    if sl:
        ind["end_time"] = sl
    if str(a.get("pickup_time") or "").strip():
        ind["pickup_time"] = str(a["pickup_time"]).strip()
    if (a.get("event_type") or {}).get("id") is not None:
        ind["event_type_id"] = _tal(a["event_type"]["id"])
    for felt, navn in (("place", "place"), ("comment", "comment"),
                       ("max_attender", "max_number_of_attendees")):
        if a.get(felt) is not None:
            ind[navn] = a[felt]
    return ind


def _gange(liste, nu, vindue):
    """Hvor mange af de gemte tidspunkter, der ligger inden for vinduet."""
    ud = 0
    for t in liste or []:
        try:
            if nu - datetime.fromisoformat(t) < vindue:
                ud += 1
        except (TypeError, ValueError):
            continue
    return ud


def tjans_tekst(t):
    """'H3 søn 11/10 kl. 10.30 (Aalborg Volleyball.2 - Aalborg Volleyball)'."""
    try:
        d = _dt(t["start"])
        tid = f"{UGEDAGE[d.weekday()]} {d.day}/{d.month} kl. {d:%H.%M}"
    except (KeyError, TypeError, ValueError):
        tid = t.get("start", "")
    return f"{t['tjans']} {tid}" + (f" ({t['kamp']})" if t.get("kamp") else "")


def _kort(t):
    return {"tjans": t["tjans"], "kampnr": t["kampnr"], "start": t["start"],
            "kamp": t.get("kamp", ""), "navn": t["navn"], "hvilken": tjans_tekst(t)}


def _norm(s):
    s = (s or "").lower()
    for a, b in (("æ", "ae"), ("ø", "oe"), ("å", "aa")):
        s = s.replace(a, b)
    return " ".join(s.replace("/", " ").replace("-", " ").split())


def tjans_type(typer):
    """Holdets aktivitetstype til tjanser: den, der hedder "Tjans", ellers en med "tjans" i navnet
    (fx "Tjans/opgave"), ellers en med "opgave". Returnerer (id, navn) – eller None."""
    bedst, point = None, 0
    for t in typer or []:
        n = _norm(t.get("name"))
        p = (4 if n == "tjans" else 3 if n.startswith("tjans") else 2 if "tjans" in n
             else 1 if "opgave" in n else 0)
        if p > point and t.get("id") is not None:
            bedst, point = (_tal(t["id"]), (t.get("name") or "").strip()), p
    return bedst


def ret(hs, tjanser, skrevet, nu, klient, tilladt=True, roller=()):
    """Retter Holdsport efter tjanselisten.

    hs:       holdsport.py's resultat (fundne, mangler, hold) fra denne kørsel
    tjanser:  {nøgle: {tjans, kampnr, kamp, start, slut, navn, beskrivelse, sted, antal, rolle}}
              – start/slut som 'ÅÅÅÅ-MM-DD TT:MM' i dansk tid; rolle er første linje i teksten
              ("Der skal stilles 7 personer til rådighed: …")
    roller:   alle robottens udgaver af den linje – kun en af dem bliver skiftet ud (se _tilpas)
    skrevet:  det, robotten har skrevet før (fra historikken): {"oprettet": {nøgle: [tid]},
              "flyttet": {aktivitet: [tid]}, "type_ok": {aktivitet: tid}, "typer": {hold: navn}}
    Returnerer (rapport, skrevet) – rapporten kommer i status.json under holdsport → rettet."""
    rapport = {"slaaet_til": bool(tilladt), "flyttet": [], "oprettet": [], "fejl": [],
               "udskudt": [], "givet_op": [], "type_sat": [], "type_venter": 0, "typer": {},
               "optaget": [], "type_fejl": [], "antal_sat": [], "tekst_sat": []}
    gemt = skrevet or {}
    skrevet = {art: {str(k): [t for t in v if _gange([t], nu, vindue)]
                     for k, v in (gemt.get(art) or {}).items() if isinstance(v, list)}
               for art, vindue in (("oprettet", GENOPRET), ("flyttet", SAMME_VINDUE))}
    skrevet = {art: {k: v for k, v in d.items() if v} for art, d in skrevet.items()}
    # aktiviteter, der havde tjans-typen, da robotten sidst tjekkede – tjekkes igen efter et døgn
    skrevet["type_ok"] = {str(k): v for k, v in (gemt.get("type_ok") or {}).items()
                          if isinstance(v, str) and _gange([v], nu, TYPE_TJEKKET)}
    skrevet["typer"] = {k: v for k, v in (gemt.get("typer") or {}).items() if isinstance(v, str)}
    rapport["typer"] = dict(skrevet["typer"])
    # hold, hvis aktivitetstyper robotten ikke kunne læse – prøves igen efter et døgn
    skrevet["type_fejl"] = {k: v for k, v in (gemt.get("type_fejl") or {}).items()
                            if isinstance(v, dict) and _gange([v.get("tid")], nu, TYPE_TJEKKET)}
    rapport["type_fejl"] = [{"tjans": k, "fejl": v.get("fejl", ""), "rolle": v.get("rolle")}
                            for k, v in sorted(skrevet["type_fejl"].items())]
    if not hs.get("aktiveret") or hs.get("fejl"):
        return rapport, skrevet
    nu_dk = nu.astimezone(DK).strftime("%Y-%m-%d %H:%M")
    hold = {p.get("kode"): p for p in hs.get("hold") or []}

    # Det, der skal rettes: kun kommende tjanser, på hold robotten kunne læse
    flyt, opret, typ = [], [], []
    for f in hs.get("fundne") or []:
        t = tjanser.get(f"{f['kampnr'] or f['start'][:10]}-{f['tjans']}")
        p = hold.get(f["tjans"]) or {}
        if not t or t["start"] <= nu_dk or not f.get("aktivitet") or not p.get("id"):
            continue
        if f.get("hs_start") and f["hs_start"] != t["start"]:
            flyt.append((t, f, p))
        elif str(f["aktivitet"]) not in skrevet["type_ok"]:
            typ.append((t, f, p))
    for m in hs.get("mangler") or []:
        n = f"{m['kampnr'] or m['start'][:10]}-{m['tjans']}"
        t = tjanser.get(n)
        p = hold.get(m["tjans"]) or {}
        # opret kun, hvis hele holdets kalender kunne læses – ellers kan den bare være overset
        if not t or t["start"] <= nu_dk or not p.get("id") or p.get("fejl") \
                or p.get("ufuldstaendig"):
            continue
        if m.get("optaget"):
            # en anden aktivitet ligger på tidspunktet: måske tjansen med et andet navn og uden
            # kampnummer – så ingen ny, men besked
            rapport["optaget"].append({**_kort(t), "aktivitet_navn": m["optaget"]})
            continue
        opret.append((n, t, p))
    flyt.sort(key=lambda x: x[0]["start"])
    opret.sort(key=lambda x: x[1]["start"])
    typ.sort(key=lambda x: x[0]["start"])
    if not flyt and not opret and not typ:
        return rapport, skrevet
    if not tilladt:
        rapport["udskudt"] = ([{**_kort(t), "hvad": "flyt", "hs_start": f["hs_start"]}
                               for t, f, _ in flyt]
                              + [{**_kort(t), "hvad": "opret"} for _, t, _ in opret])
        return rapport, skrevet

    try:
        klient.log_ind()
    except SkriveFejl as e:
        rapport["fejl"].append({"fejl": str(e)})
        return rapport, skrevet

    typer = {}                       # hold-id -> (id, navn), None (ingen) eller False (ukendt)

    def holdets_type(p):
        hid, kode = str(p["id"]), p.get("kode")
        if hid in typer:
            return typer[hid] or None
        if kode in skrevet["type_fejl"]:          # kunne ikke læses for nylig: vent til i morgen
            typer[hid] = False
            return None
        try:
            typer[hid] = tjans_type(klient.typer(p["id"]))
        except SkriveFejl as e:
            # Måske skal holdet være det aktuelle hold først
            try:
                klient.skift_hold(p["id"])
                typer[hid] = tjans_type(klient.typer(p["id"]))
            except SkriveFejl as e2:
                typer[hid] = False
                tekst = str(e) if str(e) == str(e2) else f"{e}; efter holdskift: {e2}"
                skrevet["type_fejl"][kode] = {"tid": nu.isoformat(), "fejl": tekst,
                                              "rolle": p.get("rolle")}
                rapport["type_fejl"].append({"tjans": kode, "fejl": tekst, "rolle": p.get("rolle")})
                rapport["typer"].pop(kode, None)
        if typer[hid] is not False:
            navn = typer[hid][1] if typer[hid] else ""
            skrevet["typer"][kode] = rapport["typer"][kode] = navn
            skrevet["type_fejl"].pop(kode, None)
            rapport["type_fejl"] = [x for x in rapport["type_fejl"] if x["tjans"] != kode]
        return typer[hid] or None

    stop = False                     # noget gik helt galt: skriv intet mere i denne kørsel
    # Hold, Holdsport ikke ville skifte til (fx fordi din bruger ikke er med på holdet): intet
    # mere dér i denne kørsel. De andre hold rettes stadig – hver skrivning skifter først hold og
    # tjekker, at det lykkedes.
    spaerret = set()
    efter_flyt = []                  # flyttede tjanser: tjekkes bagefter for type og pladser
    for t, f, p in flyt:
        akt = str(f["aktivitet"])
        if stop or str(p["id"]) in spaerret or len(rapport["flyttet"]) >= MAKS_FLYT:
            rapport["udskudt"].append({**_kort(t), "hvad": "flyt", "hs_start": f["hs_start"]})
            continue
        if _gange(skrevet["flyttet"].get(akt), nu, SAMME_VINDUE) >= MAKS_SAMME:
            rapport["givet_op"].append({**_kort(t), "hs_start": f["hs_start"], "aktivitet": akt})
            continue
        tt = holdets_type(p)
        kampstart = next((l for l in t["beskrivelse"].split("\n")
                          if l.startswith("Kampstart kl.")), "")
        try:
            fra, til = klient.flyt(akt, p["id"], t["start"],
                                   None if t.get("egen_varighed") else t["slut"],
                                   {"event_type_id": tt[0]} if tt else None, kampstart)
        except SkriveFejl as e:
            rapport["fejl"].append({**_kort(t), "fejl": str(e), "aktivitet": akt})
            if "skiftede ikke" in str(e):
                spaerret.add(str(p["id"]))
            continue
        skrevet["flyttet"].setdefault(akt, []).append(nu.isoformat())
        efter_flyt.append((t, f, p))
        rapport["flyttet"].append({**_kort(t), "fra": fra or f["hs_start"], "til": til,
                                   "aktivitet": akt, "holdsport": p.get("holdsport", ""),
                                   "kilde": f.get("kilde", "")})

    skabeloner = {}
    for n, t, p in opret:
        if stop or str(p["id"]) in spaerret or len(rapport["oprettet"]) >= MAKS_OPRET:
            rapport["udskudt"].append({**_kort(t), "hvad": "opret"})
            continue
        if _gange(skrevet["oprettet"].get(n), nu, GENOPRET):
            # robotten har oprettet den for nylig, og nu er den væk: nogen har slettet den
            rapport["givet_op"].append({**_kort(t), "oprettet_foer": True})
            continue
        hid = str(p["id"])
        if hid not in skabeloner:            # holdets egne tjanser er skabelon for den nye
            skabeloner[hid] = None
            for g in hs.get("fundne") or []:
                if g["tjans"] == t["tjans"] and g.get("kilde") in ("kalender", "robot") \
                        and g.get("aktivitet"):
                    try:
                        skabeloner[hid] = klient.laes(g["aktivitet"])
                    except SkriveFejl:
                        pass
                    break
        tt = holdets_type(p)
        try:
            felter = {"name": t["navn"], "start_time": t["start"], "end_time": t["slut"],
                      "place": t["sted"], "comment": f"{t['beskrivelse']}\n\n{ROBOT_MAERKE}",
                      "max_number_of_attendees": int(t["antal"])}
            if tt:
                felter["event_type_id"] = tt[0]
            akt, advarsel = klient.opret(p["id"], felter, skabeloner[hid])
        except SkriveFejl as e:
            rapport["fejl"].append({**_kort(t), "fejl": str(e)})
            if "skiftede ikke" in str(e):
                spaerret.add(str(p["id"]))
            continue
        skrevet["oprettet"].setdefault(n, []).append(nu.isoformat())
        rapport["oprettet"].append({**_kort(t), "aktivitet": str(akt),
                                    "holdsport": p.get("holdsport", "")})
        if advarsel:
            rapport["fejl"].append({**_kort(t), "fejl": f"Aktivitet {akt}: {advarsel}",
                                    "aktivitet": str(akt)})
            stop = stop or "andet hold" in advarsel

    # Typen, pladserne og antallet i teksten: hver kommende tjans tjekkes én gang i døgnet. Har
    # den ikke holdets tjans-type eller for få pladser (fx 6 på en ligakamp, der skal have 7),
    # rettes det. Slår det fejl på et hold, prøves holdets andre tjanser ved næste kørsel.
    laest = skrevne = 0
    blokeret = set()
    for t, f, p in sorted(typ + efter_flyt, key=lambda x: x[0]["start"]):
        hid = str(p["id"])
        if stop or hid in spaerret or hid in blokeret:
            continue
        if skrevne >= MAKS_TYPE or laest >= MAKS_TYPE_LAES:
            rapport["type_venter"] += 1
            continue
        tt = holdets_type(p)
        akt = str(f["aktivitet"])
        laest += 1
        try:
            aendret = klient.ret_felter(akt, p["id"], tt[0] if tt else None, t.get("antal"),
                                        t.get("rolle") or "", roller)
        except SkriveFejl as e:
            rapport["fejl"].append({**_kort(t), "fejl": f"type og pladser: {e}", "aktivitet": akt,
                                    "hvad": "indstillinger"})
            if e.kun_aktiviteten:
                skrevet["type_ok"][akt] = nu.isoformat()      # robotten rører den ikke: i morgen
            else:
                blokeret.add(hid)
            continue
        skrevet["type_ok"][akt] = nu.isoformat()
        if not aendret:
            continue
        skrevne += 1
        om = {**_kort(t), "aktivitet": akt, "holdsport": p.get("holdsport", "")}
        if "type" in aendret:
            rapport["type_sat"].append({**om, "type": tt[1]})
        if "antal" in aendret:
            rapport["antal_sat"].append({**om, "fra": aendret["antal"][0],
                                         "til": aendret["antal"][1]})
        if "tekst" in aendret:
            rapport["tekst_sat"].append({**om, "antal": t.get("antal"),
                                         "navn_rettet": "navn" in aendret})
    return rapport, skrevet
