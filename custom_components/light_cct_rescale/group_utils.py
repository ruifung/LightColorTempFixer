"""Helpers for reading Home Assistant group membership."""

from __future__ import annotations

import json
from typing import Any

from homeassistant.const import ATTR_ENTITY_ID, ATTR_GROUP_ENTITIES
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import entity_registry as er

from .const import CONF_ENTITIES, CONF_ENTITY_REFERENCES

EntityIdentity = tuple[str, str, str]


def get_entity_identity(hass: HomeAssistant, entity_id: str) -> EntityIdentity:
    """Return stable registry identity, or entity ID fallback."""
    entry = er.async_get(hass).async_get(entity_id)
    if entry is None:
        return ("entity_id", "", entity_id)
    return ("registry", entry.platform, entry.unique_id)


def resolve_entity_identity(
    hass: HomeAssistant, identity: EntityIdentity, fallback_entity_id: str
) -> str:
    """Resolve stable entity identity to its current entity ID."""
    kind, platform, value = identity
    if kind == "registry":
        current = er.async_get(hass).async_get_entity_id("light", platform, value)
        if current is not None:
            return current
    return fallback_entity_id


def entity_identity_key(identity: EntityIdentity) -> str:
    """Serialize identity as deterministic key for proxy tracking."""
    return json.dumps(identity, separators=(",", ":"))


def store_entity_reference(hass: HomeAssistant, entity_id: str) -> dict[str, str]:
    """Serialize entity identity, preferring registry platform and unique ID."""
    kind, platform, value = get_entity_identity(hass, entity_id)
    if kind == "registry":
        return {"platform": platform, "unique_id": value}
    return {"entity_id": entity_id}


def resolve_entity_reference(hass: HomeAssistant, reference: Any) -> str | None:
    """Resolve a stored entity reference, accepting legacy entity ID strings."""
    registry = er.async_get(hass)
    if isinstance(reference, str):
        return reference
    if not isinstance(reference, dict):
        return None
    if "entity_id" in reference:
        return reference["entity_id"]
    if "platform" in reference and "unique_id" in reference:
        return registry.async_get_entity_id(
            "light", reference["platform"], reference["unique_id"]
        )
    return None


def resolve_stored_entity_name(
    hass: HomeAssistant, record: Any
) -> tuple[str, str | None] | None:
    """Resolve stored entity-name record to current entity ID and prior name."""
    if not isinstance(record, dict) or "entity" not in record:
        return None
    entity_id = resolve_entity_reference(hass, record["entity"])
    if entity_id is None:
        return None
    return entity_id, record.get("original_name")


def resolve_entity_references(hass: HomeAssistant, references: list[Any]) -> list[str]:
    """Resolve serialized entity references to current entity IDs."""
    return [
        entity_id
        for reference in references
        if (entity_id := resolve_entity_reference(hass, reference)) is not None
    ]


def resolve_configured_entities(
    hass: HomeAssistant, config: dict[str, Any]
) -> list[str]:
    """Resolve configured targets by registry identity, preserving legacy IDs."""
    entity_ids = config.get(CONF_ENTITIES, [])
    references = config.get(CONF_ENTITY_REFERENCES, [])
    resolved = []
    for index, entity_id in enumerate(entity_ids):
        reference = references[index] if index < len(references) else None
        resolved_id = resolve_entity_reference(hass, reference)
        resolved.append(resolved_id or entity_id)
    return resolved


def get_group_members(
    hass: HomeAssistant, entity_id: str, state: State | None = None
) -> list[str] | None:
    """Read group members, preferring registry capabilities like the HA frontend."""
    registry_entry = er.async_get(hass).async_get(entity_id)
    capabilities = registry_entry.capabilities if registry_entry is not None else None
    members: Any = (
        capabilities.get(ATTR_GROUP_ENTITIES) if capabilities is not None else None
    )

    if members is None:
        state = state or hass.states.get(entity_id)
        if state is None:
            return None
        members = state.attributes.get(ATTR_GROUP_ENTITIES)
        if members is None:
            members = state.attributes.get(ATTR_ENTITY_ID)

    if not isinstance(members, list):
        return None
    return sorted(
        {
            member
            for member in members
            if isinstance(member, str)
            and member != entity_id
            and member.startswith("light.")
        }
    )


def store_group_members(
    hass: HomeAssistant, entity_ids: set[str]
) -> list[dict[str, str]]:
    """Store registry identity when available, falling back to entity ID."""
    return [store_entity_reference(hass, entity_id) for entity_id in sorted(entity_ids)]


def resolve_group_members(hass: HomeAssistant, stored: list[Any]) -> set[str]:
    """Resolve stored registry identities to current entity IDs."""
    return set(resolve_entity_references(hass, stored))
