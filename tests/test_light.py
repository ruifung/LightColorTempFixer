"""Tests for the rescaled light proxy."""

from homeassistant.components.light import ColorMode
from homeassistant.const import ATTR_ENTITY_ID
from pytest_homeassistant.common import MockConfigEntry

from custom_components.light_cct_rescale.const import DOMAIN
from custom_components.light_cct_rescale.light import RescaledLight


def _target_state(hass, *, min_kelvin=2000, max_kelvin=6500, color_temp=4250):
    """Set a representative target light state."""
    hass.states.async_set(
        "light.target",
        "on",
        {
            "supported_color_modes": ["color_temp", "hs"],
            "color_mode": "color_temp",
            "color_temp_kelvin": color_temp,
            "min_color_temp_kelvin": min_kelvin,
            "max_color_temp_kelvin": max_kelvin,
            "brightness": 180,
            "hs_color": [210, 40],
            "rgb_color": [120, 160, 200],
            "rgbw_color": [120, 160, 200, 10],
            "rgbww_color": [120, 160, 200, 10, 20],
            "xy_color": [0.2, 0.3],
            "effect_list": ["Pulse"],
            "effect": "Pulse",
            "supported_features": 7,
        },
    )


def _entry() -> MockConfigEntry:
    """Create config entry for a single target."""
    return MockConfigEntry(domain=DOMAIN, title="CCT Rescale", data={})


async def test_exposes_mapped_state_and_live_bounds(hass):
    """Proxy mirrors target properties and translates its temperature."""
    _target_state(hass)
    proxy = RescaledLight(hass, _entry(), "light.target", 2700, 6500)

    assert proxy.supported_color_modes == {ColorMode.COLOR_TEMP, ColorMode.HS}
    assert proxy.color_temp_kelvin == 4600
    assert proxy.min_color_temp_kelvin == 2700
    assert proxy.max_color_temp_kelvin == 6500
    assert proxy.brightness == 180
    assert proxy.hs_color == [210, 40]
    assert proxy.rgb_color == [120, 160, 200]
    assert proxy.rgbw_color == [120, 160, 200, 10]
    assert proxy.rgbww_color == [120, 160, 200, 10, 20]
    assert proxy.xy_color == [0.2, 0.3]
    assert proxy.effect_list == ["Pulse"]
    assert proxy.effect == "Pulse"

    hass.states.async_set(
        "light.target",
        "on",
        {
            "supported_color_modes": ["color_temp"],
            "color_mode": "color_temp",
            "color_temp_kelvin": 1800,
            "min_color_temp_kelvin": 1800,
            "max_color_temp_kelvin": 6000,
        },
    )
    proxy._state = hass.states.get("light.target")
    proxy._sync_from_state()
    assert proxy.color_temp_kelvin == 2700


async def test_turn_on_rescales_kelvin_and_passes_other_arguments(hass, monkeypatch):
    """Kelvin is transformed; brightness, effects, and feature args pass through."""
    _target_state(hass)
    proxy = RescaledLight(hass, _entry(), "light.target", 2700, 6500)
    calls = []

    async def capture_service_call(_registry, *args, **kwargs):
        calls.append((args, kwargs))

    monkeypatch.setattr(type(hass.services), "async_call", capture_service_call)

    await proxy.async_turn_on(
        color_temp_kelvin=4600,
        brightness=128,
        effect="Pulse",
        transition=2,
        flash="short",
    )

    assert len(calls) == 1
    args, kwargs = calls[0]
    assert args[:2] == ("light", "turn_on")
    assert args[2] == {
        ATTR_ENTITY_ID: "light.target",
        "color_temp_kelvin": 4250,
        "brightness": 128,
        "effect": "Pulse",
        "transition": 2,
        "flash": "short",
    }
    assert kwargs["blocking"] is True


async def test_turn_off_forwards_transition_and_flash(hass, monkeypatch):
    """Off commands preserve supported transition and flash values."""
    proxy = RescaledLight(hass, _entry(), "light.target", 2700, 6500)
    calls = []

    async def capture_service_call(_registry, *args, **kwargs):
        calls.append((args, kwargs))

    monkeypatch.setattr(type(hass.services), "async_call", capture_service_call)

    await proxy.async_turn_off(transition=3, flash="long")

    assert len(calls) == 1
    args, kwargs = calls[0]
    assert args[:2] == ("light", "turn_off")
    assert args[2] == {
        ATTR_ENTITY_ID: "light.target",
        "transition": 3,
        "flash": "long",
    }
    assert kwargs["blocking"] is True


async def test_learns_inward_clamp_from_target_state(hass):
    """A target readback at requested lower edge narrows effective bounds."""
    _target_state(hass, min_kelvin=2000, max_kelvin=6500, color_temp=2200)
    proxy = RescaledLight(hass, _entry(), "light.target", 2700, 6500)
    proxy._pending_command = (2000, "min")

    proxy._learn_effective_bound()

    assert proxy._target_bounds() == (2200, 6500)
    assert proxy._calibration["observations"] == 1


async def test_learns_small_mired_clamp_from_kelvin_feedback(hass):
    """Learn a realistic 500-to-495 mired warm-end clamp (~20 K)."""
    _target_state(hass, min_kelvin=2000, max_kelvin=6500, color_temp=2020)
    proxy = RescaledLight(hass, _entry(), "light.target", 2700, 6500)
    proxy._pending_command = (2000, "min")

    proxy._learn_effective_bound()

    assert proxy._target_bounds() == (2020, 6500)
    assert proxy._calibration["observations"] == 1


async def test_learns_one_mired_clamp_from_kelvin_feedback(hass):
    """Treat a rounded one-mired state difference as a real clamp."""
    _target_state(hass, min_kelvin=2000, max_kelvin=6500, color_temp=2004)
    proxy = RescaledLight(hass, _entry(), "light.target", 2700, 6500)
    proxy._pending_command = (2000, "min")

    proxy._learn_effective_bound()

    assert proxy._target_bounds() == (2004, 6500)
    assert proxy._calibration["observations"] == 1


async def test_diagnostics_exposes_bounds_without_entity_ids(hass):
    """Diagnostics include advertised and learned bounds, but redact IDs."""
    from custom_components.light_cct_rescale.diagnostics import (
        async_get_config_entry_diagnostics,
    )

    _target_state(hass)
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="CCT Rescale",
        data={
            "entities": ["light.target"],
            "min_kelvin": 2700,
            "max_kelvin": 6500,
        },
    )
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = {
        "light.target": {"min_kelvin": 2200, "max_kelvin": None, "observations": 1}
    }

    diagnostics = await async_get_config_entry_diagnostics(hass, entry)

    assert diagnostics["targets"] == [
        {
            "target": "target_1",
            "available": True,
            "advertised_min_kelvin": 2000,
            "advertised_max_kelvin": 6500,
            "advertised_min_mireds": 154,
            "advertised_max_mireds": 500,
            "learned_min_kelvin": 2200,
            "learned_max_kelvin": None,
            "learned_min_mireds": None,
            "learned_max_mireds": 455,
            "effective_min_kelvin": 2200,
            "effective_max_kelvin": 6500,
            "effective_min_mireds": 154,
            "effective_max_mireds": 455,
            "current_color_temp_mireds": 235,
            "learning_observations": 1,
        }
    ]
