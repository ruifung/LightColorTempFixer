"""Proxy light entities that rescale color temperature."""

from __future__ import annotations

import math
from typing import Any

from homeassistant.components import light
from homeassistant.components.light import ColorMode, LightEntity, LightEntityFeature
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_ENTITY_ID, ATTR_GROUP_ENTITIES, Platform
from homeassistant.core import HomeAssistant, State, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_track_state_change_event

from .const import (
    CONF_ENTITY_REFERENCES,
    CONF_GROUP_MEMBERS,
    CONF_HIDE_ORIGINAL_ENTITIES,
    CONF_LEARNED_BOUNDS,
    CONF_MAIN_ENTITY_NAMES,
    CONF_MAX_KELVIN,
    CONF_MIN_KELVIN,
    DEFAULT_MAX_KELVIN,
    DEFAULT_MIN_KELVIN,
    DOMAIN,
    MAIN_ENTITY_SOURCE_NAME,
)
from .group_utils import (
    entity_identity_key,
    get_entity_identity,
    get_group_members,
    resolve_configured_entities,
    resolve_entity_identity,
    resolve_stored_entity_name,
    store_entity_reference,
    store_group_members,
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Create proxy light, plus managed member proxies for group targets."""
    options = {**entry.data, **entry.options}
    targets = resolve_configured_entities(hass, options)
    if not targets:
        return
    references = [store_entity_reference(hass, entity_id) for entity_id in targets]
    if entry.data.get(CONF_ENTITY_REFERENCES) != references:
        hass.config_entries.async_update_entry(
            entry, data={**entry.data, CONF_ENTITY_REFERENCES: references}
        )
    min_kelvin = int(options.get(CONF_MIN_KELVIN, DEFAULT_MIN_KELVIN))
    max_kelvin = int(options.get(CONF_MAX_KELVIN, DEFAULT_MAX_KELVIN))
    if len(targets) > 1:
        # Keep existing multi-target entries working until users split them.
        async_add_entities(
            RescaledLight(hass, entry, entity_id, min_kelvin, max_kelvin)
            for entity_id in targets
        )
        return
    source_id = targets[0]
    source_state = hass.states.get(source_id)
    group_members = get_group_members(hass, source_id, source_state)
    is_group = group_members is not None
    group_proxy = RescaledLight(
        hass,
        entry,
        source_id,
        min_kelvin,
        max_kelvin,
        group_member_ids=group_members if is_group else None,
        async_add_entities=async_add_entities,
    )
    async_add_entities([group_proxy])
    if is_group:
        await group_proxy._async_sync_group_members(group_members)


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
        *,
        group_member_ids: list[str] | None = None,
        async_add_entities: AddEntitiesCallback | None = None,
        group_parent: RescaledLight | None = None,
    ) -> None:
        """Initialize proxy for a target entity."""
        self._hass = hass
        self._entry = entry
        self._initial_target_entity_id = target_entity_id
        self._target_identity = get_entity_identity(hass, target_entity_id)
        self._min_kelvin = min_kelvin
        self._max_kelvin = max_kelvin
        self._entry_data = hass.data.setdefault(DOMAIN, {}).setdefault(
            entry.entry_id, {}
        )
        stored_calibration = {
            **entry.data.get(CONF_LEARNED_BOUNDS, {}),
            **entry.options.get(CONF_LEARNED_BOUNDS, {}),
        }.get(target_entity_id, {})
        self._calibration = self._entry_data.setdefault(
            target_entity_id,
            {
                "min_kelvin": stored_calibration.get("min_kelvin"),
                "max_kelvin": stored_calibration.get("max_kelvin"),
                "observations": stored_calibration.get("observations", 0),
            },
        )
        self._group_member_ids = group_member_ids
        self._async_add_entities = async_add_entities
        self._group_parent = group_parent
        self._member_proxies: dict[str, RescaledLight] = {}
        self._attr_unique_id = (
            f"{entry.entry_id}_{entity_identity_key(self._target_identity)}"
        )
        self._migrate_proxy_registry_entry(target_entity_id)
        entity_registry_entry = er.async_get(hass).async_get(target_entity_id)
        stored_main_entities = {
            resolved[0]
            for record in entry.data.get(CONF_MAIN_ENTITY_NAMES, [])
            if (resolved := resolve_stored_entity_name(hass, record)) is not None
        }
        self._is_main_entity = bool(
            entity_registry_entry is not None
            and entity_registry_entry.device_id is not None
            and (
                not entity_registry_entry.entity_name
                or entity_registry_entry.name == MAIN_ENTITY_SOURCE_NAME
                or target_entity_id in stored_main_entities
            )
        )
        if self._is_main_entity:
            proxy_object_id = f"{target_entity_id.split('.', 1)[1]}_rescaled_cct"
            self.internal_integration_suggested_object_id = proxy_object_id
            proxy_entity_id = er.async_get(hass).async_get_entity_id(
                "light", DOMAIN, self._attr_unique_id
            )
            proxy_registry_entry = (
                er.async_get(hass).async_get(proxy_entity_id)
                if proxy_entity_id is not None
                else None
            )
            if (
                proxy_registry_entry is not None
                and proxy_registry_entry.entity_id
                == f"light.{proxy_registry_entry.object_id_base}"
                and proxy_registry_entry.entity_id != f"light.{proxy_object_id}"
                and er.async_get(hass).async_get(f"light.{proxy_object_id}") is None
            ):
                er.async_get(hass).async_update_entity(
                    proxy_registry_entry.entity_id,
                    new_entity_id=f"light.{proxy_object_id}",
                )
        if entity_registry_entry is not None and entity_registry_entry.device_id:
            target_device = dr.async_get(hass).async_get(
                entity_registry_entry.device_id
            )
            if target_device is not None:
                # Reuse source device directly, as HA's Switch as X helper does.
                self.device_entry = target_device
                self._attr_has_entity_name = (
                    True
                    if self._is_main_entity
                    else entity_registry_entry.has_entity_name
                )
        self._state: State | None = hass.states.get(target_entity_id)
        self._target_unsub = None
        self._group_unsub = None
        default_name = target_entity_id.split(".", 1)[1]
        target_name = (
            self._state.attributes.get("friendly_name", default_name)
            if self._state is not None
            else default_name
        )
        source_entity_name = (
            entity_registry_entry.original_name
            if entity_registry_entry is not None
            else None
        )
        self._attr_name = (
            None
            if self._is_main_entity
            else f"{source_entity_name} (CCT Rescaled)"
            if source_entity_name
            else "CCT Rescaled"
            if entity_registry_entry is not None and entity_registry_entry.device_id
            else f"{target_name} (CCT Rescaled)"
        )
        self._sync_from_state()

    def _migrate_proxy_registry_entry(self, target_entity_id: str) -> None:
        """Preserve existing proxy registry entry while switching to stable IDs."""
        registry = er.async_get(self._hass)
        if registry.async_get_entity_id("light", DOMAIN, self._attr_unique_id):
            return
        legacy_target_ids = {target_entity_id}
        legacy_target_ids.update(
            member
            for member in self._entry.data.get(CONF_GROUP_MEMBERS, [])
            if isinstance(member, str)
        )
        for legacy_target_id in legacy_target_ids:
            old_unique_id = f"{self._entry.entry_id}_{legacy_target_id}"
            old_proxy_id = registry.async_get_entity_id("light", DOMAIN, old_unique_id)
            if old_proxy_id is not None:
                registry.async_update_entity(
                    old_proxy_id, new_unique_id=self._attr_unique_id
                )
                return

    @property
    def available(self) -> bool:
        """Return whether the target light is available."""
        return self._state is not None and self._state.state not in (
            "unavailable",
            "unknown",
        )

    @property
    def _target_entity_id(self) -> str:
        """Resolve source entity ID dynamically from its stable identity."""
        return resolve_entity_identity(
            self._hass, self._target_identity, self._initial_target_entity_id
        )

    async def async_added_to_hass(self) -> None:
        """Subscribe to target state changes."""
        proxies = self._entry_data.setdefault("_proxy_entities", [])
        proxies.append(self)
        self.async_on_remove(lambda: proxies.remove(self) if self in proxies else None)
        self._subscribe_to_target()
        self.async_on_remove(
            lambda: self._target_unsub() if self._target_unsub is not None else None
        )
        if self._group_member_ids is not None:
            self._group_unsub = async_track_state_change_event(
                self._hass, [self._target_entity_id], self._async_group_state_changed
            )
            self.async_on_remove(self._group_unsub)
        if self._group_parent is not None:
            self._group_parent._sync_from_state()
            self._group_parent.async_write_ha_state()

    def _subscribe_to_target(self) -> None:
        """Subscribe to state changes for current resolved source entity ID."""
        if self._target_unsub is not None:
            self._target_unsub()
        self._target_unsub = async_track_state_change_event(
            self._hass, [self._target_entity_id], self._async_target_changed
        )

    def _refresh_target_reference(self) -> None:
        """Rebind state tracking after source entity ID changes."""
        current_id = self._target_entity_id
        if current_id == self._initial_target_entity_id:
            return
        self._initial_target_entity_id = current_id
        self._state = self._hass.states.get(current_id)
        self._subscribe_to_target()
        self._sync_from_state()
        self.async_write_ha_state()

    @callback
    def _async_group_state_changed(self, event: Any) -> None:
        """Reconcile member proxies when source group membership changes."""
        state = event.data.get("new_state")
        if state is None:
            return
        members = get_group_members(self._hass, self._target_entity_id, state)
        if members is None:
            return
        self._group_member_ids = members
        self._hass.async_create_task(self._async_sync_group_members(members))

    async def _async_sync_group_members(self, members: list[str]) -> None:
        """Add supported member proxies and remove proxies for departed members."""
        if self._async_add_entities is None:
            return
        options = {**self._entry.data, **self._entry.options}
        min_kelvin = int(options.get(CONF_MIN_KELVIN, DEFAULT_MIN_KELVIN))
        max_kelvin = int(options.get(CONF_MAX_KELVIN, DEFAULT_MAX_KELVIN))
        added: list[RescaledLight] = []
        supported_members = set()
        for member_id in members:
            state = self._hass.states.get(member_id)
            modes = state.attributes.get("supported_color_modes", ()) if state else ()
            if (
                ColorMode.COLOR_TEMP not in modes
                and ColorMode.COLOR_TEMP.value not in modes
            ):
                continue
            member_key = entity_identity_key(get_entity_identity(self._hass, member_id))
            supported_members.add(member_key)
            if member_key in self._member_proxies:
                self._member_proxies[member_key]._refresh_target_reference()
            else:
                proxy = RescaledLight(
                    self._hass,
                    self._entry,
                    member_id,
                    min_kelvin,
                    max_kelvin,
                    group_parent=self,
                )
                self._member_proxies[member_key] = proxy
                added.append(proxy)
        self._async_add_entities(added)
        for member_key in set(self._member_proxies) - supported_members:
            proxy = self._member_proxies.pop(member_key)
            entity_id = proxy.entity_id
            await proxy.async_remove(force_remove=True)
            if entity_id:
                er.async_get(self._hass).async_remove(entity_id)
        stored_members = store_group_members(self._hass, set(members))
        if self._entry.data.get(CONF_GROUP_MEMBERS, []) != stored_members:
            self._hass.config_entries.async_update_entry(
                self._entry,
                data={**self._entry.data, CONF_GROUP_MEMBERS: stored_members},
            )
            from . import _hide_target_entities

            if options.get(CONF_HIDE_ORIGINAL_ENTITIES, True):
                _hide_target_entities(self._hass, self._entry)
        self._sync_from_state()
        self.async_write_ha_state()

    @callback
    def _async_target_changed(self, event: Any) -> None:
        """Mirror target state updates."""
        self._state = event.data.get("new_state")
        self._sync_from_state()
        self.async_write_ha_state()

    def _sync_from_state(self) -> None:
        """Copy target capabilities and live attributes."""
        self._attr_extra_state_attributes = {"target_entity_id": self._target_entity_id}
        if self._group_member_ids is not None:
            member_entity_ids = []
            for member_id in self._group_member_ids:
                member_key = entity_identity_key(
                    get_entity_identity(self._hass, member_id)
                )
                proxy = self._member_proxies.get(member_key)
                member_entity_ids.append(
                    proxy.entity_id
                    if proxy is not None and proxy.entity_id
                    else member_id
                )
            self._attr_extra_state_attributes["entity_id"] = member_entity_ids
            self._attr_extra_state_attributes[ATTR_GROUP_ENTITIES] = member_entity_ids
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
        try:
            advertised_lower = float(attrs.get("min_color_temp_kelvin", 2000))
            advertised_upper = float(attrs.get("max_color_temp_kelvin", 6535))
        except (TypeError, ValueError):
            advertised_lower, advertised_upper = 2000.0, 6535.0
        if (
            not math.isfinite(advertised_lower)
            or not math.isfinite(advertised_upper)
            or advertised_lower >= advertised_upper
        ):
            advertised_lower, advertised_upper = 2000.0, 6535.0

        lower = advertised_lower
        upper = advertised_upper
        learned_min = self._calibration["min_kelvin"]
        learned_max = self._calibration["max_kelvin"]
        if learned_min is not None:
            try:
                learned_min = float(learned_min)
                if (
                    math.isfinite(learned_min)
                    and advertised_lower <= learned_min < advertised_upper
                ):
                    lower = max(lower, learned_min)
            except (TypeError, ValueError):
                pass
        if learned_max is not None:
            try:
                learned_max = float(learned_max)
                if (
                    math.isfinite(learned_max)
                    and advertised_lower < learned_max <= advertised_upper
                ):
                    upper = min(upper, learned_max)
            except (TypeError, ValueError):
                pass
        if lower >= upper:
            return advertised_lower, advertised_upper
        return lower, upper

    def _rescale_from_target(self, value: int | float | None) -> int | None:
        """Convert target Kelvin into configured Kelvin range via mireds."""
        if value is None:
            return None
        target_min, target_max = self._target_bounds()
        target_mired_min = 1_000_000.0 / target_max
        target_mired_max = 1_000_000.0 / target_min
        proxy_mired_min = 1_000_000.0 / self._max_kelvin
        proxy_mired_max = 1_000_000.0 / self._min_kelvin
        value_mired = 1_000_000.0 / float(value)
        ratio = (value_mired - target_mired_min) / (target_mired_max - target_mired_min)
        proxy_mired = proxy_mired_min + ratio * (proxy_mired_max - proxy_mired_min)
        return round(1_000_000.0 / proxy_mired)

    def _rescale_to_target(self, value: int | float) -> float:
        """Convert configured Kelvin into target's current Kelvin range via mireds."""
        target_min, target_max = self._target_bounds()
        target_mired_min = 1_000_000.0 / target_max
        target_mired_max = 1_000_000.0 / target_min
        proxy_mired_min = 1_000_000.0 / self._max_kelvin
        proxy_mired_max = 1_000_000.0 / self._min_kelvin
        value_mired = 1_000_000.0 / float(value)
        ratio = (value_mired - proxy_mired_min) / (proxy_mired_max - proxy_mired_min)
        target_mired = target_mired_min + ratio * (target_mired_max - target_mired_min)
        return 1_000_000.0 / target_mired

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Forward light.turn_on, translating Kelvin when supplied."""
        if light.ATTR_COLOR_TEMP_KELVIN in kwargs:
            requested_proxy_kelvin = float(kwargs[light.ATTR_COLOR_TEMP_KELVIN])
            kwargs[light.ATTR_COLOR_TEMP_KELVIN] = self._rescale_to_target(
                requested_proxy_kelvin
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
