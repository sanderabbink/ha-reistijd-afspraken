import logging
from unittest.mock import AsyncMock

import aiohttp
import pytest
from aiohttp.client_reqrep import RequestInfo
from bronnen import adres, pdok
from multidict import CIMultiDict, CIMultiDictProxy
from yarl import URL

ARNHEM = {"lat": 51.98, "lon": 5.90, "naam": "Zijpendaalseweg 24A, 6814CL Arnhem", "plaatsen": ["Arnhem", "Arnhem"]}
SLUIS = {"lat": 51.3, "lon": 3.4, "naam": "1 Novemberstraat, Sluis", "plaatsen": ["Sluis", "Sluis"]}
UTRECHT = {"lat": 52.0, "lon": 5.1, "naam": "Emmerich Kálmánlaan 5, Utrecht", "plaatsen": ["Utrecht", "Utrecht"]}
DUSSELDORF = {"lat": 51.22, "lon": 6.77, "naam": "Königsallee 1, Düsseldorf", "land": "de", "bron": "nominatim"}
ARNHEM_OSM = {"lat": 51.9876, "lon": 5.9024, "naam": "24, Zijpendaalseweg, Arnhem", "land": "nl", "bron": "nominatim"}


def test_buitenland():
    assert adres.buitenland("Königsallee 1, 40212 Düsseldorf, Deutschland")
    assert adres.buitenland("Grote Markt 1, 1000 Brussel, België")
    assert adres.buitenland("Andreasstraße 2, 40213 Düsseldorf")  # Duitse postcode
    assert adres.buitenland("10 Downing St, London, United Kingdom")
    assert not adres.buitenland("Zijpendaalseweg 24, 6814 CL Arnhem, Nederland")
    assert not adres.buitenland("Stationsplein 1, Arnhem")
    assert not adres.buitenland("Hauptstraße 5, Emmerich am Rhein")  # kan PDOK niet aan zien
    assert not adres.buitenland("Postbus 12345, 6800 AB Arnhem")  # Nederlandse postcode ernaast


def test_plaats_klopt():
    assert adres.plaats_klopt("Stationsplein 1, Arnhem", ARNHEM)
    assert adres.plaats_klopt("zijpendaalseweg 24 ARNHEM", ARNHEM)
    assert not adres.plaats_klopt("Hauptstraße 5, Emmerich am Rhein", UTRECHT)
    assert not adres.plaats_klopt("Arnhemseweg 5, Apeldoorn", {**ARNHEM, "plaatsen": ["Arnhem-Zuid"]})
    assert adres.plaats_klopt("Iets zonder plaats", {"lat": 1, "lon": 2, "naam": "x"})  # niets te controleren


def test_taalcode():
    assert adres.taalcode("nl") == "nl-NL"
    assert adres.taalcode("de") == "de-DE"
    assert adres.taalcode("en-GB") == "en-GB"
    assert adres.taalcode("pt-BR") == "pt-BR"
    assert adres.taalcode("sv") == "en-GB"
    assert adres.taalcode(None) == "en-GB"


def test_pdok_plaatsen():
    data = {
        "response": {
            "docs": [
                {
                    "weergavenaam": "Stationsplein 1, 6811KG Arnhem",
                    "woonplaatsnaam": "Arnhem",
                    "gemeentenaam": "Arnhem",
                    "centroide_ll": "POINT(5.9 51.98)",
                }
            ]
        }
    }
    assert pdok.lees_antwoord(data)["plaatsen"] == ["Arnhem", "Arnhem"]


def test_lees_nominatim_en_tomtom():
    nom = [
        {
            "lat": "51.2258872",
            "lon": "6.7778305",
            "display_name": "Königsallee 1, Düsseldorf",
            "address": {"country_code": "de"},
        }
    ]
    assert adres.lees_nominatim(nom) == {
        "lat": 51.2258872,
        "lon": 6.7778305,
        "naam": "Königsallee 1, Düsseldorf",
        "land": "de",
        "bron": "nominatim",
    }
    assert adres.lees_nominatim([]) is None
    assert adres.lees_nominatim({"error": "x"}) is None
    tt = {
        "results": [
            {
                "position": {"lat": 50.85, "lon": 4.35},
                "poi": {"name": "Stadhuis"},
                "address": {"freeformAddress": "Grote Markt 1, 1000 Brussel", "countryCode": "BE"},
            }
        ]
    }
    assert adres.lees_tomtom(tt) == {
        "lat": 50.85,
        "lon": 4.35,
        "naam": "Stadhuis, Grote Markt 1, 1000 Brussel",
        "land": "be",
        "bron": "tomtom",
    }
    assert adres.lees_tomtom({"results": []}) is None


