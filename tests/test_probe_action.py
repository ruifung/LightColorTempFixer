"""Tests for the on-demand probe action."""

from pytest_homeassistant.common import MockConfigEntry

from custom_components.light_cct_rescale import async_setup
from custom_components.light_cct_rescale.const import (
    CONF_ENTITIES,
    CONF_LEARNED_BOUNDS,
    DOMAIN,
)


async def test_probe_action_saves_fresh_bounds(hass, monkeypatch):
    """Manual action updates persisted and live calibration results."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="CCT Rescale",
        data={CONF_ENTITIES: ["light.target"]},
    )
    entry.add_to_hass(hass)
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = {
        "light.target": {
            "min_kelvin": 2000,
            "max_kelvin": 6500,
            "observations": 0,
        }
    }

    async def fake_probe(_hass, entity_ids):
        assert entity_ids == ["light.target"]
        return {
            "light.target": {
                "min_kelvin": 2020,
                "max_kelvin": 6450,
                "observations": 2,
            }
        }

    monkeypatch.setattr(
        "custom_components.light_cct_rescale.async_probe_lights", fake_probe
    )
    assert await async_setup(hass, {})

    await hass.services.async_call(
        DOMAIN,
        "probe",
        {"config_entry_id": entry.entry_id},
        blocking=True,
    )

    assert entry.data[CONF_LEARNED_BOUNDS]["light.target"] == {
        "min_kelvin": 2020,
        "max_kelvin": 6450,
        "observations": 2,
    }
    assert hass.data[DOMAIN][entry.entry_id]["light.target"] == {
        "min_kelvin": 2020,
        "max_kelvin": 6450,
        "observations": 2,
    }
