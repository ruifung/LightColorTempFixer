"""Tests for safe color-temperature probing."""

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
            actual = 2200 if requested == 2000 else 6200
            hass.states.async_set(
                entity_id,
                "on",
                {**attrs, "color_temp_kelvin": actual},
            )

    monkeypatch.setattr(type(hass.services), "async_call", capture_service_call)

    learned = await async_probe_lights(hass, [entity_id])

    assert learned[entity_id] == {
        "min_kelvin": 2200,
        "max_kelvin": 6200,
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
