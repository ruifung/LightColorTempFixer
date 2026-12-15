"""Config flow for Light CCT Rescale."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.components.light import ColorMode
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import selector

from .const import (
    CONF_ENTITIES,
    CONF_ENTITY_REFERENCES,
    CONF_GROUP_MEMBERS,
    CONF_HIDE_ORIGINAL_ENTITIES,
    CONF_LEARNED_BOUNDS,
    CONF_MAX_KELVIN,
    CONF_MIN_KELVIN,
    CONF_PROBE_LIGHTS,
    DEFAULT_MAX_KELVIN,
    DEFAULT_MIN_KELVIN,
    DOMAIN,
)
from .group_utils import (
    get_group_members,
    resolve_configured_entities,
    resolve_group_members,
    store_entity_reference,
)
from .probe import async_probe_lights


def _schema(defaults: dict[str, Any] | None = None) -> vol.Schema:
    """Build the shared setup/options schema."""
    defaults = defaults or {}
    return vol.Schema(
        {
            vol.Required(
                CONF_ENTITIES,
                default=(defaults.get(CONF_ENTITIES) or [None])[0],
            ): selector.EntitySelector(selector.EntitySelectorConfig(domain="light")),
            vol.Required(
                CONF_MIN_KELVIN,
                default=defaults.get(CONF_MIN_KELVIN, DEFAULT_MIN_KELVIN),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=1000, max=10000, step=1, mode=selector.NumberSelectorMode.BOX
                )
            ),
            vol.Required(
                CONF_MAX_KELVIN,
                default=defaults.get(CONF_MAX_KELVIN, DEFAULT_MAX_KELVIN),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=1000, max=10000, step=1, mode=selector.NumberSelectorMode.BOX
                )
            ),
            vol.Required(
                CONF_HIDE_ORIGINAL_ENTITIES,
                default=defaults.get(CONF_HIDE_ORIGINAL_ENTITIES, True),
            ): selector.BooleanSelector(),
            vol.Required(
                CONF_PROBE_LIGHTS,
                default=defaults.get(CONF_PROBE_LIGHTS, False),
            ): selector.BooleanSelector(),
        }
    )


def _probe_review_schema(learned: dict[str, Any], entity_id: str) -> vol.Schema:
    """Build editable effective-endpoint fields from probe results."""
    bounds = learned.get(entity_id, {})
    number = selector.NumberSelector(
        selector.NumberSelectorConfig(
            min=1000, max=10000, step=1, mode=selector.NumberSelectorMode.BOX
        )
    )
    fields = {}
    min_key, max_key = _probe_review_field_keys(entity_id)
    for key, bound in ((min_key, "min_kelvin"), (max_key, "max_kelvin")):
        value = bounds.get(bound)
        fields[
            vol.Optional(key, default=value) if value is not None else vol.Optional(key)
        ] = number
    return vol.Schema(fields)


def _probe_review_field_keys(entity_id: str) -> tuple[str, str]:
    """Include target identity in labels so repeated review forms stay clear."""
    return (
        f"Effective warmest Kelvin ({entity_id})",
        f"Effective coolest Kelvin ({entity_id})",
    )


def _probe_review_placeholders(hass: Any, entity_id: str) -> dict[str, str]:
    """Name current target clearly on each repeated review form."""
    state = hass.states.get(entity_id)
    name = state.attributes.get("friendly_name", entity_id) if state else entity_id
    return {"name": name, "entity_id": entity_id}


def _set_probe_review_title(flow: Any, hass: Any, entity_id: str) -> None:
    """Put target identity in flow title; frontend may hide descriptions."""
    flow.context["title_placeholders"] = _probe_review_placeholders(hass, entity_id)


def _apply_probe_review(
    hass: Any, learned: dict[str, Any], entity_id: str, user_input: dict[str, Any]
) -> bool:
    """Apply manually reviewed source endpoints; return false for invalid range."""
    bounds = learned.setdefault(
        entity_id,
        {"min_kelvin": None, "max_kelvin": None, "observations": 0},
    )
    min_key, max_key = _probe_review_field_keys(entity_id)
    for input_key, bound_key in (
        (min_key, "min_kelvin"),
        (max_key, "max_kelvin"),
    ):
        if input_key in user_input:
            bounds[bound_key] = user_input[input_key]
    minimum = bounds.get("min_kelvin")
    maximum = bounds.get("max_kelvin")
    if minimum is not None and maximum is not None and minimum >= maximum:
        return False
    state = hass.states.get(entity_id)
    attrs = state.attributes if state is not None else {}
    advertised_min = attrs.get("min_color_temp_kelvin")
    advertised_max = attrs.get("max_color_temp_kelvin")
    if advertised_min is not None and minimum is not None:
        if advertised_max is not None and minimum >= advertised_max:
            return False
        if minimum < advertised_min:
            return False
    if advertised_max is not None and maximum is not None:
        if advertised_min is not None and maximum <= advertised_min:
            return False
        if maximum > advertised_max:
            return False
    return True


def _selected_light_entities(hass: Any, entity_ids: list[str]) -> bool:
    """Check that every selected entity currently advertises color temperature."""
    for entity_id in entity_ids:
        state = hass.states.get(entity_id)
        if state is None:
            return False
        modes = state.attributes.get("supported_color_modes", ())
        if (
            ColorMode.COLOR_TEMP not in modes
            and ColorMode.COLOR_TEMP.value not in modes
        ):
            return False
    return True


def _has_existing_proxy(
    hass: Any, entity_ids: list[str], *, exclude_entry_id: str | None = None
) -> bool:
    """Check whether a target is already proxied or is itself a proxy."""
    registry = er.async_get(hass)
    configured_entries = hass.config_entries.async_entries(DOMAIN)
    targets = set(entity_ids)
    for entity_id in entity_ids:
        state = hass.states.get(entity_id)
        members = get_group_members(hass, entity_id, state)
        if members is not None:
            targets.update(members)
    for entity_id in targets:
        entity = registry.async_get(entity_id)
        if entity is not None and entity.platform == DOMAIN:
            return True
        if any(
            entity_id
            in set(resolve_configured_entities(hass, {**entry.data, **entry.options}))
            | resolve_group_members(hass, entry.data.get(CONF_GROUP_MEMBERS, []))
            for entry in configured_entries
            if entry.entry_id != exclude_entry_id
        ):
            return True
    return False


def _valid_range(user_input: dict[str, Any]) -> bool:
    """Require a non-empty, warm-to-cold Kelvin range."""
    return user_input[CONF_MIN_KELVIN] < user_input[CONF_MAX_KELVIN]


def _selected_entities(user_input: dict[str, Any]) -> list[str]:
    """Normalize selected entity value, including legacy list submissions."""
    selected = user_input[CONF_ENTITIES]
    return [selected] if isinstance(selected, str) else selected


class LightCCTRescaleConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Light CCT Rescale."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Set up selected lights and Kelvin range."""
        errors: dict[str, str] = {}
        if user_input is not None:
            entity_ids = _selected_entities(user_input)
            if len(entity_ids) != 1:
                errors["base"] = "no_entities"
            elif not _selected_light_entities(self.hass, entity_ids):
                errors["base"] = "unsupported_entity"
            elif _has_existing_proxy(self.hass, entity_ids):
                errors["base"] = "already_proxied"
            elif not _valid_range(user_input):
                errors["base"] = "invalid_range"
            else:
                entity_ids = sorted(entity_ids)
                await self.async_set_unique_id(entity_ids[0])
                self._abort_if_unique_id_configured()
                learned_bounds = {}
                if user_input.get(CONF_PROBE_LIGHTS, False):
                    try:
                        learned_bounds = await async_probe_lights(self.hass, entity_ids)
                    except HomeAssistantError:
                        errors["base"] = "probe_failed"
                    if errors:
                        return self.async_show_form(
                            step_id="user", data_schema=_schema(), errors=errors
                        )
                    self._pending_probe_input = user_input
                    self._pending_probe_entities = entity_ids
                    self._pending_probe_bounds = learned_bounds
                    self._pending_review_entities = list(learned_bounds)
                    if not self._pending_review_entities:
                        return self.async_create_entry(
                            title=f"CCT Rescale: {entity_ids[0]}",
                            data={
                                **user_input,
                                CONF_ENTITIES: entity_ids,
                                CONF_ENTITY_REFERENCES: [
                                    store_entity_reference(self.hass, target)
                                    for target in entity_ids
                                ],
                                CONF_HIDE_ORIGINAL_ENTITIES: user_input.get(
                                    CONF_HIDE_ORIGINAL_ENTITIES, True
                                ),
                                CONF_LEARNED_BOUNDS: learned_bounds,
                            },
                        )
                    _set_probe_review_title(
                        self, self.hass, self._pending_review_entities[0]
                    )
                    return self.async_show_form(
                        step_id="probe_review",
                        data_schema=_probe_review_schema(
                            learned_bounds, self._pending_review_entities[0]
                        ),
                        description_placeholders=_probe_review_placeholders(
                            self.hass, self._pending_review_entities[0]
                        ),
                    )
                return self.async_create_entry(
                    title=f"CCT Rescale: {entity_ids[0]}",
                    data={
                        **user_input,
                        CONF_ENTITIES: entity_ids,
                        CONF_ENTITY_REFERENCES: [
                            store_entity_reference(self.hass, entity_id)
                            for entity_id in entity_ids
                        ],
                        CONF_HIDE_ORIGINAL_ENTITIES: user_input.get(
                            CONF_HIDE_ORIGINAL_ENTITIES, True
                        ),
                        CONF_LEARNED_BOUNDS: learned_bounds,
                    },
                )

        return self.async_show_form(
            step_id="user", data_schema=_schema(), errors=errors
        )

    async def async_step_probe_review(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Allow correction of measured source endpoints before saving."""
        entity_ids = self._pending_probe_entities
        learned_bounds = self._pending_probe_bounds
        review_entity = self._pending_review_entities[0]
        _set_probe_review_title(self, self.hass, review_entity)
        if user_input is not None:
            if not _apply_probe_review(
                self.hass, learned_bounds, review_entity, user_input
            ):
                return self.async_show_form(
                    step_id="probe_review",
                    data_schema=_probe_review_schema(learned_bounds, review_entity),
                    errors={"base": "invalid_probe_bounds"},
                    description_placeholders=_probe_review_placeholders(
                        self.hass, review_entity
                    ),
                )
            self._pending_review_entities.pop(0)
            if self._pending_review_entities:
                next_entity = self._pending_review_entities[0]
                return self.async_show_form(
                    step_id="probe_review",
                    data_schema=_probe_review_schema(learned_bounds, next_entity),
                    description_placeholders=_probe_review_placeholders(
                        self.hass, next_entity
                    ),
                )
            entry_input = self._pending_probe_input
            return self.async_create_entry(
                title=f"CCT Rescale: {entity_ids[0]}",
                data={
                    **entry_input,
                    CONF_ENTITIES: entity_ids,
                    CONF_ENTITY_REFERENCES: [
                        store_entity_reference(self.hass, entity_id)
                        for entity_id in entity_ids
                    ],
                    CONF_HIDE_ORIGINAL_ENTITIES: entry_input.get(
                        CONF_HIDE_ORIGINAL_ENTITIES, True
                    ),
                    CONF_LEARNED_BOUNDS: learned_bounds,
                },
            )
        return self.async_show_form(
            step_id="probe_review",
            data_schema=_probe_review_schema(learned_bounds, review_entity),
            description_placeholders=_probe_review_placeholders(
                self.hass, review_entity
            ),
        )

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> LightCCTRescaleOptionsFlow:
        """Create the options flow."""
        return LightCCTRescaleOptionsFlow()


class LightCCTRescaleOptionsFlow(config_entries.OptionsFlowWithReload):
    """Manage selected lights and Kelvin range."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Update configuration and reload entry."""
        errors: dict[str, str] = {}
        if user_input is not None:
            selected_entities = _selected_entities(user_input)
            if len(selected_entities) != 1:
                errors["base"] = "no_entities"
            elif not _selected_light_entities(self.hass, selected_entities):
                errors["base"] = "unsupported_entity"
            elif _has_existing_proxy(
                self.hass,
                selected_entities,
                exclude_entry_id=self.config_entry.entry_id,
            ):
                errors["base"] = "already_proxied"
            elif not _valid_range(user_input):
                errors["base"] = "invalid_range"
            else:
                selected_entities = sorted(selected_entities)
                previous_bounds = {
                    entity_id: bounds
                    for entity_id, bounds in self.config_entry.data.get(
                        CONF_LEARNED_BOUNDS, {}
                    ).items()
                    if entity_id in selected_entities
                }
                previous_bounds.update(
                    {
                        entity_id: bounds
                        for entity_id, bounds in self.config_entry.options.get(
                            CONF_LEARNED_BOUNDS, {}
                        ).items()
                        if entity_id in selected_entities
                    }
                )
                if user_input.get(CONF_PROBE_LIGHTS, False):
                    try:
                        previous_bounds = await async_probe_lights(
                            self.hass, selected_entities
                        )
                    except HomeAssistantError:
                        errors["base"] = "probe_failed"
                        return self.async_show_form(
                            step_id="init",
                            data_schema=_schema(
                                {
                                    **user_input,
                                    CONF_PROBE_LIGHTS: True,
                                }
                            ),
                            errors=errors,
                        )
                    self._pending_probe_input = user_input
                    self._pending_probe_entities = selected_entities
                    self._pending_probe_bounds = previous_bounds
                    self._pending_review_entities = list(previous_bounds)
                    if not self._pending_review_entities:
                        return self.async_create_entry(
                            data={
                                **user_input,
                                CONF_ENTITIES: selected_entities,
                                CONF_ENTITY_REFERENCES: [
                                    store_entity_reference(self.hass, target)
                                    for target in selected_entities
                                ],
                                CONF_HIDE_ORIGINAL_ENTITIES: user_input.get(
                                    CONF_HIDE_ORIGINAL_ENTITIES, True
                                ),
                                CONF_LEARNED_BOUNDS: previous_bounds,
                            }
                        )
                    first_entity = self._pending_review_entities[0]
                    _set_probe_review_title(self, self.hass, first_entity)
                    return self.async_show_form(
                        step_id="probe_review",
                        data_schema=_probe_review_schema(previous_bounds, first_entity),
                        description_placeholders=_probe_review_placeholders(
                            self.hass, first_entity
                        ),
                    )
                return self.async_create_entry(
                    data={
                        **user_input,
                        CONF_ENTITIES: selected_entities,
                        CONF_ENTITY_REFERENCES: [
                            store_entity_reference(self.hass, entity_id)
                            for entity_id in selected_entities
                        ],
                        CONF_HIDE_ORIGINAL_ENTITIES: user_input.get(
                            CONF_HIDE_ORIGINAL_ENTITIES, True
                        ),
                        CONF_LEARNED_BOUNDS: previous_bounds,
                    },
                )

        current = {**self.config_entry.options}
        if not current:
            current = {**self.config_entry.data}
        defaults = {
            CONF_ENTITIES: resolve_configured_entities(self.hass, current),
            CONF_MIN_KELVIN: current.get(CONF_MIN_KELVIN, DEFAULT_MIN_KELVIN),
            CONF_MAX_KELVIN: current.get(CONF_MAX_KELVIN, DEFAULT_MAX_KELVIN),
            CONF_HIDE_ORIGINAL_ENTITIES: current.get(CONF_HIDE_ORIGINAL_ENTITIES, True),
            CONF_PROBE_LIGHTS: False,
        }
        return self.async_show_form(
            step_id="init", data_schema=_schema(defaults), errors=errors
        )

    async def async_step_probe_review(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Allow correction of measured source endpoints before saving options."""
        selected_entities = self._pending_probe_entities
        learned_bounds = self._pending_probe_bounds
        review_entity = self._pending_review_entities[0]
        _set_probe_review_title(self, self.hass, review_entity)
        if user_input is not None:
            if not _apply_probe_review(
                self.hass, learned_bounds, review_entity, user_input
            ):
                return self.async_show_form(
                    step_id="probe_review",
                    data_schema=_probe_review_schema(learned_bounds, review_entity),
                    errors={"base": "invalid_probe_bounds"},
                    description_placeholders=_probe_review_placeholders(
                        self.hass, review_entity
                    ),
                )
            self._pending_review_entities.pop(0)
            if self._pending_review_entities:
                next_entity = self._pending_review_entities[0]
                return self.async_show_form(
                    step_id="probe_review",
                    data_schema=_probe_review_schema(learned_bounds, next_entity),
                    description_placeholders=_probe_review_placeholders(
                        self.hass, next_entity
                    ),
                )
            entry_input = self._pending_probe_input
            return self.async_create_entry(
                data={
                    **entry_input,
                    CONF_ENTITIES: selected_entities,
                    CONF_ENTITY_REFERENCES: [
                        store_entity_reference(self.hass, entity_id)
                        for entity_id in selected_entities
                    ],
                    CONF_HIDE_ORIGINAL_ENTITIES: entry_input.get(
                        CONF_HIDE_ORIGINAL_ENTITIES, True
                    ),
                    CONF_LEARNED_BOUNDS: learned_bounds,
                }
            )
        return self.async_show_form(
            step_id="probe_review",
            data_schema=_probe_review_schema(learned_bounds, review_entity),
            description_placeholders=_probe_review_placeholders(
                self.hass, review_entity
            ),
        )