@pytest.fixture
def bronnen(monkeypatch):
    nep = {
        "pdok": AsyncMock(return_value=None),
        "nominatim": AsyncMock(return_value=None),
        "tomtom": AsyncMock(return_value=None),
    }
    monkeypatch.setattr(pdok, "zoek_adres", nep["pdok"])
    monkeypatch.setattr(adres, "_nominatim", nep["nominatim"])
    monkeypatch.setattr(adres, "_tomtom", nep["tomtom"])
    return nep


async def test_nederlands_adres_alleen_pdok(bronnen):
    bronnen["pdok"].return_value = ARNHEM
    assert await adres.zoek_adres(None, "Zijpendaalseweg 24, 6814 CL Arnhem, Nederland") == ARNHEM
    bronnen["nominatim"].assert_not_called()


async def test_buitenland_slaat_pdok_over(bronnen):
    bronnen["nominatim"].return_value = DUSSELDORF
    assert await adres.zoek_adres(None, "Königsallee 1, 40212 Düsseldorf, Duitsland") == DUSSELDORF
    bronnen["pdok"].assert_not_called()


async def test_verkeerde_pdok_treffer_wordt_vervangen(bronnen):
    bronnen["pdok"].return_value = UTRECHT
    bronnen["nominatim"].return_value = {**DUSSELDORF, "naam": "Hauptstraße, Emmerich am Rhein"}
    punt = await adres.zoek_adres(None, "Hauptstraße 5, Emmerich am Rhein")
    assert punt["land"] == "de"


async def test_twijfel_maar_wereld_zegt_nederland_houdt_pdok(bronnen):
    # 'Den Haag' staat in PDOK als 's-Gravenhage: plaats klopt niet, maar het adres ligt wel in NL.
    haag = {"lat": 52.08, "lon": 4.31, "naam": "Spui 70, 's-Gravenhage", "plaatsen": ["'s-Gravenhage"]}
    bronnen["pdok"].return_value = haag
    bronnen["nominatim"].return_value = {**ARNHEM_OSM, "lat": 52.0, "lon": 4.0}
    assert await adres.zoek_adres(None, "Spui 70, Den Haag") == haag


async def test_naam_vooraan_wordt_weggelaten(bronnen):
    bronnen["nominatim"].side_effect = [None, DUSSELDORF]
    punt = await adres.zoek_adres(None, "Weinhaus Tante Anna, Andreasstraße 2, 40213 Düsseldorf, Duitsland")
    assert punt == DUSSELDORF
    vragen = [c.args[1] for c in bronnen["nominatim"].call_args_list]
    assert vragen == [
        {"q": "Weinhaus Tante Anna, Andreasstraße 2, 40213 Düsseldorf, Duitsland", "countrycodes": "de"},
        {"q": "Andreasstraße 2, 40213 Düsseldorf, Duitsland", "countrycodes": "de"},
    ]


def test_nominatim_vragen():
    # Adres uit Google Agenda dat Nominatim als vrije tekst niet vindt.
    vragen, grof = adres.nominatim_vragen("Friedrichstraße 21-7, 60323 Frankfurt am Main-Innenstadt II, Duitsland")
    assert vragen[-1] == {"street": "Friedrichstraße 21", "postalcode": "60323", "countrycodes": "de"}
    assert grof == {"postalcode": "60323", "countrycodes": "de"}
    vragen, grof = adres.nominatim_vragen("Grote Markt 1, 1000 Brussel, België")
    assert vragen[-1] == {"street": "Grote Markt 1", "postalcode": "1000", "countrycodes": "be"}
    vragen, grof = adres.nominatim_vragen("Hauptstraße 5, Emmerich am Rhein")
    assert grof is None and all("q" in v for v in vragen)
    vragen, _ = adres.nominatim_vragen("Rue de la Loi 16/18, 1000 Bruxelles")
    assert vragen[-1] == {"street": "Rue de la Loi 16", "postalcode": "1000"}


