"""Tests for setup and options flows."""

from homeassistant.config_entries import SOURCE_USER

from custom_components.light_cct_rescale.const import (
    CONF_ENTITIES,
    CONF_MAX_KELVIN,
    CONF_MIN_KELVIN,
    DOMAIN,
)


async def test_config_flow_rejects_light_without_color_temperature(hass):
    """Reject target lights that do not advertise color temperature."""
    hass.states.async_set(
        "light.rgb_only",
        "on",
        {"supported_color_modes": ["rgb"]},
    )

    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_USER},
        data={
            CONF_ENTITIES: ["light.rgb_only"],
            CONF_MIN_KELVIN: 2700,
            CONF_MAX_KELVIN: 6500,
        },
    )

    assert result["type"] == "form"
    assert result["errors"] == {"base": "unsupported_entity"}


async def test_config_flow_creates_entry_for_supported_targets(hass):
    """Create one helper entry when selected lights support color temperature."""
    hass.states.async_set(
        "light.warm",
        "off",
        {"supported_color_modes": ["color_temp"]},
    )
    hass.states.async_set(
        "light.cool",
        "off",
        {"supported_color_modes": ["color_temp"]},
    )

    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_USER},
        data={
            CONF_ENTITIES: ["light.cool", "light.warm"],
            CONF_MIN_KELVIN: 2700,
            CONF_MAX_KELVIN: 6500,
        },
    )

    assert result["type"] == "create_entry"
    assert result["data"][CONF_ENTITIES] == ["light.cool", "light.warm"]
