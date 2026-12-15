"""Light CCT Rescale integration."""

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import selector

from .const import (
    CONF_GROUP_MEMBERS,
    CONF_HIDDEN_ENTITIES,
    CONF_HIDE_ORIGINAL_ENTITIES,
    CONF_LEARNED_BOUNDS,
    CONF_MAIN_ENTITY_NAMES,
    DOMAIN,
    MAIN_ENTITY_SOURCE_NAME,
    PLATFORMS,
)
from .group_utils import (
    resolve_configured_entities,
    resolve_entity_references,
    resolve_group_members,
    resolve_stored_entity_name,
    store_entity_reference,
)
from .probe import async_probe_lights

SERVICE_PROBE = "probe"
SERVICE_PROBE_SCHEMA = vol.Schema(
    {
        vol.Required("config_entry_id"): selector.ConfigEntrySelector(
            selector.ConfigEntrySelectorConfig(integration=DOMAIN)
        )
    }
)


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    """Register the on-demand probe action."""

    async def async_handle_probe(call) -> None:
        entry = hass.config_entries.async_get_entry(call.data["config_entry_id"])
        if entry is None or entry.domain != DOMAIN:
            raise HomeAssistantError("Unknown Light CCT Rescale config entry")
        targets = resolve_configured_entities(hass, {**entry.data, **entry.options})
        if not targets:
            raise HomeAssistantError("Config entry has no probe targets")

        results = await async_probe_lights(hass, targets)
        merged_bounds = {
            **entry.data.get(CONF_LEARNED_BOUNDS, {}),
            **entry.options.get(CONF_LEARNED_BOUNDS, {}),
        }
        merged_bounds.update(results)
        options = {**entry.options}
        update = {
            "data": {**entry.data, CONF_LEARNED_BOUNDS: merged_bounds},
        }
        if CONF_LEARNED_BOUNDS in options:
            update["options"] = {**options, CONF_LEARNED_BOUNDS: merged_bounds}
        hass.config_entries.async_update_entry(entry, **update)

        runtime = hass.data.setdefault(DOMAIN, {}).setdefault(entry.entry_id, {})
        proxies = runtime.get("_proxy_entities", [])
        for entity_id, bounds in results.items():
            calibration = runtime.setdefault(entity_id, {})
            calibration.clear()
            calibration.update(bounds)
            for proxy in proxies:
                if proxy._target_entity_id == entity_id:
                    proxy._calibration = calibration
                    proxy._sync_from_state()
                    proxy.async_write_ha_state()

    hass.services.async_register(
        DOMAIN, SERVICE_PROBE, async_handle_probe, schema=SERVICE_PROBE_SCHEMA
    )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Light CCT Rescale from a config entry."""
    hass.data.setdefault(DOMAIN, {}).setdefault(entry.entry_id, {})
    await hass.config_entries.async_forward_entry_setups(
        entry, [Platform(platform) for platform in PLATFORMS]
    )
    if {**entry.data, **entry.options}.get(CONF_HIDE_ORIGINAL_ENTITIES, True):
        _hide_target_entities(hass, entry)
    else:
        _restore_target_visibility(hass, entry)
        if entry.data.get(CONF_HIDDEN_ENTITIES):
            hass.config_entries.async_update_entry(
                entry, data={**entry.data, CONF_HIDDEN_ENTITIES: []}
            )
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    unloaded = await hass.config_entries.async_unload_platforms(
        entry, [Platform(platform) for platform in PLATFORMS]
    )
    if unloaded:
        _restore_target_visibility(hass, entry)
        hass.data.get(DOMAIN, {}).pop(entry.entry_id, None)
    return unloaded


def _configured_entities(hass: HomeAssistant, entry) -> set[str]:
    """Return target entities configured by an entry."""
    config = {**entry.data, **entry.options}
    return set(resolve_configured_entities(hass, config)) | resolve_group_members(
        hass, entry.data.get(CONF_GROUP_MEMBERS, [])
    )


def _hide_target_entities(hass: HomeAssistant, entry) -> None:
    """Hide selected source entities while rescaled proxies are active."""
    registry = er.async_get(hass)
    owned = set(
        resolve_entity_references(hass, entry.data.get(CONF_HIDDEN_ENTITIES, []))
    )
    name_records = {
        entity_id: {
            "entity": record["entity"],
            "original_name": original_name,
        }
        for record in entry.data.get(CONF_MAIN_ENTITY_NAMES, [])
        if (resolved := resolve_stored_entity_name(hass, record)) is not None
        for entity_id, original_name in [resolved]
    }
    desired = _configured_entities(hass, entry)
    stale = owned - desired
    for entity_id in stale:
        other_owner = any(
            entity_id
            in resolve_entity_references(hass, other.data.get(CONF_HIDDEN_ENTITIES, []))
            for other in hass.config_entries.async_entries(DOMAIN)
            if other.entry_id != entry.entry_id
        )
        registry_entry = registry.async_get(entity_id)
        if (
            not other_owner
            and registry_entry is not None
            and registry_entry.hidden_by is er.RegistryEntryHider.INTEGRATION
        ):
            registry.async_update_entity(entity_id, hidden_by=None)
        owned.discard(entity_id)
    for entity_id in set(name_records) - desired:
        record = name_records.pop(entity_id)
        registry_entry = registry.async_get(entity_id)
        if registry_entry is not None and (
            registry_entry.name == MAIN_ENTITY_SOURCE_NAME
        ):
            registry.async_update_entity(entity_id, name=record["original_name"])
    for entity_id in desired:
        registry_entry = registry.async_get(entity_id)
        if registry_entry is None:
            continue
        if entity_id not in name_records and (
            registry_entry.device_id is not None and not registry_entry.entity_name
        ):
            name_records[entity_id] = {
                "entity": store_entity_reference(hass, entity_id),
                "original_name": registry_entry.name,
            }
            registry.async_update_entity(entity_id, name=MAIN_ENTITY_SOURCE_NAME)
        other_owner = any(
            entity_id
            in resolve_entity_references(hass, other.data.get(CONF_HIDDEN_ENTITIES, []))
            for other in hass.config_entries.async_entries(DOMAIN)
            if other.entry_id != entry.entry_id
        )
        if registry_entry.hidden_by is None:
            registry.async_update_entity(
                entity_id, hidden_by=er.RegistryEntryHider.INTEGRATION
            )
            owned.add(entity_id)
        elif registry_entry.hidden_by is er.RegistryEntryHider.INTEGRATION and (
            entity_id in owned or other_owner
        ):
            owned.add(entity_id)
    stored_owned = [
        store_entity_reference(hass, entity_id) for entity_id in sorted(owned)
    ]
    stored_name_records = [name_records[key] for key in sorted(name_records)]
    if stored_owned != entry.data.get(
        CONF_HIDDEN_ENTITIES, []
    ) or stored_name_records != entry.data.get(CONF_MAIN_ENTITY_NAMES, []):
        hass.config_entries.async_update_entry(
            entry,
            data={
                **entry.data,
                CONF_HIDDEN_ENTITIES: stored_owned,
                CONF_MAIN_ENTITY_NAMES: stored_name_records,
            },
        )


def _restore_target_visibility(hass: HomeAssistant, entry) -> None:
    """Restore source visibility when no remaining helper uses that target."""
    registry = er.async_get(hass)
    other_targets = set().union(
        *(
            _configured_entities(hass, other)
            for other in hass.config_entries.async_entries(DOMAIN)
            if other.entry_id != entry.entry_id
            and {**other.data, **other.options}.get(CONF_HIDE_ORIGINAL_ENTITIES, True)
        ),
        set(),
    )
    for entity_id in resolve_entity_references(
        hass, entry.data.get(CONF_HIDDEN_ENTITIES, [])
    ):
        if entity_id in other_targets:
            continue
        registry_entry = registry.async_get(entity_id)
        if (
            registry_entry is not None
            and registry_entry.hidden_by is er.RegistryEntryHider.INTEGRATION
        ):
            registry.async_update_entity(entity_id, hidden_by=None)
    for record in entry.data.get(CONF_MAIN_ENTITY_NAMES, []):
        resolved = resolve_stored_entity_name(hass, record)
        if resolved is None:
            continue
        entity_id, original_name = resolved
        if entity_id in other_targets:
            continue
        registry_entry = registry.async_get(entity_id)
        if (
            registry_entry is not None
            and registry_entry.name == MAIN_ENTITY_SOURCE_NAME
        ):
            registry.async_update_entity(entity_id, name=original_name)
    if entry.data.get(CONF_MAIN_ENTITY_NAMES):
        hass.config_entries.async_update_entry(
            entry, data={**entry.data, CONF_MAIN_ENTITY_NAMES: []}
        )