async def test_gestructureerd_en_postcode_als_laatste(bronnen):
    frankfurt = {"lat": 50.11, "lon": 8.66, "naam": "21, Friedrichstraße, Frankfurt", "land": "de", "bron": "nominatim"}
    q = "Friedrichstraße 21-7, 60323 Frankfurt am Main-Innenstadt II, Duitsland"
    bronnen["nominatim"].side_effect = [None, None, frankfurt]
    assert await adres.zoek_adres(None, q) == frankfurt
    assert "street" in bronnen["nominatim"].call_args.args[1]
    # Straat onvindbaar en geen TomTom: dan het midden van de postcode, gemarkeerd als grof.
    bronnen["nominatim"].reset_mock()
    bronnen["nominatim"].side_effect = [None, None, None, frankfurt]
    assert await adres.zoek_adres(None, q) == {**frankfurt, "grof": True}
    assert bronnen["nominatim"].call_args.args[1] == {"postalcode": "60323", "countrycodes": "de"}


async def test_tomtom_als_laatste_met_sleutel(bronnen):
    brussel = {"lat": 50.85, "lon": 4.35, "naam": "Grote Markt 1, Brussel", "land": "be", "bron": "tomtom"}
    bronnen["tomtom"].return_value = brussel
    assert await adres.zoek_adres(None, "Stadhuis, Grote Markt 1, 1000 Brussel, België") is None  # geen sleutel
    bronnen["tomtom"].assert_not_called()
    punt = await adres.zoek_adres(
        None, "Stadhuis, Grote Markt 1, 1000 Brussel, België", tomtom_sleutel="k", taal="nl-NL"
    )
    assert punt == brussel


async def test_niets_bereikbaar_is_fout_en_geen_niet_gevonden(bronnen):
    bronnen["nominatim"].side_effect = TimeoutError
    with pytest.raises(adres.AdresFout):
        await adres.zoek_adres(None, "Königsallee 1, 40212 Düsseldorf, Duitsland")
    # Adres zonder plaats en een PDOK-treffer met de goede straat: die gebruiken we dan.
    bronnen["pdok"].return_value = UTRECHT
    assert await adres.zoek_adres(None, "Emmerich Kálmánlaan 5") == UTRECHT
    # Noemt het adres een andere plaats, dan liever een fout (later opnieuw) dan de verkeerde plaats.
    with pytest.raises(adres.AdresFout):
        await adres.zoek_adres(None, "Emmerich Kálmánlaan 5, Utreg")
    # Wel bereikbaar maar niets gevonden: None (wordt onthouden als 'niet gevonden').
    bronnen["nominatim"].side_effect = None
    bronnen["pdok"].return_value = None
    assert await adres.zoek_adres(None, "Königsallee 1, 40212 Düsseldorf, Duitsland") is None


HOEK = {
    "lat": 51.98,
    "lon": 4.13,
    "naam": "Hoek van Holland, Rotterdam, Zuid-Holland",
    "plaatsen": ["Hoek van Holland", "Rotterdam"],
}
NIJKERK_OSM = {
    "lat": 52.22,
    "lon": 5.49,
    "naam": "Hart van Holland, 4, Berencamperweg, Nijkerk",
    "land": "nl",
    "bron": "nominatim",
}


def test_naam_klopt():
    assert not adres.naam_klopt("Hart van Holland, Nijkerk", HOEK)
    assert adres.naam_klopt("Zijpendaalseweg 24, Arnhem", ARNHEM)
    assert adres.naam_klopt("Burg. de Withstraat 3, Arnhem", {"naam": "Burgemeester de Withstraat 3, Arnhem"})
    assert adres.naam_klopt("Spui 70, Den Haag", {"naam": "Spui 70, 's-Gravenhage"})


async def test_vage_pdok_treffer_verliest_van_nominatim(bronnen):
    # PDOK: 'Hart van Holland' → 'Hoek van Holland'. Nominatim vindt de zaal in Nijkerk, ook in NL.
    bronnen["pdok"].return_value = HOEK
    bronnen["nominatim"].return_value = NIJKERK_OSM
    assert await adres.zoek_adres(None, "Hart van Holland, Nijkerk") == NIJKERK_OSM
    assert await adres.zoek_adres(None, "Hart van Holland") == NIJKERK_OSM


