"""Proxy light entities that rescale color temperature."""

from __future__ import annotations

from typing import Any

from homeassistant.components import light
from homeassistant.components.light import ColorMode, LightEntity, LightEntityFeature
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_ENTITY_ID, Platform
from homeassistant.core import HomeAssistant, State, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_track_state_change_event

from .const import (
    CONF_ENTITIES,
    CONF_MAX_KELVIN,
    CONF_MIN_KELVIN,
    DEFAULT_MAX_KELVIN,
    DEFAULT_MIN_KELVIN,
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Create one proxy for each configured target light."""
    options = {**entry.data, **entry.options}
    entities = options.get(CONF_ENTITIES, [])
    async_add_entities(
        RescaledLight(
            hass,
            entry,
            entity_id,
            int(options.get(CONF_MIN_KELVIN, DEFAULT_MIN_KELVIN)),
            int(options.get(CONF_MAX_KELVIN, DEFAULT_MAX_KELVIN)),
        )
        for entity_id in entities
    )


class RescaledLight(LightEntity):
    """A light proxy exposing a configured Kelvin range."""

    _attr_has_entity_name = True

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        target_entity_id: str,
        min_kelvin: int,
        max_kelvin: int,
    ) -> None:
        """Initialize proxy for a target entity."""
        self._hass = hass
        self._entry = entry
        self._target_entity_id = target_entity_id
        self._min_kelvin = min_kelvin
        self._max_kelvin = max_kelvin
        self._attr_unique_id = f"{entry.entry_id}_{target_entity_id}"
        self._state: State | None = hass.states.get(target_entity_id)
        default_name = target_entity_id.split(".", 1)[1]
        target_name = (
            self._state.attributes.get("friendly_name", default_name)
            if self._state is not None
            else default_name
        )
        self._attr_name = f"{target_name} (CCT Rescaled)"
        self._sync_from_state()

    @property
    def available(self) -> bool:
        """Return whether the target light is available."""
        return self._state is not None and self._state.state not in (
            "unavailable",
            "unknown",
        )

    async def async_added_to_hass(self) -> None:
        """Subscribe to target state changes."""
        self.async_on_remove(
            async_track_state_change_event(
                self._hass, [self._target_entity_id], self._async_target_changed
            )
        )

    @callback
    def _async_target_changed(self, event: Any) -> None:
        """Mirror target state updates."""
        self._state = event.data.get("new_state")
        self._sync_from_state()
        self.async_write_ha_state()

    def _sync_from_state(self) -> None:
        """Copy target capabilities and live attributes."""
        state = self._state
        attrs = state.attributes if state is not None else {}
        raw_modes = attrs.get("supported_color_modes") or {ColorMode.COLOR_TEMP}
        modes = {
            mode if isinstance(mode, ColorMode) else ColorMode(mode)
            for mode in raw_modes
        }
        self._attr_supported_color_modes = modes or {ColorMode.COLOR_TEMP}
        raw_mode = attrs.get("color_mode")
        if raw_mode is None:
            self._attr_color_mode = None
        else:
            self._attr_color_mode = (
                raw_mode if isinstance(raw_mode, ColorMode) else ColorMode(raw_mode)
            )
        self._attr_is_on = state is not None and state.state == "on"
        self._attr_brightness = attrs.get("brightness")
        self._attr_hs_color = attrs.get("hs_color")
        self._attr_rgb_color = attrs.get("rgb_color")
        self._attr_rgbw_color = attrs.get("rgbw_color")
        self._attr_rgbww_color = attrs.get("rgbww_color")
        self._attr_xy_color = attrs.get("xy_color")
        self._attr_effect_list = attrs.get("effect_list")
        self._attr_effect = attrs.get("effect")
        self._attr_supported_features = LightEntityFeature(
            attrs.get("supported_features", 0)
        )
        if ColorMode.COLOR_TEMP in self._attr_supported_color_modes:
            self._attr_min_color_temp_kelvin = self._min_kelvin
            self._attr_max_color_temp_kelvin = self._max_kelvin
            self._attr_color_temp_kelvin = self._rescale_from_target(
                attrs.get("color_temp_kelvin")
            )

    def _target_bounds(self) -> tuple[float, float]:
        """Read the target's current Kelvin bounds, falling back to HA defaults."""
        attrs = self._state.attributes if self._state is not None else {}
        lower = float(attrs.get("min_color_temp_kelvin", 2000))
        upper = float(attrs.get("max_color_temp_kelvin", 6535))
        return (lower, upper) if lower < upper else (2000.0, 6535.0)

    def _rescale_from_target(self, value: int | float | None) -> int | None:
        """Convert target Kelvin into configured Kelvin range."""
        if value is None:
            return None
        target_min, target_max = self._target_bounds()
        ratio = (float(value) - target_min) / (target_max - target_min)
        return round(self._min_kelvin + ratio * (self._max_kelvin - self._min_kelvin))

    def _rescale_to_target(self, value: int | float) -> int:
        """Convert configured Kelvin into target's current Kelvin range."""
        target_min, target_max = self._target_bounds()
        ratio = (float(value) - self._min_kelvin) / (
            self._max_kelvin - self._min_kelvin
        )
        return round(target_min + ratio * (target_max - target_min))

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Forward light.turn_on, translating Kelvin when supplied."""
        if light.ATTR_COLOR_TEMP_KELVIN in kwargs:
            kwargs[light.ATTR_COLOR_TEMP_KELVIN] = self._rescale_to_target(
                kwargs[light.ATTR_COLOR_TEMP_KELVIN]
            )
        await self._hass.services.async_call(
            Platform.LIGHT,
            light.SERVICE_TURN_ON,
            {**kwargs, ATTR_ENTITY_ID: self._target_entity_id},
            blocking=True,
        )

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Forward light.turn_off with feature arguments intact."""
        await self._hass.services.async_call(
            Platform.LIGHT,
            light.SERVICE_TURN_OFF,
            {**kwargs, ATTR_ENTITY_ID: self._target_entity_id},
            blocking=True,
        )
