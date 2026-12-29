"""Rekenregels, één-op-één overgenomen uit script.reistijden_afspraken.

Alle functies zijn puur (geen netwerk, geen Home Assistant), zodat ze los te testen zijn.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterable, Mapping
from datetime import datetime, time, timedelta
from typing import Any

from .geo import afstand_km
from .tomtom import Route, grote_wegen

LIVE_VENSTER_MIN = 90  # vanaf 90 min voor aankomst: verkeer van nu en NDW
LIVE_VOOR_VERTREK_MIN = 60  # en bij een lange rit vanaf een uur voor vertrek
HUIDIGE_PLEK_UREN = 2  # binnen 2 uur: vertrekken vanaf je huidige plek
DICHT_BIJ_HUIS_KM = 0.3
STANDAARD_SPITSFACTOR = 2.0
SPITS_MAX_EXTRA = 30
NDW_MAX_EXTRA = 45
REGEN_DREMPEL_MM = 0.3
REGEN_FRACTIE, REGEN_MIN, REGEN_MAX = 0.15, 3, 15
SNEEUW_FRACTIE, SNEEUW_MIN, SNEEUW_MAX = 0.30, 5, 25
SNEEUW = {"snowy", "snowy-rainy", "hail"}
BRON = "TomTom"
BRONNEN = {"TomTom", "Valhalla", "Transitous", "OSRM"}
# Zonder TomTom (route zonder verkeer): in de spits zoveel extra als verwachte vertraging.
SPITS_SCHATTING = 0.2

Venster = tuple[int, int]  # minuten na middernacht, (begin, eind)


def parse_spitstijden(tekst: str) -> list[Venster]:
    """'07:00-09:00, 16:00-18:30' -> [(420, 540), (960, 1110)]."""
    vensters: list[Venster] = []
    for deel in re.split(r"[,;]", tekst or ""):
        m = re.fullmatch(r"\s*(\d{1,2}):(\d{2})\s*-\s*(\d{1,2}):(\d{2})\s*", deel)
        if not m:
            if deel.strip():
                raise ValueError(f"Ongeldige spitstijd: {deel.strip()!r}")
            continue
        h1, m1, h2, m2 = map(int, m.groups())
        if h1 > 23 or h2 > 23 or m1 > 59 or m2 > 59:
            raise ValueError(f"Ongeldige spitstijd: {deel.strip()!r}")
        begin, eind = h1 * 60 + m1, h2 * 60 + m2
        if eind <= begin:
            raise ValueError(f"Eindtijd ligt voor begintijd: {deel.strip()!r}")
        vensters.append((begin, eind))
    return vensters


def is_spits(moment: datetime, vensters: Iterable[Venster]) -> bool:
    """Werkdag en binnen een van de vensters (grenzen tellen mee)."""
    if moment.weekday() >= 5:
        return False
    hm = moment.hour * 60 + moment.minute
    return any(b <= hm <= e for b, e in vensters)


def begrens_factor(factor: float | None) -> float:
    """Spitsfactor tussen 1 en 3; onbekend -> 2."""
    if factor is None:
        return STANDAARD_SPITSFACTOR
    return min(max(float(factor), 1.0), 3.0)


def spits_extra(
    minuten: int,
    rustig: int,
    vertrek_lokaal: datetime,
    vensters: Iterable[Venster],
    factor: float | None,
) -> int:
    """Verwachte vertraging × (spitsfactor − 1), max. 30 min, alleen in de spits."""
    if not (is_spits(vertrek_lokaal, vensters) and rustig > 0 and minuten > rustig):
        return 0
    f = begrens_factor(factor)
    return min(round((minuten - rustig) * (f - 1)), SPITS_MAX_EXTRA)


def regen_extra(
    verwachting: Iterable[Mapping[str, Any]],
    vertrek: datetime,
    aankomst: datetime,
    minuten: int,
    rustig: int,
) -> int:
    """Regenmarge op basis van een uurverwachting (weather.get_forecasts, hourly).

    Kijkt van een uur voor vertrek tot aankomst. ≥ 0,3 mm/u of 'pouring': 15 % van de
    rustige rijtijd (3–15 min). Sneeuw, natte sneeuw of hagel: 30 % (5–25 min).
    """
    if minuten <= 0:
        return 0
    regen = sneeuw = False
    for uur in verwachting or []:
        t = _als_datetime(uur.get("datetime"))
        if t is None or not (vertrek - timedelta(hours=1) < t <= aankomst):
            continue
        try:
            mm = float(uur.get("precipitation") or 0)
        except (TypeError, ValueError):
            mm = 0.0
        if mm >= REGEN_DREMPEL_MM or uur.get("condition") == "pouring":
            regen = True
        if uur.get("condition") in SNEEUW:
            sneeuw = True
    basis = rustig if rustig > 0 else minuten
    if sneeuw:
        return min(max(math.ceil(basis * SNEEUW_FRACTIE), SNEEUW_MIN), SNEEUW_MAX)
    if regen:
        return min(max(math.ceil(basis * REGEN_FRACTIE), REGEN_MIN), REGEN_MAX)
    return 0


def _als_datetime(waarde: Any) -> datetime | None:
    if isinstance(waarde, datetime):
        return waarde
    if not isinstance(waarde, str) or not waarde:
        return None
    try:
        return datetime.fromisoformat(waarde.replace("Z", "+00:00"))
    except ValueError:
        return None


def is_fiets(tekst: str, woorden: Iterable[str]) -> bool:
    """Staat een fietswoord in de tekst? Woorden als heel woord (dus niet 'fietsenmaker'),
    tekens als 🚲 overal."""
    laag = tekst.lower()
    for w in woorden:
        w = w.strip().lower()
        if not w:
            continue
        if w[0].isalnum():
            if re.search(rf"(?<!\w){re.escape(w)}(?!\w)", laag):
                return True
        elif w in laag:
            return True
    return False


def tijd_uit_tekst(tekst: Any) -> time | None:
    """'09:00' of '09:00:00' → time; leeg of onleesbaar → None."""
    try:
        return time.fromisoformat(str(tekst).strip()) if tekst else None
    except ValueError:
        return None


def kandidaten(
    agenda: Mapping[str, Mapping[str, Any]],
    nu: datetime,
    uitgesloten: Iterable[str],
    maximum: int | None = 25,
    fiets_woorden: Iterable[str] = (),
    met_uitgesloten: bool = False,
    ov_woorden: Iterable[str] = (),
    hele_dag: time | None = None,
    agenda_vervoer: Mapping[str, str] | None = None,
    auto_woorden: Iterable[str] = (),
) -> list[dict[str, Any]]:
    """Afspraken met een tijd en een locatie, in de toekomst, zonder dubbele (titel+start).
    Met een OV- of fietswoord in de titel of omschrijving gaat de afspraak met het OV of de fiets.
    Een hele-dag-afspraak telt alleen mee met `hele_dag`: dan begint hij op die tijd.
    `agenda_vervoer` geeft per agenda het standaardvervoer; een woord in de tekst gaat voor
    (een autowoord kiest dan weer de auto)."""
    agenda_vervoer = agenda_vervoer or {}
    auto_woorden = list(auto_woorden)
    weg = {t.strip().lower() for t in uitgesloten if t.strip()}
    fiets_woorden = list(fiets_woorden)
    ov_woorden = list(ov_woorden)
    gezien: set[str] = set()
    lijst: list[dict[str, str]] = []
    for agenda_id, gegevens in agenda.items():
        standaard = agenda_vervoer.get(agenda_id, "auto")
        for e in (gegevens or {}).get("events", []) or []:
            loc = str(e.get("location") or "").strip()
            titel = str(e.get("summary") or "Afspraak").strip()
            start = str(e.get("start") or "")
            uitgesloten = titel.lower() in weg
            is_hele_dag = bool(start) and "T" not in start
            if is_hele_dag and hele_dag is not None:
                try:
                    dag = datetime.fromisoformat(start[:10]).date()
                except ValueError:
                    continue
                start = datetime.combine(dag, hele_dag, tzinfo=nu.tzinfo).isoformat()
            if not loc or "T" not in start or (uitgesloten and not met_uitgesloten):
                continue
            begin = _als_datetime(start)
            if begin is None or begin <= nu:
                continue
            sleutel = titel + start
            if sleutel in gezien:
                continue
            gezien.add(sleutel)
            tekst = titel + " " + str(e.get("description") or "")
            if is_fiets(tekst, ov_woorden):
                vervoer = "ov"
            elif is_fiets(tekst, fiets_woorden):
                vervoer = "fiets"
            elif standaard != "auto" and is_fiets(tekst, auto_woorden):
                vervoer = "auto"
            else:
                vervoer = standaard
            k: dict[str, Any] = {
                "titel": titel,
                "start": start,
                "locatie": loc,
                "vervoer": vervoer,
                "agenda": agenda_id,
            }
            # Eindtijd (voor de terugreis): alleen bij een afspraak met een tijd, en na het begin.
            eind = str(e.get("end") or "")
            if not is_hele_dag and "T" in eind and (einde := _als_datetime(eind)) is not None and einde > begin:
                k["eind"] = eind
            if uitgesloten:
                k["uitgesloten"] = True
            if is_hele_dag:
                k["hele_dag"] = True
            lijst.append(k)
    lijst.sort(key=lambda x: _als_datetime(x["start"]) or nu)
    return lijst if maximum is None else lijst[:maximum]


def zonder_adres(
    agenda: Mapping[str, Mapping[str, Any]],
    nu: datetime,
    uitgesloten: Iterable[str],
    maximum: int = 30,
) -> list[dict[str, Any]]:
    """Agenda-items zonder locatie, als vermelding in de lijst (geen route): met een tijd vanaf nu,
    of een hele dag vanaf vandaag. Uitgesloten titels doen niet mee."""
    weg = {t.strip().lower() for t in uitgesloten if t.strip()}
    vandaag = nu.date().isoformat()
    gezien: set[str] = set()
    lijst: list[dict[str, Any]] = []
    for agenda_id, gegevens in agenda.items():
        for e in (gegevens or {}).get("events", []) or []:
            if str(e.get("location") or "").strip():
                continue
            titel = str(e.get("summary") or "Afspraak").strip()
            start = str(e.get("start") or "")
            if not start or titel.lower() in weg:
                continue
            hele_dag = "T" not in start
            if hele_dag:
                if start[:10] < vandaag:
                    continue
            elif (begin := _als_datetime(start)) is None or begin <= nu:
                continue
            if titel + start in gezien:
                continue
            gezien.add(titel + start)
            item: dict[str, Any] = {"titel": titel, "start": start, "agenda": agenda_id}
            eind = str(e.get("end") or "")
            if hele_dag:
                item["hele_dag"] = True
            elif "T" in eind:
                item["eind"] = eind
            lijst.append(item)

    def moment(x: dict[str, Any]) -> datetime:
        # Een hele dag staat bovenaan die dag.
        if x.get("hele_dag"):
            return datetime.combine(datetime.fromisoformat(x["start"][:10]).date(), time(0), tzinfo=nu.tzinfo)
        return _als_datetime(x["start"]) or nu

    lijst.sort(key=moment)
    return lijst[:maximum]


def zoek_vorige(vorige: Iterable[Mapping[str, Any]], kandidaat: Mapping[str, str]) -> dict[str, Any] | None:
    """Dezelfde afspraak (titel, start, locatie) uit de vorige uitkomst."""
    for v in vorige or []:
        if (
            v.get("titel") == kandidaat["titel"]
            and v.get("start") == kandidaat["start"]
            and v.get("locatie") == kandidaat["locatie"]
            and v.get("vervoer", "auto") == kandidaat.get("vervoer", "auto")
        ):
            return dict(v)
    return None


def mag_hergebruiken(vorig: Mapping[str, Any] | None, nu: datetime) -> bool:
    """Zuinig rekenen: > 7 dagen weg eens per dag, > 6 uur weg eens per uur. Fiets en OV hangen
    niet van het verkeer af: die hoogstens elk half uur opnieuw (de startplek kan veranderen)."""
    if not vorig or not vorig.get("berekend") or vorig.get("bron") not in BRONNEN:
        return False
    if vorig.get("vervoer", "auto") != "auto":
        berekend = _als_datetime(vorig.get("berekend"))
        return berekend is not None and nu - berekend < timedelta(minutes=29)
    if not vorig.get("straten"):
        return False
    start = _als_datetime(vorig.get("start"))
    berekend = _als_datetime(vorig.get("berekend"))
    if start is None or berekend is None:
        return False
    # Met laden onderweg vertrek je eerder: dan begint het rekenen met het verkeer van nu ook eerder.
    onderweg = int(vorig.get("minuten") or 0) + int(vorig.get("laadtijd") or 0)
    if live_rekenen(start, int(vorig.get("marge") or 0), nu, onderweg):
        return False  # een lange rit: vlak voor vertrek telt het verkeer van nu
    tot_start, leeftijd = start - nu, nu - berekend
    if tot_start > timedelta(days=7) and leeftijd < timedelta(hours=23, minutes=55):
        return True
    return tot_start > timedelta(hours=6) and leeftijd < timedelta(minutes=55)


def live_rekenen(start: datetime, marge: int, nu: datetime, rijtijd: int = 0) -> bool:
    """In de 90 min voor aankomst: verkeer van nu (departAt=now) en NDW. Bij een lange rit al vanaf
    een uur voor vertrek, anders ben je al weg voordat een file meetelt."""
    venster = max(LIVE_VENSTER_MIN, rijtijd + LIVE_VOOR_VERTREK_MIN)
    return start - timedelta(minutes=marge) - nu <= timedelta(minutes=venster)


# "+15" of "+15 min" als los woord; geen telefoonnummer (+31 6 …), +1, 10+15, +15% of +15:30.
_EXTRA_MARGE = re.compile(r"(?<![\w+])\+(\d{1,3})(?:\s?min(?:uten)?\b)?(?![\w%+]|[.,:/-]\d|[\s-]*\d)", re.IGNORECASE)
EXTRA_MARGE_MIN, EXTRA_MARGE_MAX = 5, 120


def extra_marge(titel: str) -> int:
    """Extra marge voor deze afspraak uit de titel, bijv. 15 bij 'Museum +15' (parkeren en lopen)."""
    for m in _EXTRA_MARGE.finditer(titel):
        if EXTRA_MARGE_MIN <= (n := int(m.group(1))) <= EXTRA_MARGE_MAX:
            return n
    return 0


LAAD_RESERVE = 0.1  # zo veel van de actieradius houd je over (kou, wind, omrijden)
LADEN_NIET, LADEN_TERUG, LADEN_HEEN = "niet_nodig", "terugreis", "heenreis"


def laadcheck(
    afspraken: list[dict[str, Any]],
    bereik: Mapping[str, tuple[float | None, float | None]],
    nu: datetime,
    thuis: tuple[float, float] | None,
    tijdzone: Any = None,
) -> None:
    """Haal je de rit heen en terug zonder laden? Zet `laden` bij elke afspraak met een bekende
    actieradius. `bereik` is per vervoer (volle accu, stand van de sensor) in km.

    De sensor zegt hoe ver je nu komt en telt voor ritten van vandaag; daarna gaan we uit van een
    volle accu, of ook van de sensor als er geen actieradius is ingevuld.
    Rijd je door vanaf de vorige afspraak, dan tellen die kilometers mee."""
    gereden: dict[tuple[str, str], tuple[str, float]] = {}
    for a in sorted(afspraken, key=lambda x: _als_datetime(x.get("start")) or nu):
        a.pop("laden", None)
        vervoer = a.get("vervoer") or "auto"
        vol, stand = bereik.get(vervoer) or (None, None)
        start, vertrek = _als_datetime(a.get("start")), _als_datetime(a.get("vertrek"))
        if start is None or vertrek is None or a.get("km") is None:
            continue
        vandaag = (vertrek.astimezone(tijdzone) if tijdzone else vertrek).date() <= nu.date()
        van_sensor = stand is not None and (vandaag or vol is None)
        km = stand if van_sensor else vol
        # De sensor weet al wat er gereden is: ben je er al, dan telt alleen de terugreis nog.
        heen = 0.0 if van_sensor and start <= nu else float(a["km"])
        vorige = gereden.get((str(a.get("vanaf")), str(a.get("vanaf_start")))) if a.get("vanaf") else None
        if vorige and vorige[0] == vervoer:
            heen += vorige[1]
        gereden[(a["titel"], a["start"])] = (vervoer, heen)
        if km is None or km < 0:
            continue
        terug: float | None = None
        if not a.get("door_naar"):
            reis = a.get("terug") or {}
            naar = a.get("naar") or {}
            if reis.get("km") is not None and reis.get("vervoer", vervoer) == vervoer:
                terug = float(reis["km"])
            elif a.get("vanaf_huis") or thuis is None or naar.get("lat") is None:
                terug = float(a["km"])
            else:
                terug = afstand_km((naar["lat"], naar["lon"]), thuis) * 1.3  # rechte lijn plus omweg
        bruikbaar = km * (1 - LAAD_RESERVE)
        totaal = heen + (terug or 0)
        a["laden"] = {
            "status": LADEN_HEEN if heen > bruikbaar else LADEN_TERUG if totaal > bruikbaar else LADEN_NIET,
            "bereik": round(km),
            "vol": None if vol is None else round(vol),
            "bron": "sensor" if van_sensor else "ingesteld",
            "heen": round(heen),
            "terug": None if terug is None else round(terug),
            "over": round(km - totaal),
        }


LADEN_TOT = 0.8  # onderweg laden tot 80 %: het laatste stuk gaat langzaam
ONBEKEND_VOL_KM = 250  # alleen een sensor met kilometers: hoe ver je met een volle accu komt is niet bekend
VERBRUIK_KWH_KM = 0.2  # op de snelweg
LAAD_GEMIDDELD = 0.7  # het vermogen zakt tijdens het laden: gemiddeld zo veel van het maximum
LAADSTOP_MIN = 5  # per stop: van de weg af, aansluiten en weer verder


def laadbereik(laden: Mapping[str, Any], km: float, terug: bool) -> tuple[float, float]:
    """Hoe ver je op deze rit komt zonder te laden, en hoe ver na elke laadstop (met reserve)."""
    bereik, heen = float(laden["bereik"]) * (1 - LAAD_RESERVE), float(laden.get("heen") or 0)
    etappe = float(laden.get("vol") or max(bereik, ONBEKEND_VOL_KM)) * (LADEN_TOT - LAAD_RESERVE)
    # Heen: wat je in deze reeks al gereden hebt gaat eraf. Terug: de hele heenreis.
    bereik -= heen if terug else max(0.0, heen - km)
    if terug and (laden.get("status") == LADEN_HEEN or bereik <= 0):
        bereik = etappe  # onderweg of bij de afspraak geladen
    return bereik, etappe


def laadtijd(laden: Mapping[str, Any] | None, km: float, terug: bool, vermogen: float) -> tuple[int, int]:
    """Geschatte tijd voor het laden onderweg: (minuten, aantal stops), op 5 minuten naar boven.
    Je laadt wat je tekortkomt, met het vermogen dat de auto aankan."""
    if not laden or laden.get("status") not in (LADEN_TERUG, LADEN_HEEN) or vermogen <= 0:
        return 0, 0
    bereik, etappe = laadbereik(laden, km, terug)
    tekort = km - max(bereik, 0.0)
    if tekort <= 0 or etappe <= 0:
        return 0, 0
    stops = math.ceil(tekort / etappe)
    minuten = tekort * VERBRUIK_KWH_KM / (vermogen * LAAD_GEMIDDELD) * 60 + stops * LAADSTOP_MIN
    return math.ceil(minuten / 5) * 5, stops


def laadtijd_toepassen(reis: dict[str, Any], minuten: int, stops: int, terug: bool = False) -> None:
    """Tel het laden mee: heen eerder weg, terug later thuis. Een laadstop is ook een pauze, dus die
    pauzes vervallen. `laad_basis` bewaart de rit zonder laden (zie zonder_laadtijd)."""
    reis.pop("laadtijd", None)
    if minuten <= 0:
        return
    pauze = int(reis.get("pauze_extra") or 0)
    vervalt = min(pauze, stops * PAUZE_MIN)
    minuten = max(minuten, vervalt)
    reis["laad_basis"] = {"minuten": reis["minuten"], "pauze_extra": pauze, "stops": stops}
    reis["laadtijd"] = minuten
    reis.pop("pauze_extra", None)
    if pauze > vervalt:
        reis["pauze_extra"] = pauze - vervalt
    _verschuif(reis, minuten - vervalt, terug)


def _verschuif(reis: dict[str, Any], bij: int, terug: bool) -> None:
    reis["minuten"] += bij
    veld, richting = ("thuis", 1) if terug else ("vertrek", -1)
    if (t := _als_datetime(reis.get(veld))) is not None:
        reis[veld] = (t + timedelta(minutes=bij * richting)).isoformat()


def _laadtijd_eraf(reis: dict[str, Any], terug: bool) -> None:
    if not (basis := reis.pop("laad_basis", None)):
        return
    _verschuif(reis, int(basis["minuten"]) - int(reis["minuten"]), terug)
    reis.pop("pauze_extra", None)
    if basis.get("pauze_extra"):
        reis["pauze_extra"] = basis["pauze_extra"]


def zonder_laadtijd(afspraak: Mapping[str, Any]) -> dict[str, Any]:
    """Kopie van een uitkomst met de rit zoals hij was voordat het laden (en doorrijden) erbij kwam,
    om opnieuw mee te rekenen. `laadtijd` blijft staan tot laadtijd_toepassen."""
    a = dict(afspraak)
    if "vertrek_nodig" in a:
        a["vertrek"] = a.pop("vertrek_nodig")
        a["aankomst"] = a.pop("aankomst_gepland", a.get("aankomst"))
    _laadtijd_eraf(a, False)
    if a.get("terug"):
        a["terug"] = dict(a["terug"])
        _laadtijd_eraf(a["terug"], True)
    return a


VERSCHOVEN_VENSTER_MIN = 120  # alleen melden in de laatste 2 uur voor vertrek


def vertrek_verschoven(
    ijkpunt: Mapping[str, Any] | None, afspraak: Mapping[str, Any], nu: datetime, drempel: int
) -> tuple[Mapping[str, Any], int]:
    """Is de vertrektijd minstens `drempel` minuten verschoven sinds het ijkpunt (de laatst gemelde
    stand)? Geeft het nieuwe ijkpunt en het verschil in minuten (min = eerder, 0 = niet melden).

    Kleine verschuivingen tellen op: het ijkpunt blijft dan staan. Een ander startpunt (je bent
    onderweg of ergens anders) of een andere marge is geen verschuiving door het verkeer."""
    nieuw = _als_datetime(afspraak.get("vertrek"))
    oud = _als_datetime((ijkpunt or {}).get("vertrek"))
    if ijkpunt is None or nieuw is None or oud is None:
        return afspraak, 0
    a, b = ijkpunt.get("van") or {}, afspraak.get("van") or {}
    verplaatst = (
        not a
        or not b
        or afstand_km((a["lat"], a["lon"]), (b["lat"], b["lon"])) > DICHT_BIJ_HUIS_KM
        or ijkpunt.get("marge") != afspraak.get("marge")
    )
    # Nog ver weg, of de vertrektijd was al geweest: stil bijhouden.
    if verplaatst or oud <= nu or min(oud, nieuw) - nu > timedelta(minutes=VERSCHOVEN_VENSTER_MIN):
        return afspraak, 0
    verschil = round((nieuw - oud).total_seconds() / 60)
    if abs(verschil) < drempel:
        return ijkpunt, 0
    return afspraak, verschil


def vanaf_huidige_plek(start: datetime, nu: datetime) -> bool:
    """Binnen 2 uur vertrek je waar je nu bent, anders van huis."""
    return start - nu < timedelta(hours=HUIDIGE_PLEK_UREN)


PAUZE_ELKE_MIN = 120  # na elke 2 uur onderweg …
PAUZE_MIN = 15  # … een kwartier pauze


def pauze_extra(rijtijd: int) -> int:
    """Pauzes onderweg: een kwartier na elke volle 2 uur, niet als je daarna al aankomt."""
    return max(0, (rijtijd - 1) // PAUZE_ELKE_MIN) * PAUZE_MIN if rijtijd > 0 else 0


def bouw_afspraak(
    kandidaat: Mapping[str, str],
    route: Route,
    *,
    nu: datetime,
    marge: int,
    van: tuple[float, float],
    naar: Mapping[str, Any],
    vensters: Iterable[Venster],
    spitsfactor: float | None,
    ndw: Mapping[str, Any] | None = None,
    verwachting: Iterable[Mapping[str, Any]] | None = None,
    tijdzone: Any = None,
    vanaf_huis: bool | None = None,
    pauzes: bool = True,
) -> dict[str, Any]:
    """Eén afspraak in precies het formaat van het attribuut `afspraken` van nu."""
    start = _als_datetime(kandidaat["start"])
    assert start is not None
    aankomst = start - timedelta(minutes=marge)
    vervoer = kandidaat.get("vervoer") or "auto"
    fiets = vervoer != "auto"  # fiets en OV: geen spits, NDW of regenmarge
    # OV: de echte vertrek- en aankomsttijd van de gekozen reis.
    if vervoer == "ov" and route.aankomst is not None:
        aankomst = route.aankomst

    # Route zonder verkeer (Valhalla, geen TomTom-sleutel): in de spits een geschatte vertraging.
    minuten = route.minuten
    geschat = False
    if not fiets and route.bron != BRON and route.rustig > 0:
        vertrek_rustig = aankomst - timedelta(minutes=route.rustig)
        if is_spits(vertrek_rustig.astimezone(tijdzone) if tijdzone else vertrek_rustig, vensters):
            minuten = route.rustig + max(1, round(route.rustig * SPITS_SCHATTING))
            geschat = True

    vertrek_tt = aankomst - timedelta(minutes=minuten)
    spits = spits_extra(
        minuten,
        route.rustig,
        vertrek_tt.astimezone(tijdzone) if tijdzone else vertrek_tt,
        vensters,
        spitsfactor,
    )
    if fiets:  # spits, NDW en regenvertraging gelden voor auto's (niet voor fiets of OV)
        spits, ndw, verwachting = 0, None, []
    ndw_extra = int((ndw or {}).get("extra", 0)) if (ndw or {}).get("ok") else 0
    ndw_km = int((ndw or {}).get("km", 0)) if (ndw or {}).get("ok") else 0
    extra = max(spits, ndw_extra)
    regen = regen_extra(
        verwachting or [],
        aankomst - timedelta(minutes=minuten + extra),
        aankomst,
        minuten,
        route.rustig,
    )
    # Lange ritten met de auto of fiets: pauzes meerekenen (OV: de reis zelf bepaalt de tijd).
    pauze = pauze_extra(minuten + extra + regen) if vervoer != "ov" and pauzes else 0
    totaal = minuten + extra + regen + pauze
    return {
        "titel": kandidaat["titel"],
        "start": kandidaat["start"],
        "locatie": kandidaat["locatie"],
        "minuten": totaal,
        "regen_extra": regen,
        "minuten_tomtom": minuten,
        "spits_extra": spits,
        "ndw_extra": ndw_extra,
        "ndw_km": ndw_km,
        # Wie meet: NDW (Nederland), het Verkeerscentrum (Vlaanderen) of allebei.
        "meetbron": " en ".join((ndw or {}).get("bronnen") or ["NDW"]) if ndw_km or ndw_extra else None,
        "minuten_rustig": route.rustig if route.rustig > 0 and not fiets else None,
        "berekend": nu.isoformat(),
        "bron": route.bron,
        "voorspeld": True,
        # Startpunt thuis? (Het oude script keek alleen naar "meer dan 2 uur van tevoren berekend".)
        "vanaf_huis": (not vanaf_huidige_plek(start, nu)) if vanaf_huis is None else vanaf_huis,
        "km": route.km,
        "route": " · ".join(route.wegen) if vervoer == "ov" else grote_wegen(route.wegen),
        "marge": marge,
        **({"marge_extra": extra} if (extra := extra_marge(kandidaat["titel"])) else {}),
        "van": {"lat": round(van[0], 5), "lon": round(van[1], 5)},
        "naar": {"lat": round(float(naar["lat"]), 5), "lon": round(float(naar["lon"]), 5)},
        "adres": naar.get("naam", ""),
        # Alleen ongeveer gevonden (bijv. alleen de postcode of de plaats): dan zegt de kaart dat.
        **({"adres_grof": True} if naar.get("grof") else {}),
        "straten": list(route.wegen),
        "aankomst": aankomst.isoformat(),
        "vertrek": (aankomst - timedelta(minutes=totaal)).isoformat(),
        "vervoer": vervoer,
        **({"delen": route.delen} if vervoer == "ov" else {}),
        **({"verkeer_geschat": True} if geschat else {}),
        **({"pauze_extra": pauze} if pauze else {}),
        **({"veer": True} if route.veer else {}),
        **({"zonder_veren": True} if route.zonder_veren else {}),
    }


TERUG_WEGKOMEN_MIN = 5  # na het einde van de afspraak: zo lang om weg te komen
TERUG_LIVE_MIN = 90  # binnen zoveel minuten voor het terugrijden: verkeer van nu en metingen


def terug_vertrek(eind: datetime, nu: datetime) -> datetime:
    """Wanneer je terug gaat: een paar minuten na het einde, of nu als dat al voorbij is."""
    return max(eind + timedelta(minutes=TERUG_WEGKOMEN_MIN), nu)


def terug_live(vertrek: datetime, nu: datetime) -> bool:
    return vertrek - nu <= timedelta(minutes=TERUG_LIVE_MIN)


def terug_nodig(terug: Mapping[str, Any] | None, vertrek: datetime, nu: datetime) -> bool:
    """De terugreis opnieuw rekenen? Live elke ronde (4 min), ver vooruit eens per uur, en altijd
    als de afspraak een andere eindtijd kreeg."""
    if not terug or terug.get("bron") not in BRONNEN:
        return True
    berekend, oud = _als_datetime(terug.get("berekend")), _als_datetime(terug.get("eind"))
    if berekend is None or oud is None:
        return True
    if abs((oud + timedelta(minutes=TERUG_WEGKOMEN_MIN) - vertrek).total_seconds()) > 60 and vertrek > nu:
        return True
    leeftijd = nu - berekend
    if terug_live(vertrek, nu):
        return leeftijd >= timedelta(minutes=4)
    return leeftijd >= timedelta(minutes=55)


def bouw_terug(
    route: Route,
    *,
    eind: datetime,
    vertrek: datetime,
    nu: datetime,
    vensters: Iterable[Venster],
    spitsfactor: float | None,
    vervoer: str = "auto",
    ndw: Mapping[str, Any] | None = None,
    tijdzone: Any = None,
    pauzes: bool = True,
) -> dict[str, Any]:
    """De terugreis na een afspraak: vooruit gerekend vanaf de vertrektijd, in dezelfde velden als
    een afspraak (minuten, minuten_rustig, spits_extra, …) zodat de kaart hem net zo kan tonen."""
    fiets = vervoer != "auto"
    # OV: de echte reis (de eerste die na het einde vertrekt).
    if vervoer == "ov" and route.vertrek is not None:
        vertrek = route.vertrek
    minuten = route.minuten
    lokaal = vertrek.astimezone(tijdzone) if tijdzone else vertrek
    geschat = False
    if not fiets and route.bron != BRON and route.rustig > 0 and is_spits(lokaal, vensters):
        minuten = route.rustig + max(1, round(route.rustig * SPITS_SCHATTING))
        geschat = True
    spits = 0 if fiets else spits_extra(minuten, route.rustig, lokaal, vensters, spitsfactor)
    if fiets:
        ndw = None
    ndw_extra = int((ndw or {}).get("extra", 0)) if (ndw or {}).get("ok") else 0
    ndw_km = int((ndw or {}).get("km", 0)) if (ndw or {}).get("ok") else 0
    extra = max(spits, ndw_extra)
    pauze = pauze_extra(minuten + extra) if vervoer != "ov" and pauzes else 0
    totaal = minuten + extra + pauze
    thuis = route.aankomst if vervoer == "ov" and route.aankomst is not None else vertrek + timedelta(minutes=totaal)
    return {
        "eind": eind.isoformat(),
        "vertrek": vertrek.isoformat(),
        "thuis": thuis.isoformat(),
        "minuten": totaal,
        "minuten_tomtom": minuten,
        "minuten_rustig": route.rustig if route.rustig > 0 and not fiets else None,
        "spits_extra": spits,
        "ndw_extra": ndw_extra,
        "ndw_km": ndw_km,
        "meetbron": " en ".join((ndw or {}).get("bronnen") or ["NDW"]) if ndw_km or ndw_extra else None,
        "regen_extra": 0,
        "km": route.km,
        "straten": list(route.wegen),
        "route": " · ".join(route.wegen) if vervoer == "ov" else grote_wegen(route.wegen),
        "bron": route.bron,
        "vervoer": vervoer,
        "live": terug_live(vertrek, nu),
        "voorspeld": not terug_live(vertrek, nu),
        "berekend": nu.isoformat(),
        **({"delen": route.delen} if vervoer == "ov" else {}),
        **({"verkeer_geschat": True} if geschat else {}),
        **({"pauze_extra": pauze} if pauze else {}),
        **({"veer": True} if route.veer else {}),
        **({"zonder_veren": True} if route.zonder_veren else {}),
    }


def lopend(afspraak: Mapping[str, Any] | None, nu: datetime) -> bool:
    """Is de afspraak bezig, of ben je nog op weg naar huis? (Tot een kwartier na thuiskomst.)"""
    if not afspraak:
        return False
    start, eind = _als_datetime(afspraak.get("start")), _als_datetime(afspraak.get("eind"))
    if start is None or eind is None or start > nu:
        return False
    terug = afspraak.get("terug") or {}
    thuis = _als_datetime(terug.get("thuis"))
    if thuis is not None:
        # Na het einde wordt de terugreis steeds 'vanaf nu' gerekend, waardoor 'thuis' meeschuift:
        # begrens op vertrekken kort na het einde, anders blijft de afspraak eeuwig staan.
        try:
            minuten = int(terug.get("minuten") or 0)
        except (TypeError, ValueError):
            minuten = 0
        if minuten > 0:
            thuis = min(thuis, eind + timedelta(minutes=TERUG_WEGKOMEN_MIN + minuten))
    grens = (thuis or eind + timedelta(hours=1)) + timedelta(minutes=15)
    return nu < max(grens, eind + timedelta(minutes=TERUG_WEGKOMEN_MIN))


KETEN_THUIS_MIN = 30  # minder dan een half uur thuis tussen twee afspraken: dan rijd je door
SNELHEID_KMH = {"auto": 55, "fiets": 16, "ov": 25}  # grove schatting, met 30 % omweg


def schat_minuten(km: float, vervoer: str = "auto") -> int:
    """Ruwe reistijd voor een afstand in rechte lijn (om te kiezen of je tussendoor naar huis gaat)."""
    return round(km * 1.3 / SNELHEID_KMH.get(vervoer, 55) * 60)


def vorige_in_keten(
    afspraken: Iterable[Mapping[str, Any]], kandidaat: Mapping[str, Any], tijdzone: Any = None
) -> dict[str, Any] | None:
    """De afspraak die op dezelfde dag het laatst eindigt vóór deze begint (met adres en eindtijd)."""
    start = _als_datetime(kandidaat["start"])
    if start is None:
        return None
    dag = (start.astimezone(tijdzone) if tijdzone else start).date()
    beste: tuple[datetime, Mapping[str, Any]] | None = None
    for a in afspraken:
        if a.get("titel") == kandidaat["titel"] and a.get("start") == kandidaat["start"]:
            continue
        begin, eind = _als_datetime(a.get("start")), _als_datetime(a.get("eind"))
        if begin is None or eind is None or not a.get("naar") or begin >= start or eind > start:
            continue
        if (eind.astimezone(tijdzone) if tijdzone else eind).date() != dag:
            continue
        if beste is None or eind > beste[0]:
            beste = (eind, a)
    return dict(beste[1]) if beste else None


def doorrijden(vorige: Mapping[str, Any], start: datetime, marge: int, naar_huis: int, huis_naar: int) -> bool:
    """Rijd je door, of ga je tussendoor naar huis? Door als je minder dan een half uur thuis zou zijn."""
    eind = _als_datetime(vorige.get("eind"))
    if eind is None:
        return False
    tussen = (start - timedelta(minutes=marge) - eind).total_seconds() / 60
    return tussen - naar_huis - huis_naar < KETEN_THUIS_MIN


def keten_toepassen(afspraak: dict[str, Any]) -> None:
    """Rijd je door vanaf een vorige afspraak, dan kun je pas weg als die afgelopen is. Is de rit
    daarvoor te krap, dan wordt het vertrek het einde van de vorige afspraak en zegt `krap` hoeveel
    minuten marge je kwijt bent (of je dan echt te laat komt, staat in `aankomst`)."""
    afspraak.pop("te_laat", None)  # oude naam (beta.4–8)
    if not afspraak.get("vanaf_eind"):
        afspraak.pop("krap", None)
        return
    afspraak.setdefault("vertrek_nodig", afspraak["vertrek"])
    afspraak.setdefault("aankomst_gepland", afspraak["aankomst"])
    nodig = _als_datetime(afspraak["vertrek_nodig"])
    eind = _als_datetime(afspraak["vanaf_eind"])
    if nodig is None or eind is None or nodig >= eind:
        afspraak["vertrek"], afspraak["aankomst"] = afspraak["vertrek_nodig"], afspraak["aankomst_gepland"]
        afspraak.pop("krap", None)
        return
    laat = round((eind - nodig).total_seconds() / 60)
    afspraak["krap"] = laat
    afspraak["vertrek"] = eind.isoformat()
    aankomst = _als_datetime(afspraak["aankomst_gepland"])
    if aankomst is not None:
        afspraak["aankomst"] = (aankomst + timedelta(minutes=laat)).isoformat()


def nu_vertrekken(afspraken: Iterable[Mapping[str, Any]], nu: datetime) -> list[dict[str, Any]]:
    """Afspraken waarvoor je nu weg moet (vertrektijd voorbij, nog niet begonnen), vroegste vertrek eerst."""
    uit = []
    for a in afspraken:
        start, vertrek = _als_datetime(a.get("start")), _als_datetime(a.get("vertrek"))
        if start is not None and vertrek is not None and vertrek <= nu < start:
            uit.append((vertrek, dict(a)))
    return [a for _, a in sorted(uit, key=lambda x: x[0])]


def volgend_omslagpunt(afspraken: Iterable[Mapping[str, Any]], nu: datetime) -> datetime | None:
    """Eerstvolgende vertrek- of begintijd na nu: dan kan 'nu vertrekken' veranderen."""
    tijden = [
        t
        for a in afspraken
        for t in (_als_datetime(a.get("vertrek")), _als_datetime(a.get("start")))
        if t is not None and t > nu
    ]
    return min(tijden, default=None)


def volgende(afspraken: Iterable[Mapping[str, Any]], nu: datetime) -> dict[str, Any] | None:
    """De eerstvolgende afspraak die nog niet begonnen is."""
    for a in afspraken:
        start = _als_datetime(a.get("start"))
        if start is not None and start > nu:
            return dict(a)
    return None


# ---------- Nu naar huis ----------


def binnen_tijden(nu: datetime, dagen: Iterable[int], van: str, tot: str) -> bool:
    """Ligt dit moment op een gekozen dag (0 = maandag) tussen de tijden? Loopt het venster over
    middernacht (22:00-06:00), dan hoort de nacht bij de dag waarop het begon."""
    begin, eind, tijd = time.fromisoformat(van), time.fromisoformat(tot), nu.time()
    dagen = set(dagen)
    if begin < eind:
        return nu.weekday() in dagen and begin <= tijd < eind
    return (nu.weekday() in dagen and tijd >= begin) or ((nu.weekday() - 1) % 7 in dagen and tijd < eind)


def vertraging(reis: Mapping[str, Any]) -> tuple[int | None, int | None]:
    """Minuten en procenten langer dan je snelste route op een lege weg; (None, None) als dat niet te
    zeggen is. Omrijden voor een file telt dus mee: `minuten_normaal` hoort bij de gewone route.
    Pauzes en het laden tellen niet mee: dat is geen vertraging."""
    rustig = reis.get("minuten_rustig")
    # Zonder TomTom weten we alleen iets van het verkeer waar het gemeten wordt.
    onbekend = reis.get("bron") != BRON and not reis.get("ndw_km")
    if not rustig or onbekend:
        return None, None
    rustig = min(rustig, reis.get("minuten_normaal") or rustig)
    minuten = max(0, reis["minuten"] - int(reis.get("pauze_extra") or 0) - int(reis.get("laadtijd") or 0) - rustig)
    return minuten, round(minuten / rustig * 100)


def meld_vertraging(
    gemeld: int | None, minuten: int, procent: int | None, grens_min: int, grens_pct: int
) -> tuple[int | None, str | None]:
    """Moet er iets gemeld worden? Geeft (vertraging bij de laatste melding, soort).

    Zijn beide grenzen ingevuld, dan moeten ze allebei gehaald zijn; 0 = die grens telt niet mee.
    Na een melding volgt pas weer een als het duidelijk erger is, en 'voorbij' als er minder dan de
    helft van de grens over is (anders blijft het heen en weer gaan rond de grens)."""
    if grens_min <= 0 and grens_pct <= 0:
        return None, None

    def boven(deel: float) -> bool:
        return (grens_min <= 0 or minuten >= grens_min * deel) and (
            grens_pct <= 0 or (procent or 0) >= grens_pct * deel
        )

    if gemeld is None:
        return (minuten, "vertraging") if boven(1) else (None, None)
    if not boven(0.5):
        return None, "voorbij"
    if boven(1) and minuten >= gemeld + max(5, grens_min):
        return minuten, "erger"
    return gemeld, None
