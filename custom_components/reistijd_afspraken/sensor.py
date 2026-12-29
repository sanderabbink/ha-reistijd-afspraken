"""Sensoren: reistijd en vertrek voor de volgende afspraak, en rit-ervaring."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import UnitOfTime
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from . import ReistijdConfigEntry
from .bronnen import rekenen
from .const import CONF_PERSOON, DOMAIN, NAAM
from .coordinator import ReistijdCoordinator

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ReistijdConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    entiteiten: list[SensorEntity] = [
        ReistijdSensor(coordinator),
        VertrekSensor(coordinator),
        RitErvaringSensor(coordinator),
    ]
    if coordinator.naar_huis.aan:
        entiteiten.append(NaarHuisSensor(coordinator))
    else:
        # Uitgezet: geen lege sensor laten staan.
        register = er.async_get(hass)
        if oud := register.async_get_entity_id("sensor", DOMAIN, f"{entry.entry_id}_naar_huis"):
            register.async_remove(oud)
    async_add_entities(entiteiten)


class _Basis(CoordinatorEntity[ReistijdCoordinator]):
    _attr_has_entity_name = True

    _domein = "sensor"

    def __init__(self, coordinator: ReistijdCoordinator, soort: str) -> None:
        super().__init__(coordinator)
        entry = coordinator.config_entry
        self._attr_translation_key = soort
        self._attr_unique_id = f"{entry.entry_id}_{soort}"
        # Vaste, Nederlandse entity-id (niet afhankelijk van de systeemtaal).
        self.entity_id = f"{self._domein}.reistijd_{soort}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title or NAAM,
            manufacturer="Reistijd naar afspraken",
            model="TomTom · PDOK · NDW",
            entry_type=DeviceEntryType.SERVICE,
        )

    def _volgende(self) -> dict[str, Any] | None:
        afspraken = (self.coordinator.data or {}).get("afspraken", [])
        return rekenen.volgende(afspraken, dt_util.now())


class ReistijdSensor(_Basis, SensorEntity):
    """Zelfde gegevens als sensor.reistijd_volgende_afspraak (attribuut `afspraken`)."""

    _attr_icon = "mdi:car-clock"
    _attr_device_class = SensorDeviceClass.DURATION
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_state_class = SensorStateClass.MEASUREMENT
    # De lijst is groot en verandert elke paar minuten: niet in de database.
    _unrecorded_attributes = frozenset({"afspraken", "zonder_route", "zonder_adres", "naar_huis"})

    def __init__(self, coordinator: ReistijdCoordinator) -> None:
        super().__init__(coordinator, "volgende_afspraak")

    @property
    def native_value(self) -> int | None:
        v = self._volgende()
        return v["minuten"] if v else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        data = self.coordinator.data or {}
        return {
            "afspraken": data.get("afspraken", []),
            # Agenda-items met een adres zonder route (uitgesloten, dicht bij huis, niet gevonden, later):
            # de kaart toont ze met een knop 'Route berekenen'.
            "zonder_route": data.get("zonder_route", []),
            # Agenda-items zonder adres (optie): als vermelding in de lijst van de kaart.
            "zonder_adres": data.get("zonder_adres", []),
            # Nu naar huis (optie): None als het uit staat, je thuis bent of buiten de ingestelde tijden.
            "naar_huis": self.coordinator.naar_huis.reis,
            # Voor de kaart: de foto van deze persoon op het startpunt.
            "persoon": self.coordinator.entry.options.get(CONF_PERSOON),
            # Voor de kaart: zo vraagt hij de route bij de goede persoon op (gedeelde agenda's).
            "entry_id": self.coordinator.entry.entry_id,
            "bijgewerkt": data.get("bijgewerkt"),
        }


class VertrekSensor(_Basis, SensorEntity):
    """Wanneer je weg moet voor de volgende afspraak."""

    _attr_icon = "mdi:car-arrow-right"
    _attr_device_class = SensorDeviceClass.TIMESTAMP

    def __init__(self, coordinator: ReistijdCoordinator) -> None:
        super().__init__(coordinator, "vertrek")

    @property
    def native_value(self) -> datetime | None:
        v = self._volgende()
        return dt_util.parse_datetime(v["vertrek"]) if v else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        v = self._volgende() or {}
        terug = v.get("terug") or {}
        return {
            **{k: v.get(k) for k in ("titel", "start", "adres", "minuten", "route", "vervoer")},
            # Doorrijden vanaf de vorige afspraak (Afspraken achter elkaar): welke, en hoeveel te laat.
            "vanaf": v.get("vanaf"),
            "krap": v.get("krap"),
            # Laadcheck (als er een actieradius is ingesteld): niet_nodig, terugreis of heenreis.
            "laden": (v.get("laden") or {}).get("status"),
            "bereik": (v.get("laden") or {}).get("bereik"),
            "bereik_over": (v.get("laden") or {}).get("over"),
            # Minuten laden onderweg, al verwerkt in de vertrektijd.
            "laadtijd": v.get("laadtijd"),
            # Gaat een stuk van de route met een veer?
            "veer": bool(v.get("veer")),
            # De terugreis na deze afspraak (als de agenda een eindtijd heeft).
            "terug_vertrek": terug.get("vertrek"),
            "thuis": terug.get("thuis"),
            "terug_minuten": terug.get("minuten"),
        }


class NaarHuisSensor(_Basis, SensorEntity):
    """Hoe lang je er nu over doet naar huis, vanaf waar je bent (optie Nu naar huis)."""

    _attr_icon = "mdi:home-import-outline"
    _attr_device_class = SensorDeviceClass.DURATION
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator: ReistijdCoordinator) -> None:
        super().__init__(coordinator, "naar_huis")

    @property
    def native_value(self) -> int | None:
        reis = self.coordinator.naar_huis.reis
        return reis["minuten"] if reis else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        reis = self.coordinator.naar_huis.reis or {}
        return {
            **{k: reis.get(k) for k in ("vertraging", "percentage", "vertrek", "thuis", "km", "route", "vervoer")},
            "omweg": reis.get("omweg", 0) if reis else None,
            "normale_route": reis.get("normale_route"),
            "veer": bool(reis.get("veer")),
            "bijgewerkt": reis.get("berekend"),
        }


class RitErvaringSensor(_Basis, SensorEntity):
    """Vervangt sensor.rit_ervaring: aantal ritten, met de geleerde spitsfactor."""

    _attr_icon = "mdi:car-clock"
    _attr_state_class = SensorStateClass.TOTAL
    _unrecorded_attributes = frozenset({"ritten"})

    def __init__(self, coordinator: ReistijdCoordinator) -> None:
        super().__init__(coordinator, "rit_ervaring")

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(self.coordinator.ritten.luister(self._nieuwe_rit))

    @callback
    def _nieuwe_rit(self) -> None:
        self.async_write_ha_state()

    @property
    def native_value(self) -> int:
        return len(self.coordinator.ritten.ritten)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        r = self.coordinator.ritten
        lopend = r.lopende_rit
        return {
            "ritten": r.ritten,
            "spitsfactor": r.spitsfactor,
            "lopende_rit": lopend["afspraak"]["titel"] if lopend else None,
        }
