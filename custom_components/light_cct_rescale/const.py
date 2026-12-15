"""Constants for the Light CCT Rescale integration."""

from typing import Final

DOMAIN: Final = "light_cct_rescale"

CONF_ENTITIES: Final = "entities"
CONF_MIN_KELVIN: Final = "min_kelvin"
CONF_MAX_KELVIN: Final = "max_kelvin"
CONF_PROBE_LIGHTS: Final = "probe_lights"
CONF_LEARNED_BOUNDS: Final = "learned_bounds"

DEFAULT_MIN_KELVIN: Final = 2700
DEFAULT_MAX_KELVIN: Final = 6500

PLATFORMS: Final = ("light",)
