"""Diagnostics for Light CCT Rescale."""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import (
    CONF_ENTITIES,
    CONF_MAX_KELVIN,
    CONF_MIN_KELVIN,
    CONF_PROBE_LIGHTS,
    DOMAIN,
)


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry
) -> dict[str, Any]:
    """Return configured and learned Kelvin bounds without entity identifiers."""
    config = {**entry.data, **entry.options}
    learned = hass.data.get(DOMAIN, {}).get(entry.entry_id, {})
    targets = []
    for index, entity_id in enumerate(config.get(CONF_ENTITIES, []), start=1):
        state = hass.states.get(entity_id)
        attrs = state.attributes if state is not None else {}
        calibration = learned.get(entity_id, {})
        targets.append(
            {
                "target": f"target_{index}",
                "available": state is not None
                and state.state not in ("unknown", "unavailable"),
                "advertised_min_kelvin": attrs.get("min_color_temp_kelvin"),
                "advertised_max_kelvin": attrs.get("max_color_temp_kelvin"),
                "learned_min_kelvin": calibration.get("min_kelvin"),
                "learned_max_kelvin": calibration.get("max_kelvin"),
                "effective_min_kelvin": calibration.get("min_kelvin")
                or attrs.get("min_color_temp_kelvin"),
                "effective_max_kelvin": calibration.get("max_kelvin")
                or attrs.get("max_color_temp_kelvin"),
                "learning_observations": calibration.get("observations", 0),
            }
        )
    return {
        "configured_min_kelvin": config.get(CONF_MIN_KELVIN),
        "configured_max_kelvin": config.get(CONF_MAX_KELVIN),
        "probe_on_setup_enabled": config.get(CONF_PROBE_LIGHTS, False),
        "targets": targets,
    }