async def test_vage_treffer_en_niets_elders_zoekt_op_de_rest(bronnen):
    nijkerk = {"lat": 52.22, "lon": 5.48, "naam": "Nijkerk, Nijkerk, Gelderland", "plaatsen": ["Nijkerk", "Nijkerk"]}
    bronnen["pdok"].side_effect = [HOEK, nijkerk]
    assert await adres.zoek_adres(None, "Hart van Holland, Nijkerk") == {**nijkerk, "grof": True}
    # Zonder rest: liever 'niet gevonden' dan een verkeerde plek.
    bronnen["pdok"].side_effect = None
    bronnen["pdok"].return_value = HOEK
    assert await adres.zoek_adres(None, "Hart van Holland") is None
    # Wereld onbereikbaar: fout (later opnieuw), niet de vage treffer onthouden.
    bronnen["nominatim"].side_effect = TimeoutError
    with pytest.raises(adres.AdresFout):
        await adres.zoek_adres(None, "Hart van Holland")


async def test_thuis_buiten_nederland_slaat_pdok_over(bronnen):
    gent = {"lat": 51.05, "lon": 3.72, "naam": "Korenmarkt 1, Gent", "land": "be", "bron": "nominatim"}
    bronnen["nominatim"].return_value = gent
    assert await adres.zoek_adres(None, "Korenmarkt 1, Gent", thuisland="BE") == gent
    bronnen["pdok"].assert_not_called()
    # Noemt het adres zelf Nederland, dan toch PDOK.
    bronnen["pdok"].return_value = ARNHEM
    assert await adres.zoek_adres(None, "Zijpendaalseweg 24, 6814 CL Arnhem", thuisland="BE") == ARNHEM
    # Thuis in Nederland: zoals altijd eerst PDOK.
    assert await adres.zoek_adres(None, "Zijpendaalseweg 24, Arnhem", thuisland="NL") == ARNHEM


async def test_een_woord_niet_in_het_buitenland(bronnen):
    # 'Thuis' en 'Online' zijn geen adres: geen café met die naam in Frankrijk.
    bronnen["nominatim"].return_value = {
        "lat": 47.5,
        "lon": 1.3,
        "naam": "Thuis, Blois",
        "land": "fr",
        "bron": "nominatim",
    }
    assert await adres.zoek_adres(None, "Thuis") is None
    assert await adres.zoek_adres(None, "Online", thuisland="BE") is None
    # Met een land erbij mag het wel.
    assert (await adres.zoek_adres(None, "Thuis, Frankrijk"))["land"] == "fr"


async def test_straat_in_andere_plaats_telt_niet(bronnen):
    # PDOK: 'Burg. de Withstraat 5, Doetinchem' → dezelfde straat in De Bilt.
    de_bilt = {"lat": 52.1, "lon": 5.18, "naam": "Burgemeester De Withstraat, De Bilt", "plaatsen": ["De Bilt"]}
    doetinchem = {"lat": 51.96, "lon": 6.29, "naam": "Doetinchem, Doetinchem, Gelderland", "plaatsen": ["Doetinchem"]}
    bronnen["pdok"].side_effect = [de_bilt, doetinchem]
    assert await adres.zoek_adres(None, "Burg. de Withstraat 5, Doetinchem") == {**doetinchem, "grof": True}


def test_den_haag_heet_in_pdok_s_gravenhage():
    haag = {"naam": "Spui 70, 's-Gravenhage", "plaatsen": ["'s-Gravenhage"]}
    assert adres.plaats_klopt("Spui 70, Den Haag", haag)


def test_naam_klopt_niet_via_lidwoorden():
    assert not adres.naam_klopt("Feestzaal Den Bosch, Vught", {"naam": "Denekamperstraat 3, Vught"})
    assert adres.naam_klopt("St. Jansstraat 4, Haarlem", {"naam": "Sint Jansstraat 4, Haarlem"})


@pytest.mark.parametrize("status", [429, 500])
async def test_tomtom_sleutel_niet_in_logboek(monkeypatch, caplog, status):
    """De fout van aiohttp noemt het hele adres van de vraag, met de sleutel."""
    url = URL("https://api.tomtom.com/search/2/search/x.json?key=GEHEIM")
    fout = aiohttp.ClientResponseError(
        RequestInfo(url, "GET", CIMultiDictProxy(CIMultiDict()), url), (), status=status, message="x"
    )
    assert "GEHEIM" in str(fout)
    monkeypatch.setattr(adres, "_nominatim", AsyncMock(return_value=None))
    monkeypatch.setattr(adres, "_tomtom", AsyncMock(side_effect=fout))
    with caplog.at_level(logging.DEBUG):
        await adres.zoek_wereld(None, "Stadhuis, Brussel", tomtom_sleutel="GEHEIM")
    assert f"HTTP {status}" in caplog.text and "GEHEIM" not in caplog.text
