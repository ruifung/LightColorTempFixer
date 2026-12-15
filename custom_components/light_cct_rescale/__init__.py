"""Light CCT Rescale integration."""

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .const import (
    CONF_ENTITIES,
    CONF_HIDDEN_ENTITIES,
    CONF_HIDE_ORIGINAL_ENTITIES,
    DOMAIN,
    PLATFORMS,
)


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


def _configured_entities(entry) -> set[str]:
    """Return target entities configured by an entry."""
    return set((entry.options or entry.data).get(CONF_ENTITIES, []))


def _hide_target_entities(hass: HomeAssistant, entry) -> None:
    """Hide selected source entities while rescaled proxies are active."""
    registry = er.async_get(hass)
    owned = set(entry.data.get(CONF_HIDDEN_ENTITIES, []))
    for entity_id in _configured_entities(entry):
        registry_entry = registry.async_get(entity_id)
        if registry_entry is None:
            continue
        other_owner = any(
            entity_id in other.data.get(CONF_HIDDEN_ENTITIES, [])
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
    if owned != set(entry.data.get(CONF_HIDDEN_ENTITIES, [])):
        hass.config_entries.async_update_entry(
            entry,
            data={**entry.data, CONF_HIDDEN_ENTITIES: sorted(owned)},
        )


def _restore_target_visibility(hass: HomeAssistant, entry) -> None:
    """Restore source visibility when no remaining helper uses that target."""
    registry = er.async_get(hass)
    other_targets = set().union(
        *(
            _configured_entities(other)
            for other in hass.config_entries.async_entries(DOMAIN)
            if other.entry_id != entry.entry_id
            and {**other.data, **other.options}.get(CONF_HIDE_ORIGINAL_ENTITIES, True)
        ),
        set(),
    )
    for entity_id in entry.data.get(CONF_HIDDEN_ENTITIES, []):
        if entity_id in other_targets:
            continue
        registry_entry = registry.async_get(entity_id)
        if (
            registry_entry is not None
            and registry_entry.hidden_by is er.RegistryEntryHider.INTEGRATION
        ):
            registry.async_update_entity(entity_id, hidden_by=None)
