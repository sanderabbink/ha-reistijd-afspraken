"""Tests tegen een echte Home Assistant (pytest-homeassistant)."""

from unittest.mock import patch

import pytest


@pytest.fixture
def hass_config_dir(hass_tmp_config_dir: str) -> str:
    """Elke test een eigen tijdelijke map, zodat er niets in de repo belandt."""
    return hass_tmp_config_dir


@pytest.fixture(autouse=True)
def geen_open_data_downloads():
    """NDW en OpenStreetMap niet echt ophalen tijdens tests."""
    with (
        patch("custom_components.reistijd_afspraken.coordinator.OpenData.async_ververs_trajecten"),
        patch("custom_components.reistijd_afspraken.coordinator.OpenData.async_ververs_flitsers"),
        patch("custom_components.reistijd_afspraken.coordinator.OpenData.async_ververs_meldingen"),
    ):
        yield
