"""Constants for the Light CCT Rescale integration."""

from typing import Final

DOMAIN: Final = "light_cct_rescale"

CONF_ENTITIES: Final = "entities"
CONF_ENTITY_REFERENCES: Final = "entity_references"
CONF_GROUP_MEMBERS: Final = "group_members"
CONF_MIN_KELVIN: Final = "min_kelvin"
CONF_MAX_KELVIN: Final = "max_kelvin"
CONF_PROBE_LIGHTS: Final = "probe_lights"
CONF_LEARNED_BOUNDS: Final = "learned_bounds"
CONF_HIDDEN_ENTITIES: Final = "hidden_entities"
CONF_MAIN_ENTITY_NAMES: Final = "main_entity_names"
CONF_HIDE_ORIGINAL_ENTITIES: Final = "hide_original_entities"
MAIN_ENTITY_SOURCE_NAME: Final = "Original light"

DEFAULT_MIN_KELVIN: Final = 2700
DEFAULT_MAX_KELVIN: Final = 6500

PLATFORMS: Final = ("light",)
