"""Tests for safe color-temperature probing."""

import asyncio

from custom_components.light_cct_rescale import probe
from custom_components.light_cct_rescale.probe import async_probe_lights


async def test_probe_snapshots_restores_and_deletes_scene(hass, monkeypatch):
    """Probe both endpoints and always restore the saved scene."""
    entity_id = "light.target"
    attrs = {
        "supported_color_modes": ["color_temp"],
        "color_mode": "color_temp",
        "min_color_temp_kelvin": 2000,
        "max_color_temp_kelvin": 6500,
        "color_temp_kelvin": 4000,
    }
    hass.states.async_set(entity_id, "off", attrs)
    calls = []

    async def capture_service_call(_registry, domain, service, data, **kwargs):
        calls.append((domain, service, data))
        if domain == "light" and service == "turn_on":
            requested = data["color_temp_kelvin"]
            actual = 2020 if requested == 2000 else 6451
            hass.states.async_set(
                entity_id,
                "on",
                {**attrs, "color_temp_kelvin": actual},
            )

    monkeypatch.setattr(type(hass.services), "async_call", capture_service_call)

    learned = await async_probe_lights(hass, [entity_id])

    assert learned[entity_id] == {
        "min_kelvin": 2020,
        "max_kelvin": 6451,
        "observations": 2,
    }
    assert [service for _, service, _ in calls] == [
        "create",
        "turn_on",
        "turn_on",
        "turn_on",
        "delete",
    ]
    assert calls[0][2]["snapshot_entities"] == [entity_id]
    assert calls[-2][2]["entity_id"].startswith("scene.cct_rescale_probe_")


async def test_probe_waits_for_delayed_stable_feedback(hass, monkeypatch):
    """Use final state after delayed Zigbee feedback, not first intermediate."""
    entity_id = "light.target"
    attrs = {"color_temp_kelvin": 4000}
    hass.states.async_set(entity_id, "on", attrs)
    monkeypatch.setattr(probe, "_PROBE_TIMEOUT", 0.5)
    monkeypatch.setattr(probe, "_PROBE_SETTLE_TIME", 0.05)

    async def delayed_final_state():
        await asyncio.sleep(0.02)
        hass.states.async_set(entity_id, "on", {"color_temp_kelvin": 2200})

    async def capture_service_call(_registry, _domain, _service, _data, **_kwargs):
        hass.states.async_set(entity_id, "on", {"color_temp_kelvin": 3448})
        hass.async_create_task(delayed_final_state())

    monkeypatch.setattr(type(hass.services), "async_call", capture_service_call)

    actual = await probe._set_and_read_kelvin(hass, entity_id, 2000)

    assert actual == 2200


async def test_group_probe_tests_members_sequentially(hass, monkeypatch):
    """Probe group first, then each color-temperature member individually."""
    group_id = "light.group"
    member_ids = ["light.member_a", "light.member_b"]
    hass.states.async_set(
        group_id,
        "off",
        {
            "supported_color_modes": ["color_temp"],
            "min_color_temp_kelvin": 2000,
            "max_color_temp_kelvin": 6500,
            "entity_id": member_ids,
        },
    )
    for member_id in member_ids:
        hass.states.async_set(
            member_id,
            "off",
            {
                "supported_color_modes": ["color_temp"],
                "min_color_temp_kelvin": 2100,
                "max_color_temp_kelvin": 6200,
            },
        )
    calls = []
    snapshots = []

    async def capture_service_call(_registry, domain, service, data, **_kwargs):
        if domain == "scene" and service == "create":
            snapshots.extend(data["snapshot_entities"])

    async def record_probe(_hass, entity_id, requested_kelvin):
        calls.append((entity_id, requested_kelvin))
        return requested_kelvin

    monkeypatch.setattr(type(hass.services), "async_call", capture_service_call)
    monkeypatch.setattr(probe, "_set_and_read_kelvin", record_probe)

    result = await probe.async_probe_lights(hass, [group_id])

    assert list(result) == [group_id, *member_ids]
    assert snapshots == [group_id, *member_ids]
    assert calls == [
        (group_id, 2000),
        (group_id, 6500),
        (member_ids[0], 2100),
        (member_ids[0], 6200),
        (member_ids[1], 2100),
        (member_ids[1], 6200),
    ]
