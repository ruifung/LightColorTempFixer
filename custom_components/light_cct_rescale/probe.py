"""Safely probe target color-temperature limits."""

from __future__ import annotations

import asyncio
from typing import Any
from uuid import uuid4

from homeassistant.components import light
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.event import async_track_state_change_event

from .group_utils import get_group_members

_PROBE_CLAMP_THRESHOLD_MIREDS = 1
_PROBE_TIMEOUT = 45
_PROBE_SETTLE_TIME = 8


async def _set_and_read_kelvin(
    hass: HomeAssistant, entity_id: str, requested_kelvin: float
) -> float | None:
    """Set a test temperature and wait for target state feedback."""
    before = hass.states.get(entity_id)
    previous = (
        before.attributes.get("color_temp_kelvin") if before is not None else None
    )
    changes: asyncio.Queue[float] = asyncio.Queue()
    last_value = float(previous) if previous is not None else None

    @callback
    def state_changed(event: Any) -> None:
        nonlocal last_value
        new_state = event.data.get("new_state")
        if new_state is None:
            return
        value = new_state.attributes.get("color_temp_kelvin")
        if value is not None and (last_value is None or float(value) != last_value):
            last_value = float(value)
            changes.put_nowait(last_value)

    remove_listener = async_track_state_change_event(hass, [entity_id], state_changed)
    try:
        await hass.services.async_call(
            light.DOMAIN,
            light.SERVICE_TURN_ON,
            {"entity_id": entity_id, light.ATTR_COLOR_TEMP_KELVIN: requested_kelvin},
            blocking=True,
        )
        deadline = asyncio.get_running_loop().time() + _PROBE_TIMEOUT
        quiet_until = None
        latest = None
        while True:
            now = asyncio.get_running_loop().time()
            wake_at = (
                min(deadline, quiet_until) if quiet_until is not None else deadline
            )
            try:
                value = await asyncio.wait_for(
                    changes.get(), timeout=max(0, wake_at - now)
                )
            except TimeoutError:
                if quiet_until is not None and latest is not None:
                    return latest
                return None
            latest = value
            quiet_until = asyncio.get_running_loop().time() + _PROBE_SETTLE_TIME
    finally:
        remove_listener()


async def async_probe_lights(
    hass: HomeAssistant, entity_ids: list[str]
) -> dict[str, dict[str, int | float | None]]:
    """Probe selected lights and group members sequentially, then restore scene."""
    probe_entity_ids = list(dict.fromkeys(entity_ids))
    for entity_id in entity_ids:
        members = get_group_members(hass, entity_id)
        if members is None:
            continue
        probe_entity_ids.extend(
            member
            for member in members
            if member not in probe_entity_ids
            and (state := hass.states.get(member)) is not None
            and "color_temp" in state.attributes.get("supported_color_modes", ())
        )
    probe_entity_ids = list(dict.fromkeys(probe_entity_ids))
    scene_id = f"cct_rescale_probe_{uuid4().hex[:12]}"
    scene_entity_id = f"scene.{scene_id}"
    await hass.services.async_call(
        "scene",
        "create",
        {"scene_id": scene_id, "snapshot_entities": probe_entity_ids},
        blocking=True,
    )
    learned: dict[str, dict[str, int | float | None]] = {}
    try:
        for entity_id in probe_entity_ids:
            state = hass.states.get(entity_id)
            if state is None:
                continue
            low = float(state.attributes.get("min_color_temp_kelvin", 2000))
            high = float(state.attributes.get("max_color_temp_kelvin", 6535))
            if low >= high:
                continue
            result: dict[str, int | float | None] = {
                "min_kelvin": None,
                "max_kelvin": None,
                "observations": 0,
            }
            for edge, requested in (("min", low), ("max", high)):
                actual = await _set_and_read_kelvin(hass, entity_id, requested)
                if actual is None:
                    continue
                requested_mireds = round(1_000_000 / requested)
                actual_mireds = round(1_000_000 / actual)
                if (
                    edge == "min"
                    and requested_mireds - actual_mireds
                    >= _PROBE_CLAMP_THRESHOLD_MIREDS
                ):
                    result["min_kelvin"] = actual
                    result["observations"] += 1
                elif (
                    edge == "max"
                    and actual_mireds - requested_mireds
                    >= _PROBE_CLAMP_THRESHOLD_MIREDS
                ):
                    result["max_kelvin"] = actual
                    result["observations"] += 1
            learned[entity_id] = result
    finally:
        try:
            await hass.services.async_call(
                "scene",
                "turn_on",
                {"entity_id": scene_entity_id},
                blocking=True,
            )
        finally:
            await hass.services.async_call(
                "scene",
                "delete",
                {"entity_id": scene_entity_id},
                blocking=True,
            )
    return learned
