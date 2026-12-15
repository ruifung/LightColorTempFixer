"""Integration setup tests."""

from homeassistant.config_entries import ConfigEntryState
from pytest_homeassistant.common import MockConfigEntry

from custom_components.light_cct_rescale.const import (
    CONF_ENTITIES,
    CONF_MAX_KELVIN,
    CONF_MIN_KELVIN,
    DOMAIN,
)


async def test_setup_creates_independent_proxy_for_each_target(hass):
    """Set up one proxy entity per selected target light."""
    for entity_id, name in (("light.warm", "Warm"), ("light.cool", "Cool")):
        hass.states.async_set(
            entity_id,
            "off",
            {
                "friendly_name": name,
                "supported_color_modes": ["color_temp"],
                "min_color_temp_kelvin": 2000,
                "max_color_temp_kelvin": 6500,
            },
        )

    entry = MockConfigEntry(
        domain=DOMAIN,
        title="CCT Rescale",
        data={
            CONF_ENTITIES: ["light.warm", "light.cool"],
            CONF_MIN_KELVIN: 2700,
            CONF_MAX_KELVIN: 6500,
        },
    )
    entry.add_to_hass(hass)

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.LOADED
    proxy_states = [
        state
        for state in hass.states.async_all("light")
        if state.entity_id not in ("light.warm", "light.cool")
    ]
    assert len(proxy_states) == 2
    assert {state.attributes["min_color_temp_kelvin"] for state in proxy_states} == {
        2700
    }
    assert {state.attributes["max_color_temp_kelvin"] for state in proxy_states} == {
        6500
    }

    warm_proxy = next(
        state
        for state in proxy_states
        if state.attributes["friendly_name"] == "Warm (CCT Rescaled)"
    )
    hass.states.async_set(
        "light.warm",
        "on",
        {
            "friendly_name": "Warm",
            "supported_color_modes": ["color_temp"],
            "color_mode": "color_temp",
            "color_temp_kelvin": 1800,
            "min_color_temp_kelvin": 1800,
            "max_color_temp_kelvin": 6000,
        },
    )
    await hass.async_block_till_done()

    assert hass.states.get(warm_proxy.entity_id).attributes["color_temp_kelvin"] == 2700
