"""Tests for setup and options flows."""

from homeassistant.config_entries import SOURCE_USER
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry

from custom_components.light_cct_rescale import config_flow
from custom_components.light_cct_rescale.config_flow import _schema
from custom_components.light_cct_rescale.const import (
    CONF_ENTITIES,
    CONF_HIDE_ORIGINAL_ENTITIES,
    CONF_LEARNED_BOUNDS,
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
    """Create one helper entry for one selected light."""
    hass.states.async_set(
        "light.warm",
        "off",
        {"supported_color_modes": ["color_temp"]},
    )
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_USER},
        data={
            CONF_ENTITIES: "light.warm",
            CONF_MIN_KELVIN: 2700,
            CONF_MAX_KELVIN: 6500,
        },
    )

    assert result["type"] == "create_entry"
    assert result["data"][CONF_ENTITIES] == ["light.warm"]


async def test_probe_review_allows_manual_endpoint_correction(hass, monkeypatch):
    """Review group and member endpoints one entity at a time."""
    hass.states.async_set(
        "light.group",
        "off",
        {
            "supported_color_modes": ["color_temp"],
            "entity_id": ["light.warm"],
        },
    )
    hass.states.async_set(
        "light.warm",
        "off",
        {"supported_color_modes": ["color_temp"]},
    )

    async def fake_probe(_hass, _entities):
        return {
            "light.group": {
                "min_kelvin": 2200,
                "max_kelvin": 6400,
                "observations": 2,
            },
            "light.warm": {
                "min_kelvin": 2200,
                "max_kelvin": 6400,
                "observations": 2,
            },
        }

    monkeypatch.setattr(config_flow, "async_probe_lights", fake_probe)
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_USER},
        data={
            CONF_ENTITIES: "light.group",
            CONF_MIN_KELVIN: 2700,
            CONF_MAX_KELVIN: 6500,
            CONF_PROBE_LIGHTS: True,
        },
    )

    assert result["type"] == "form"
    assert result["step_id"] == "probe_review"
    assert result["description_placeholders"] == {
        "name": "light.group",
        "entity_id": "light.group",
    }
    assert all("light.group" in str(key) for key in result["data_schema"].schema)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        dict(
            zip(
                config_flow._probe_review_field_keys("light.group"),
                (2250, 6400),
                strict=True,
            )
        ),
    )
    assert result["type"] == "form"
    assert result["step_id"] == "probe_review"
    assert result["description_placeholders"] == {
        "name": "light.warm",
        "entity_id": "light.warm",
    }
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        dict(
            zip(
                config_flow._probe_review_field_keys("light.warm"),
                (2300, 6300),
                strict=True,
            )
        ),
    )

    assert result["type"] == "create_entry"
    assert result["data"][CONF_LEARNED_BOUNDS]["light.group"] == {
        "min_kelvin": 2250,
        "max_kelvin": 6400,
        "observations": 2,
    }
    assert result["data"][CONF_LEARNED_BOUNDS]["light.warm"] == {
        "min_kelvin": 2300,
        "max_kelvin": 6300,
        "observations": 2,
    }


def test_probe_review_rejects_bounds_outside_advertised_range(hass):
    """Manual probe endpoints must remain inside the live advertised range."""
    hass.states.async_set(
        "light.warm",
        "off",
        {
            "supported_color_modes": ["color_temp"],
            "min_color_temp_kelvin": 2000,
            "max_color_temp_kelvin": 6500,
        },
    )
    learned = {"light.warm": {}}
    user_input = dict(
        zip(
            config_flow._probe_review_field_keys("light.warm"),
            (7000, 6300),
            strict=True,
        )
    )

    assert not config_flow._apply_probe_review(hass, learned, "light.warm", user_input)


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
