# Light CCT Rescale

Home Assistant custom helper integration. It creates one independent proxy light per selected target, exposes a configurable Kelvin range, rescales color-temperature commands against each target's live Kelvin bounds, and forwards other light controls and state. Selecting a light group creates a managed proxy for the group and its supported members.

## Problems this solves

- **Zigbee lights report inaccurate color-temperature ranges.** Many lights report Kelvin limits that do not match their useful or reachable range, making Home Assistant's color-temperature control misleading. The proxy exposes a user-selected warm-to-cool Kelvin range and maps requests across the source light's effective range.
- **The device clamps below the range Zigbee2MQTT advertises.** For example, Z2M may advertise 150–500 mired while the light only accepts 155–495 mired. Probe the group and each color-temperature-capable member to discover endpoint clamps; measured bounds are saved and used when mapping proxy commands. You can review and correct probe results manually. Pause automations that also adjust color temperature while probing.

**Model assumption:** Rescaling treats the supported range as a linear blend between the warm and cool LED endpoints. Lights with nonlinear channel mixing may not produce physically accurate intermediate color temperatures; this integration does not measure or correct that behavior.

## Install in Home Assistant

### Marketplace installation

[![Open Light CCT Rescale in the Home Assistant Marketplace](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=ruifung&repository=LightColorTempFixer&category=integration)

Use the button to open this repository in the Marketplace, then install it. Add it as a custom repository if prompted.

### Manual installation

1. Copy `custom_components/light_cct_rescale` into Home Assistant's `config/custom_components/` directory.
2. Restart Home Assistant.

### Add the integration

[![Add Light CCT Rescale to Home Assistant](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=light_cct_rescale)

After installation, use the button or go to **Settings → Devices & services → Add integration**. Select a target light or light group and set the warmest and coolest Kelvin values. Update these through the integration's **Configure** action. Restart Home Assistant if prompted.

Optional **Probe lights now** tests each selected light's advertised warm and cool limits to detect device-side clamping. It is off by default. For groups, it probes the group first, then each color-temperature-capable member individually, one at a time. The probe waits up to 45 seconds for device feedback and uses the last reading after 8 seconds without another change, avoiding transient Zigbee readings. After probing, review and optionally correct each measured entity's endpoints before saving. Probing changes each light briefly; the integration snapshots all selected lights into a temporary scene, restores that scene afterward, then deletes it.

To reprobe later, call the **Light CCT Rescale: Probe device limits** action and select the helper. Fresh results replace prior probed bounds and update active proxies immediately. Pause automations such as Adaptive Lighting during a probe so they do not interfere with measurements.

**Hide original lights** is enabled by default. It hides selected source entities from Home Assistant's entity list while proxies are configured; source entities remain usable by services and automations. If a source is its device's main entity, the proxy takes that role and the source is temporarily named **Original light**. The previous name is restored on removal unless user changed it while helper was active. Visibility returns when no helper uses the source, or when this option is disabled.

### Light groups

Group detection follows Home Assistant's frontend: prefer registry `group_entities` capabilities, then the state's `group_entities` attribute, then its `entity_id` list. One config entry manages the group proxy and proxies for all current group members that advertise color-temperature support. The group proxy continues to control the original group; each member proxy controls its individual source light. Member proxies are attached to their respective source devices, while the group proxy is attached to the group device. The proxy group's `entity_id` and `group_entities` attributes list proxy members; members without color-temperature support remain listed as their original entities and are handled through the underlying group. Registry platform and unique IDs are stored when available, so entity ID changes do not break source associations.

Membership changes are followed automatically: added supported members get proxies, and removed members' proxies are removed. With **Hide original lights** enabled, the source group and all its members are hidden while managed; a removed member becomes visible again unless another helper still uses it.

The entity selector filters to the `light` domain. Home Assistant does not offer a color-mode capability filter in this selector, so the flow validates that the chosen light currently advertises `color_temp`. For groups, members without color-temperature support are left without proxies.

For each target, proxy `min_kelvin` maps to its `min_color_temp_kelvin`, and proxy `max_kelvin` maps to its `max_color_temp_kelvin`. Bounds update with target state changes. Other supported light modes, state attributes, effects, transitions, and flashes pass through.

## Development and testing

Requirements: [mise](https://mise.jdx.dev/), [Podman](https://podman.io/), and a running Podman machine on Windows/macOS.

```powershell
mise install
mise run install
mise run test
mise run lint
mise run check
```

- `mise.toml` pins Python 3.14.8 and uv 0.12.23.
- `uv.lock` pins the Home Assistant 2026.12.2 test environment (`pytest-homeassistant` 2026.12.2) and Ruff 0.14.10.
- `mise run test` runs tests in Podman with Python 3.14.2. Home Assistant's pytest plugin imports Unix-only `fcntl`, so its tests cannot run on native Windows Python. The container uses a temporary, filtered SSH `known_hosts` copy to avoid errors from unrelated malformed entries in the user's SSH file; it does not alter that source file.
- `mise run lint` runs Ruff lint and format checks on the host.
- `mise run check` runs both lint and tests.

The test suite covers config-flow capability validation, per-target and light-group proxy setup, dynamic group membership, state mirroring, Kelvin conversion, and service argument forwarding.

## Publishing a release

HACS uses published GitHub releases to offer versions and updates. To publish one:

1. Set `version` in `custom_components/light_cct_rescale/manifest.json` to the release version, without a leading `v` (for example, `0.2.0`).
2. Commit and push that change.
3. Create and push the matching tag, with a leading `v` (for example, `v0.2.0`).

The release workflow runs tests and lint, checks tag/manifest version agreement, then publishes a GitHub release with commit subjects since previous tag and a full-changelog link. A failed check blocks publishing.

## Implementation references

- [Light entity](https://developers.home-assistant.io/docs/core/entity/light/): color modes, Kelvin bounds, supported features, and turn-on/off arguments.
- [Config flow](https://developers.home-assistant.io/docs/config_entries_config_flow_handler/): UI setup and validation.
- [Options flow](https://developers.home-assistant.io/docs/config_entries_options_flow_handler/): per-entry configuration changes.
- [Integration manifest](https://developers.home-assistant.io/docs/creating_integration_manifest/): helper integration type and manifest fields.
- [Custom integration translations](https://developers.home-assistant.io/docs/internationalization/custom_integration/): shipped `translations/en.json`.
