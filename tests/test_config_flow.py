"""Tests for setup and options flows."""

from homeassistant.config_entries import SOURCE_USER
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry

from custom_components.light_cct_rescale.config_flow import _schema
from custom_components.light_cct_rescale.const import (
    CONF_ENTITIES,
    CONF_HIDE_ORIGINAL_ENTITIES,
    CONF_MAX_KELVIN,
    CONF_MIN_KELVIN,
    CONF_PROBE_LIGHTS,
    DOMAIN,
)


def test_probe_option_defaults_to_off():
    """Probing must require an explicit opt-in in the flow form."""
    probe_key = next(key for key in _schema().schema if key == CONF_PROBE_LIGHTS)

    assert probe_key.default() is False
    hide_key = next(
        key for key in _schema().schema if key == CONF_HIDE_ORIGINAL_ENTITIES
    )
    assert hide_key.default() is True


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


async def test_config_flow_rejects_target_already_used_by_proxy(hass):
    """Do not create overlapping helpers for the same physical target."""
    hass.states.async_set(
        "light.warm",
        "off",
        {"supported_color_modes": ["color_temp"]},
    )
    existing = MockConfigEntry(
        domain=DOMAIN,
        title="Existing proxy",
        data={
            CONF_ENTITIES: ["light.warm"],
            CONF_MIN_KELVIN: 2700,
            CONF_MAX_KELVIN: 6500,
        },
    )
    existing.add_to_hass(hass)

    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_USER},
        data={
            CONF_ENTITIES: ["light.warm"],
            CONF_MIN_KELVIN: 2700,
            CONF_MAX_KELVIN: 6500,
        },
    )

    assert result["type"] == "form"
    assert result["errors"] == {"base": "already_proxied"}


async def test_config_flow_rejects_proxy_as_target(hass):
    """Prevent wrapping an integration proxy in another proxy."""
    registry = er.async_get(hass)
    proxy = registry.async_get_or_create(
        "light",
        DOMAIN,
        "proxy-id",
        suggested_object_id="already_rescaled",
    )
    hass.states.async_set(
        proxy.entity_id,
        "off",
        {"supported_color_modes": ["color_temp"]},
    )

    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_USER},
        data={
            CONF_ENTITIES: [proxy.entity_id],
            CONF_MIN_KELVIN: 2700,
            CONF_MAX_KELVIN: 6500,
        },
    )

    assert result["type"] == "form"
    assert result["errors"] == {"base": "already_proxied"}
