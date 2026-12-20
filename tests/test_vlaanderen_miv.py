"""Gemeten snelheden op de Vlaamse snelwegen (MIV): lezen en naast de route leggen."""

from __future__ import annotations

from bronnen import vlaanderen_miv as miv
from bronnen.tomtom import Route

_CONFIG = b"""<?xml version="1.0" encoding="UTF-8"?><mivconfig>
<meetpunt unieke_id="1"><beschrijvende_id>H1L10</beschrijvende_id><Ident_8>A0120002</Ident_8>
<Kmp_Rsys>20,5</Kmp_Rsys><lengtegraad_EPSG_4326>4,4</lengtegraad_EPSG_4326><breedtegraad_EPSG_4326>51,1</breedtegraad_EPSG_4326></meetpunt>
<meetpunt unieke_id="2"><Ident_8>A0120321</Ident_8><Kmp_Rsys>20,5</Kmp_Rsys>
<lengtegraad_EPSG_4326>4,4</lengtegraad_EPSG_4326><breedtegraad_EPSG_4326>51,1</breedtegraad_EPSG_4326></meetpunt>
<meetpunt unieke_id="3"><Ident_8>NULL</Ident_8><Kmp_Rsys>NULL</Kmp_Rsys>
<lengtegraad_EPSG_4326>NULL</lengtegraad_EPSG_4326><breedtegraad_EPSG_4326>NULL</breedtegraad_EPSG_4326></meetpunt>
</mivconfig>"""


def test_config_alleen_hoofdrijbaan():
    # Een oprit (A0120321) en een meetpunt zonder plaats vallen weg.
    assert miv.lees_config(_CONFIG) == {"1": ("A0120002", 20.5, 51.1, 4.4)}
    assert miv.lees_config(b"<kapot") == {}


def _meetpunt(uid: str, snelheden: dict[str, tuple[int, int]], *, defect: str = "0", tijd: str = "20:56") -> str:
    data = "".join(
        f'<meetdata klasse_id="{k}"><verkeersintensiteit>{n}</verkeersintensiteit>'
        f"<voertuigsnelheid_harmonisch>{v}</voertuigsnelheid_harmonisch></meetdata>"
        for k, (n, v) in snelheden.items()
    )
    return (
        f'<meetpunt unieke_id="{uid}"><tijd_waarneming>2026-12-20T{tijd}:00+01:00</tijd_waarneming>'
        f"<beschikbaar>1</beschikbaar><defect>{defect}</defect><geldig>0</geldig>{data}</meetpunt>"
    )


def test_snelheden_lezen():
    xml = (
        "<miv><tijd_publicatie>2026-12-20T20:57:59+01:00</tijd_publicatie>"
        + _meetpunt("1", {"1": (5, 30), "2": (10, 100), "3": (10, 50)})  # klasse 1 (moto's) telt niet
        + _meetpunt("2", {"2": (0, 252)})  # geen auto's: geen snelheid
        + _meetpunt("3", {"2": (10, 100)}, defect="2")
        + _meetpunt("4", {"2": (10, 100)}, tijd="20:30")  # te oud
        + _meetpunt("5", {"2": (4, 254)})  # berekening niet mogelijk
        + "</miv>"
    ).encode()
    uit = miv.lees_snelheden(xml)
    assert list(uit) == ["1"]
    v, n = uit["1"]
    assert n == 20 and abs(v - 20 / (10 / 100 + 10 / 50)) < 1e-9  # harmonisch: 66,7 km/u


def _route() -> Route:
    # 10 km recht naar het zuiden langs lon 4.4, 120 km/u volgens de route (30 s per km).
    punten = [(51.20 - i * 0.009, 4.4) for i in range(11)]
    return Route(minuten=5, rustig=5, km=10, wegen=["A12"], punten=punten, voortgang=[(i, 30 * i) for i in range(11)])


def _config() -> dict[str, miv.Meetpunt]:
    cfg: dict[str, miv.Meetpunt] = {}
    for i in range(11):
        lat = 51.20 - i * 0.009
        # Eigen rijbaan op de route (twee rijstroken), de andere 20 m links ervan (naar het zuiden: oost).
        cfg[f"e{i}a"] = ("A0120002", 30 - i, lat, 4.40003)
        cfg[f"e{i}b"] = ("A0120002", 30 - i, lat, 4.39997)
        cfg[f"o{i}"] = ("A0120001", 30 - i, lat, 4.40029)
    return cfg


def test_vergelijk_rustig_en_file():
    cfg = _config()
    snel = {k: (120.0, 10) for k in cfg}
    uit = miv.vergelijk(_route(), cfg, snel)
    assert uit["ok"] and uit["extra"] == 0 and uit["km"] == 10 and len(uit["stukken"]) == 10
    # File op km 3-6 van de eigen rijbaan (30 km/u): 4× langer over 3 km.
    for i in (3, 4, 5, 6):
        snel[f"e{i}a"] = snel[f"e{i}b"] = (30.0, 10)
    uit = miv.vergelijk(_route(), cfg, snel)
    # Stukken 3-4, 4-5, 5-6: 120 s in plaats van 30 s; 2-3 en 6-7 voor de helft: 75 s.
    assert [s["ndw"] for s in uit["stukken"][2:7]] == [75, 120, 120, 120, 75]
    assert uit["extra"] == 6  # (2 × 42 + 3 × 87 s) / 60 = 5,75, naar boven afgerond


def test_vergelijk_andere_rijbaan_telt_niet():
    cfg = _config()
    snel = {k: (120.0, 10) for k in cfg}
    for i in range(11):
        snel[f"o{i}"] = (20.0, 10)  # file aan de overkant
    assert miv.vergelijk(_route(), cfg, snel)["extra"] == 0
    # Alleen de andere rijbaan in de buurt: geen meting.
    alleen_overkant = {k: v for k, v in cfg.items() if k.startswith("o")}
    assert not miv.vergelijk(_route(), alleen_overkant, snel)["ok"]


def test_vergelijk_zonder_gegevens():
    assert not miv.vergelijk(_route(), _config(), {})["ok"]
    ver_weg = {"x": ("A0120002", 1.0, 50.0, 3.0), "y": ("A0120002", 2.0, 50.01, 3.0)}
    assert not miv.vergelijk(_route(), ver_weg, {"x": (50.0, 1), "y": (50.0, 1)})["ok"]
