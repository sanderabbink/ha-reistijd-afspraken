"""Tests tegen een echte Home Assistant (pytest-homeassistant-custom-component)."""

from unittest.mock import patch

import pytest


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


@pytest.fixture(autouse=True)
def geen_open_data_downloads():
    """NDW en OpenStreetMap niet echt ophalen tijdens tests."""
    with (
        patch("custom_components.reistijd_afspraken.coordinator.OpenData.async_ververs_trajecten"),
        patch("custom_components.reistijd_afspraken.coordinator.OpenData.async_ververs_flitsers"),
        patch("custom_components.reistijd_afspraken.coordinator.OpenData.async_ververs_meldingen"),
    ):
        yield
