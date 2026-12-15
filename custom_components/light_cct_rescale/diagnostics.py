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


def _mired_bounds(
    min_kelvin: int | float | None, max_kelvin: int | float | None
) -> tuple[int | None, int | None]:
    """Convert Kelvin bounds to Home Assistant's min/max mired ordering."""
    min_mired = round(1_000_000 / max_kelvin) if max_kelvin else None
    max_mired = round(1_000_000 / min_kelvin) if min_kelvin else None
    return min_mired, max_mired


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
        advertised_min_kelvin = attrs.get("min_color_temp_kelvin")
        advertised_max_kelvin = attrs.get("max_color_temp_kelvin")
        learned_min_kelvin = calibration.get("min_kelvin")
        learned_max_kelvin = calibration.get("max_kelvin")
        effective_min_kelvin = learned_min_kelvin or advertised_min_kelvin
        effective_max_kelvin = learned_max_kelvin or advertised_max_kelvin
        advertised_min_mired, advertised_max_mired = _mired_bounds(
            advertised_min_kelvin, advertised_max_kelvin
        )
        learned_min_mired, learned_max_mired = _mired_bounds(
            learned_min_kelvin, learned_max_kelvin
        )
        effective_min_mired, effective_max_mired = _mired_bounds(
            effective_min_kelvin, effective_max_kelvin
        )
        current_kelvin = attrs.get("color_temp_kelvin")
        targets.append(
            {
                "target": f"target_{index}",
                "available": state is not None
                and state.state not in ("unknown", "unavailable"),
                "advertised_min_kelvin": advertised_min_kelvin,
                "advertised_max_kelvin": advertised_max_kelvin,
                "advertised_min_mireds": advertised_min_mired,
                "advertised_max_mireds": advertised_max_mired,
                "learned_min_kelvin": learned_min_kelvin,
                "learned_max_kelvin": learned_max_kelvin,
                "learned_min_mireds": learned_min_mired,
                "learned_max_mireds": learned_max_mired,
                "effective_min_kelvin": effective_min_kelvin,
                "effective_max_kelvin": effective_max_kelvin,
                "effective_min_mireds": effective_min_mired,
                "effective_max_mireds": effective_max_mired,
                "current_color_temp_mireds": attrs.get("color_temp")
                or (round(1_000_000 / current_kelvin) if current_kelvin else None),
                "learning_observations": calibration.get("observations", 0),
            }
        )
    return {
        "configured_min_kelvin": config.get(CONF_MIN_KELVIN),
        "configured_max_kelvin": config.get(CONF_MAX_KELVIN),
        "probe_on_setup_enabled": config.get(CONF_PROBE_LIGHTS, False),
        "targets": targets,
    }
