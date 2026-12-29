"""Constanten voor Reistijd naar afspraken."""

from __future__ import annotations

DOMAIN = "reistijd_afspraken"
NAAM = "Reistijd naar afspraken"

# Config entry (data): alleen wat bij het instellen hoort en geheim is.
CONF_API_KEY = "api_key"

# Options: alles wat je later wilt kunnen aanpassen.
CONF_AGENDAS = "agendas"
CONF_WERK_AGENDAS = "werk_agendas"
CONF_GEEN_WERK = "geen_werk_entiteit"
CONF_PERSOON = "persoon"
CONF_THUIS = "thuis_zone"
CONF_MARGE = "marge"
CONF_MARGE_ENTITEIT = "marge_entiteit"
CONF_SPITSTIJDEN = "spitstijden"
CONF_WEER = "weer_entiteit"
CONF_NDW = "ndw"
CONF_HELE_DAG = "hele_dag_tijd"  # hele-dag-afspraken meenemen, uitgaande van deze tijd (leeg: overslaan)
CONF_PAUZES = "pauzes"  # na elke 2 uur onderweg een kwartier pauze meetellen
CONF_TOMTOM = "tomtom"  # TomTom gebruiken (de sleutel blijft bewaard als dit uit staat)
CONF_FLITSERS = "flitsers"
CONF_UITSLUITEN = "uitgesloten_titels"
CONF_DAGEN = "dagen_vooruit"
CONF_INTERVAL = "interval_minuten"
CONF_RITTEN_IMPORT = "ritten_importeren_van"
CONF_FIETS = "fiets_woorden"
CONF_OV = "ov_woorden"
CONF_FIETSTYPE = "fiets_type"
CONF_VEREN_VERMIJDEN = "veren_vermijden"  # liever omrijden dan met een veer
CONF_TERUGREIS = "terugreis"  # na de afspraak: de reis terug naar huis
CONF_ZONDER_ADRES = "zonder_adres"  # agenda-items zonder adres als vermelding in de lijst
CONF_VERSCHUIVING = "verschuiving_min"  # event als de vertrektijd zoveel minuten verschuift (0: uit)
# Laadcheck: actieradius (volle accu, km) en/of een sensor van het voertuig (km, mijl of accu in %).
CONF_AUTO_BEREIK = "auto_bereik"
CONF_AUTO_BEREIK_SENSOR = "auto_bereik_sensor"
CONF_LAADTIJD = "laadtijd"  # laden onderweg meetellen in de vertrektijd (auto)
CONF_LAADVERMOGEN = "laadvermogen"  # hoe snel de auto kan snelladen (kW)
CONF_FIETS_BEREIK = "fiets_bereik"
CONF_FIETS_BEREIK_SENSOR = "fiets_bereik_sensor"
CONF_LAADPALEN = "laadpalen"  # laadpalen op de kaart (auto)
# Nu naar huis: de reistijd vanaf waar je bent, ook zonder afspraak (standaard uit).
CONF_NAAR_HUIS = "naar_huis_aan"
CONF_NAAR_HUIS_DAGEN = "naar_huis_dagen"
CONF_NAAR_HUIS_VAN = "naar_huis_van"
CONF_NAAR_HUIS_TOT = "naar_huis_tot"
CONF_NAAR_HUIS_INTERVAL = "naar_huis_interval"
CONF_NAAR_HUIS_VERTRAGING = "naar_huis_vertraging"  # event vanaf zoveel minuten vertraging (0: niet op minuten)
CONF_NAAR_HUIS_PERCENTAGE = "naar_huis_percentage"  # en/of vanaf zoveel procent
CONF_NAAR_HUIS_VERVOER = "naar_huis_vervoer"
CONF_KETEN_AGENDAS = "keten_agendas"  # afspraken uit deze agenda's: doorrijden vanaf de vorige afspraak

STANDAARD_MARGE = 10
STANDAARD_VERSCHUIVING = 5
STANDAARD_LAADVERMOGEN = 100
WEEKDAGEN = ["ma", "di", "wo", "do", "vr", "za", "zo"]
WERKDAGEN = WEEKDAGEN[:5]
STANDAARD_NAAR_HUIS_VAN = "08:00:00"
STANDAARD_NAAR_HUIS_TOT = "18:00:00"
STANDAARD_NAAR_HUIS_INTERVAL = 15
STANDAARD_NAAR_HUIS_VERTRAGING = 10
STANDAARD_SPITSTIJDEN = "07:00-09:00, 16:00-18:30"
STANDAARD_UITSLUITEN = "thuis werken, thuiswerken"
STANDAARD_FIETS = "fiets, 🚲, 🚴"
STANDAARD_OV = "ov, trein, 🚆, 🚌"
# Agenda's waarvan de afspraken standaard met de fiets of het OV gaan (een woord in de titel gaat voor).
CONF_FIETS_AGENDAS = "fiets_agendas"
CONF_OV_AGENDAS = "ov_agendas"
# Woorden die in een fiets- of OV-agenda toch de auto kiezen.
AUTO_WOORDEN = ("auto", "🚗", "🚙")
STANDAARD_FIETSTYPE = "gewoon"
FIETSTYPES = ["gewoon", "e-bike", "racefiets"]
STANDAARD_DAGEN = 31
STANDAARD_INTERVAL = 10
MAX_AFSPRAKEN = 25
MAX_ZONDER_ADRES = 30  # agenda-items zonder adres (vermeldingen)
MAX_ZONDER_ROUTE = 50  # agenda-items met een adres maar zonder (automatische) route

# Vervoer per afspraak (attribuut `vervoer`).
AUTO = "auto"
FIETS = "fiets"
OV = "ov"
VERVOER = [AUTO, FIETS, OV]

# Ritten leren
RIT_TIMEOUT_UUR = 3
RIT_VENSTER_MIN = 30
RITTEN_BEWAREN = 50

EVENT_RIT_GELOGD = f"{DOMAIN}_rit_gelogd"
EVENT_VERTREKKEN = f"{DOMAIN}_vertrekken"  # op de vertrektijd, eenmaal per afspraak
EVENT_VELDEN = (
    "titel",
    "start",
    "vertrek",
    "aankomst",
    "locatie",
    "adres",
    "minuten",
    "route",
    "vervoer",
    "laadtijd",
    "veer",
)
EVENT_VERSCHOVEN = f"{DOMAIN}_vertrek_verschoven"  # de vertrektijd is eerder of later geworden
EVENT_NAAR_HUIS = f"{DOMAIN}_naar_huis"  # de vertraging naar huis komt boven je grens, wordt erger of is voorbij
SERVICE_HERBEREKENEN = "herberekenen"
SERVICE_POPUP_OPENEN = "popup_openen"
SERVICE_POPUP_SLUITEN = "popup_sluiten"
SIGNAAL_POPUP = f"{DOMAIN}_popup"  # dispatcher: kaarten die meeluisteren openen hun popup

KAART_URL = f"/{DOMAIN}/reistijd-afspraken-card.js"
MAPLIBRE_URL = f"/{DOMAIN}/maplibre"  # naast de kaart: die zoekt de bestanden daar
