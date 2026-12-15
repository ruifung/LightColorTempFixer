"""Integration setup tests."""

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import ATTR_ENTITY_ID, ATTR_GROUP_ENTITIES
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry

from custom_components.light_cct_rescale.const import (
    CONF_ENTITIES,
    CONF_HIDE_ORIGINAL_ENTITIES,
    CONF_MAIN_ENTITY_NAMES,
    CONF_MAX_KELVIN,
    CONF_MIN_KELVIN,
    DOMAIN,
    MAIN_ENTITY_SOURCE_NAME,
)
from custom_components.light_cct_rescale.group_utils import (
    get_group_members,
    resolve_group_members,
    store_group_members,
)


async def test_setup_creates_independent_proxy_for_each_target(hass):
    """Set up one proxy entity per selected target light."""
    source_entry = MockConfigEntry(domain="mock_light", title="Source", data={})
    source_entry.add_to_hass(hass)
    source_area = ar.async_get(hass).async_create("Living Room")
    source_device = dr.async_get(hass).async_get_or_create(
        config_entry_id=source_entry.entry_id,
        identifiers={("mock_light", "source_device")},
        name="Source device",
    )
    dr.async_get(hass).async_update_device(source_device.id, area_id=source_area.id)
    er.async_get(hass).async_get_or_create(
        "light",
        "mock_light",
        "warm",
        config_entry=source_entry,
        device_id=source_device.id,
        suggested_object_id="warm",
    )
    for entity_id, name in (("light.warm", "Warm"), ("light.cool", "Cool")):
        hass.states.async_set(
            entity_id,
            "off",
            {
                "friendly_name": name,
                "supported_color_modes": ["color_temp"],
                "min_color_temp_kelvin": 2000,
                "max_color_temp_kelvin": 6500,
            },
        )

    entry = MockConfigEntry(
        domain=DOMAIN,
        title="CCT Rescale",
        data={
            CONF_ENTITIES: ["light.warm", "light.cool"],
            CONF_MIN_KELVIN: 2700,
            CONF_MAX_KELVIN: 6500,
        },
    )
    entry.add_to_hass(hass)

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.LOADED
    assert (
        er.async_get(hass).async_get("light.warm").hidden_by
        is er.RegistryEntryHider.INTEGRATION
    )
    proxy_states = [
        state
        for state in hass.states.async_all("light")
        if state.entity_id not in ("light.warm", "light.cool")
    ]
    assert len(proxy_states) == 2
    assert {state.attributes["min_color_temp_kelvin"] for state in proxy_states} == {
        2700
    }
    assert {state.attributes["max_color_temp_kelvin"] for state in proxy_states} == {
        6500
    }
    warm_proxy = next(
        state
        for state in proxy_states
        if state.attributes["target_entity_id"] == "light.warm"
    )
    assert warm_proxy.attributes["friendly_name"] == "Source device"
    proxy_registry_entry = er.async_get(hass).async_get(warm_proxy.entity_id)
    assert proxy_registry_entry.entity_name == ""
    assert proxy_registry_entry.device_id == source_device.id
    assert dr.async_get(hass).async_get(source_device.id).area_id == source_area.id

    hass.states.async_set(
        "light.warm",
        "on",
        {
            "friendly_name": "Warm",
            "supported_color_modes": ["color_temp"],
            "color_mode": "color_temp",
            "color_temp_kelvin": 1800,
            "min_color_temp_kelvin": 1800,
            "max_color_temp_kelvin": 6000,
        },
    )
    await hass.async_block_till_done()

    assert hass.states.get(warm_proxy.entity_id).attributes["color_temp_kelvin"] == 2700

    assert await hass.config_entries.async_unload(entry.entry_id)
    assert er.async_get(hass).async_get("light.warm").hidden_by is None
    hass.config_entries.async_update_entry(
        entry, options={CONF_HIDE_ORIGINAL_ENTITIES: False}
    )
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert er.async_get(hass).async_get("light.warm").hidden_by is None


async def test_group_helper_tracks_supported_member_proxies(hass):
    """Proxy Zigbee group and CT-capable members; retain unsupported members."""
    source_entry = MockConfigEntry(domain="mock_light", title="Source", data={})
    source_entry.add_to_hass(hass)
    devices = dr.async_get(hass)
    registry = er.async_get(hass)

    for entity_id, modes in (
        ("light.zigbee_group", ["color_temp"]),
        ("light.member_ct", ["color_temp"]),
        ("light.member_rgb", ["rgb"]),
    ):
        device = devices.async_get_or_create(
            config_entry_id=source_entry.entry_id,
            identifiers={("mock_light", entity_id)},
            name=entity_id,
        )
        registry.async_get_or_create(
            "light",
            "zha" if entity_id == "light.zigbee_group" else "mock_light",
            entity_id,
            config_entry=source_entry,
            device_id=device.id,
            suggested_object_id=entity_id.split(".", 1)[1],
        )
        hass.states.async_set(
            entity_id,
            "off",
            {
                "supported_color_modes": modes,
                "min_color_temp_kelvin": 2000,
                "max_color_temp_kelvin": 6500,
                **(
                    {
                        ATTR_GROUP_ENTITIES: [
                            "light.member_ct",
                            "light.member_rgb",
                        ]
                    }
                    if entity_id == "light.zigbee_group"
                    else {}
                ),
            },
        )

    entry = MockConfigEntry(
        domain=DOMAIN,
        title="CCT Rescale group",
        data={
            CONF_ENTITIES: ["light.zigbee_group"],
            CONF_MIN_KELVIN: 2700,
            CONF_MAX_KELVIN: 6500,
        },
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    states = hass.states.async_all("light")
    group_proxy = next(
        state
        for state in states
        if state.attributes.get("target_entity_id") == "light.zigbee_group"
    )
    member_proxy = next(
        state
        for state in states
        if state.attributes.get("target_entity_id") == "light.member_ct"
    )
    assert member_proxy.entity_id in group_proxy.attributes["entity_id"]
    assert member_proxy.entity_id in group_proxy.attributes[ATTR_GROUP_ENTITIES]
    assert "light.member_rgb" in group_proxy.attributes["entity_id"]
    assert (
        len([state for state in states if state.attributes.get("target_entity_id")])
        == 2
    )
    assert (
        registry.async_get("light.member_rgb").hidden_by
        is er.RegistryEntryHider.INTEGRATION
    )

    new_device = devices.async_get_or_create(
        config_entry_id=source_entry.entry_id,
        identifiers={("mock_light", "member_new")},
        name="New member",
    )
    registry.async_get_or_create(
        "light",
        "mock_light",
        "member_new",
        config_entry=source_entry,
        device_id=new_device.id,
        suggested_object_id="member_new",
    )
    hass.states.async_set(
        "light.member_new",
        "off",
        {
            "supported_color_modes": ["color_temp"],
            "min_color_temp_kelvin": 2000,
            "max_color_temp_kelvin": 6500,
        },
    )
    hass.states.async_set(
        "light.zigbee_group",
        "off",
        {
            "supported_color_modes": ["color_temp"],
            "min_color_temp_kelvin": 2000,
            "max_color_temp_kelvin": 6500,
            ATTR_GROUP_ENTITIES: [
                "light.member_ct",
                "light.member_rgb",
                "light.member_new",
            ],
        },
    )
    await hass.async_block_till_done()
    states = hass.states.async_all("light")
    group_proxy = next(
        state
        for state in states
        if state.attributes.get("target_entity_id") == "light.zigbee_group"
    )
    new_proxy = next(
        state
        for state in states
        if state.attributes.get("target_entity_id") == "light.member_new"
    )
    assert new_proxy.entity_id in group_proxy.attributes["entity_id"]

    hass.states.async_set(
        "light.zigbee_group",
        "off",
        {
            "supported_color_modes": ["color_temp"],
            "min_color_temp_kelvin": 2000,
            "max_color_temp_kelvin": 6500,
            ATTR_GROUP_ENTITIES: ["light.member_ct", "light.member_rgb"],
        },
    )
    await hass.async_block_till_done()
    assert hass.states.get(new_proxy.entity_id) is None
    assert registry.async_get(new_proxy.entity_id) is None
    assert registry.async_get("light.member_new").hidden_by is None

    registry.async_update_entity(
        "light.member_ct", new_entity_id="light.member_ct_renamed"
    )
    hass.states.async_remove("light.member_ct")
    hass.states.async_set(
        "light.member_ct_renamed",
        "off",
        {
            "supported_color_modes": ["color_temp"],
            "min_color_temp_kelvin": 2000,
            "max_color_temp_kelvin": 6500,
        },
    )
    hass.states.async_set(
        "light.zigbee_group",
        "off",
        {
            "supported_color_modes": ["color_temp"],
            "min_color_temp_kelvin": 2000,
            "max_color_temp_kelvin": 6500,
            ATTR_GROUP_ENTITIES: [
                "light.member_ct_renamed",
                "light.member_rgb",
            ],
        },
    )
    await hass.async_block_till_done()
    assert hass.states.get(member_proxy.entity_id).attributes["target_entity_id"] == (
        "light.member_ct_renamed"
    )
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_home_assistant_group_helper_tracks_members(hass):
    """Recognize built-in light groups using their entity_id member attribute."""
    source_entry = MockConfigEntry(domain="mock_light", title="Source", data={})
    source_entry.add_to_hass(hass)
    devices = dr.async_get(hass)
    registry = er.async_get(hass)
    for entity_id in ("light.ha_group", "light.ha_member"):
        device = devices.async_get_or_create(
            config_entry_id=source_entry.entry_id,
            identifiers={("mock_light", entity_id)},
            name=entity_id,
        )
        registry.async_get_or_create(
            "light",
            "group" if entity_id == "light.ha_group" else "mock_light",
            entity_id,
            config_entry=source_entry,
            device_id=device.id,
            suggested_object_id=entity_id.split(".", 1)[1],
        )
        hass.states.async_set(
            entity_id,
            "off",
            {
                "supported_color_modes": ["color_temp"],
                "min_color_temp_kelvin": 2000,
                "max_color_temp_kelvin": 6500,
                **(
                    {ATTR_ENTITY_ID: ["light.ha_member"]}
                    if entity_id == "light.ha_group"
                    else {}
                ),
            },
        )

    entry = MockConfigEntry(
        domain=DOMAIN,
        title="CCT Rescale group",
        data={
            CONF_ENTITIES: ["light.ha_group"],
            CONF_MIN_KELVIN: 2700,
            CONF_MAX_KELVIN: 6500,
        },
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    states = hass.states.async_all("light")
    group_proxy = next(
        state
        for state in states
        if state.attributes.get("target_entity_id") == "light.ha_group"
    )
    member_proxy = next(
        state
        for state in states
        if state.attributes.get("target_entity_id") == "light.ha_member"
    )
    assert group_proxy.attributes["entity_id"] == [member_proxy.entity_id]
    assert (
        registry.async_get(member_proxy.entity_id).device_id
        == registry.async_get("light.ha_member").device_id
    )


async def test_group_members_prefer_entity_registry_capabilities(hass):
    """Prefer registry group membership over state attributes."""
    registry = er.async_get(hass)
    registry.async_get_or_create(
        "light",
        "zha",
        "group",
        suggested_object_id="group",
        capabilities={ATTR_GROUP_ENTITIES: ["light.registry_member"]},
    )
    hass.states.async_set(
        "light.group",
        "off",
        {
            ATTR_GROUP_ENTITIES: ["light.state_member"],
            ATTR_ENTITY_ID: ["light.legacy_member"],
        },
    )

    assert get_group_members(hass, "light.group") == ["light.registry_member"]


async def test_stored_group_member_resolves_after_entity_id_change(hass):
    """Resolve stored registry identity after source entity gets renamed."""
    registry = er.async_get(hass)
    registry.async_get_or_create(
        "light", "zha", "member-unique-id", suggested_object_id="old_member"
    )
    stored = store_group_members(hass, {"light.old_member"})

    registry.async_update_entity("light.old_member", new_entity_id="light.new_member")

    assert stored == [{"platform": "zha", "unique_id": "member-unique-id"}]
    assert resolve_group_members(hass, stored) == {"light.new_member"}


@pytest.mark.parametrize("rename_before_unload", [False, True])
async def test_main_source_name_handoff_and_safe_restore(hass, rename_before_unload):
    """Proxy takes device main role; restore source name only if marker remains."""
    source_entry = MockConfigEntry(domain="mock_light", title="Source", data={})
    source_entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=source_entry.entry_id,
        identifiers={("mock_light", "main_source")},
        name="Desk Lamp",
    )
    registry = er.async_get(hass)
    registry.async_get_or_create(
        "light",
        "mock_light",
        "main_source",
        config_entry=source_entry,
        device_id=device.id,
        has_entity_name=True,
        original_name=None,
        suggested_object_id="main_source",
    )
    hass.states.async_set(
        "light.main_source",
        "off",
        {
            "supported_color_modes": ["color_temp"],
            "min_color_temp_kelvin": 2000,
            "max_color_temp_kelvin": 6500,
        },
    )
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="CCT Rescale",
        data={
            CONF_ENTITIES: ["light.main_source"],
            CONF_MIN_KELVIN: 2700,
            CONF_MAX_KELVIN: 6500,
        },
    )
    entry.add_to_hass(hass)

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    source_registry_entry = registry.async_get("light.main_source")
    assert source_registry_entry.name == MAIN_ENTITY_SOURCE_NAME
    assert entry.data[CONF_MAIN_ENTITY_NAMES][0]["original_name"] is None
    proxy_state = next(
        state
        for state in hass.states.async_all("light")
        if state.attributes.get("target_entity_id") == "light.main_source"
    )
    assert proxy_state.entity_id == "light.main_source_rescaled_cct"
    assert registry.async_get(proxy_state.entity_id).entity_name == ""

    if rename_before_unload:
        registry.async_update_entity("light.main_source", name="User source name")

    assert await hass.config_entries.async_unload(entry.entry_id)
    source_registry_entry = registry.async_get("light.main_source")
    assert source_registry_entry.name == (
        "User source name" if rename_before_unload else None
    )
    assert source_registry_entry.hidden_by is None
