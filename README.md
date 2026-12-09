# Neatsvor Integration for Home Assistant

[![EN](https://img.shields.io/badge/English-blue)](README.md)
[![RU](https://img.shields.io/badge/Русский-red)](README_ru.md)
[![HACS Default](https://img.shields.io/badge/HACS-Default-orange.svg)](https://github.com/hacs/default)
[![GitHub Release](https://img.shields.io/github/v/release/CoderAS-ru/hass-neatsvor)](https://github.com/CoderAS-ru/hass-neatsvor/releases/latest)
[![GitHub Downloads](https://img.shields.io/github/downloads/CoderAS-ru/hass-neatsvor/total)](https://github.com/CoderAS-ru/hass-neatsvor/releases)
[![License](https://img.shields.io/github/license/CoderAS-ru/hass-neatsvor)](LICENSE)
[![GitHub stars](https://img.shields.io/github/stars/CoderAS-ru/hass-neatsvor?style=popout&logo=github&logoColor=white)](https://github.com/CoderAS-ru/hass-neatsvor/stargazers)
[![GitHub last commit](https://img.shields.io/github/last-commit/CoderAS-ru/hass-neatsvor?style=popout&logo=github&logoColor=white)](https://github.com/CoderAS-ru/hass-neatsvor/commits/main)

Control your Neatsvor robot vacuum (and other [BlackVision](https://www.blackvision.net/)-based devices using [Libos Home](https://play.google.com/store/apps/details?id=com.blackvision.libos2), [Neatsvor Home](https://play.google.com/store/apps/details?id=com.haibaina.neatsvor), [Joy Life](https://play.google.com/store/apps/details?id=com.blackvision.joylife) apps) in Home Assistant.

<pre>
<img height="500" alt="image 1" src="https://github.com/user-attachments/assets/e140a6bf-8a7f-464d-b152-31dbb924f707" /> <img height="500" alt="image 2" src="https://github.com/user-attachments/assets/2f5d08e0-b3f0-441c-af36-a7f77d1ba803" /> <img height="500" alt="image 3" src="https://github.com/user-attachments/assets/29dae81d-5729-442c-b1e7-98fdd2d992c9" /> <img height="500" alt="image 4" src="https://github.com/user-attachments/assets/33639712-75e9-4605-9ac5-c203d22722e4" /> <img height="500" alt="image 5" src="https://github.com/user-attachments/assets/b232ab60-a8a9-4c75-87fd-507465f21ae0" />
</pre>

## Features

- 🎮 **Full Control**: Start, pause, stop cleaning, return to dock
- 🗺️ **Live Map**: Display the room map with the robot's real-time position
- 📍 **Zone Cleaning**: Select a zone on the map for cleaning (requires [lovelace-xiaomi-vacuum-map-card](https://github.com/PiotrMachowski/lovelace-xiaomi-vacuum-map-card))
- 🧹 **Room Cleaning**: Ability to clean individual rooms by name
- 💧 **Water Level Adjustment** (for mopping models)
- 💨 **Suction Power Adjustment**
- 📊 **Sensors**: Status, battery charge, cleaning time/area
- 🔄 **Consumables**: Display the wear level of the filter and brushes
- 📸 **Cleaning History**: Save and view maps from previous cleanings
- ☁️ **Cloud Maps**: Download and use maps saved in the cloud
- 🌐 **Localization**: Support for Russian and English

### Smart Home with Alice (Yandex)

- 📱 **Voice Control**: Manage and monitor from the "Smart Home with Alice" app (requires [yandex_smart_home](https://github.com/dext0r/yandex_smart_home))
- 🔋 **Battery Status**: Display battery level in the Alice Smart Home app
- 📊 **Sensors in the App**: Access digital sensor values within the Alice Smart Home app

## Installation

### Via Marketplace (ex-HACS)

- Find and install the "Neatsvor" integration in Marketplace (ex-HACS) (default repository).
- Restart Home Assistant.

### Via Marketplace (ex-HACS) — Custom Repository

If the integration is not available in your Marketplace (ex-HACS) list, you can add it manually:

- Add this repository to Marketplace (ex-HACS) as a custom repository.
- Install the Neatsvor integration.
- Restart Home Assistant.

### Manual Installation

- Copy the `custom_components/neatsvor` folder to your `config/custom_components/`
- Restart Home Assistant

## Configuration

### Adding the Integration via UI

1. Go to Settings → Devices & Services
2. Click "+ Add Integration"
3. Find and select "Neatsvor"
4. Choose the app where your vacuum is registered:
   - Libos Home — for BlackVision devices (default)
   - Neatsvor Home — for official Neatsvor vacuums
   - Joy Life — for devices controlled via JoyLife
5. Enter the phone code (country/region) for your account (you can use formats like "+7" or "7")
6. Enter your email and password for the selected app
7. Complete the setup

### Account Requirements

- Create an account in the chosen app and pair your device if you haven't already
- Important rule: One account - one connection
- For control from multiple devices, use the "Share Device" function in the app

### Switching Between Apps

If you have devices in different apps:

- Go to Settings → Devices & Services → Neatsvor → Configure
- Change the "App" parameter
- The integration will automatically reload with the new settings

Note: Using multiple apps simultaneously requires creating separate integration instances.

## ⚠️ !!! Important Update for v2.1.0 and above !!!

In version v2.1.0, the integration's architecture was completely redesigned to support multiple devices. This resulted in a change to the `entity_id` format for ALL entities.

New format: `sensor.neatsvor_<device_id>_status` (instead of `sensor.s700_status`).

What this means for you:

- After the update, your old entities (e.g., `sensor.s700_status`) may become unavailable.
- **Important:** If you have only one device, the integration may keep the simplified format (`s700_*`) for backward compatibility. This is normal — you can continue using the old IDs.

When you need to switch to the new format:

- You have multiple devices
- You are installing the integration from scratch
- You want to unify IDs for all entities

How to switch to the new format:

1. Remove the integration (Settings → Devices & Services → Neatsvor → Remove)
2. Delete all old `s700_*` entities
3. Restart Home Assistant
4. Add the integration again

If you use multiple devices, each will have its own unique `<device_id>`, allowing the integration to distinguish them.

**Recommendation:** If you have one device and everything is working — you don't need to change anything. If you plan to add a second device, it's better to switch to the new format now.

## Usage

### Zone Cleaning

To use zone cleaning, you need to install `lovelace-xiaomi-vacuum-map-card`:

```yaml
type: custom:xiaomi-vacuum-map-card
entity: vacuum.neatsvor_vacuum
map_source:
  camera: camera.neatsvor_<device_id>_live_camera
calibration_source:
  identity: true
zones:
  service: neatsvor.vacuum_clean_zone
  service_data:
    entity_id: vacuum.neatsvor_vacuum
    zones: "[[x1, y1, x2, y2, 1]]"
```

### Voice Cleaning of Individual Rooms
1. Go to Settings → Automations & Scenes → Scripts
2. Click "Create Script" → "Create new script" → "Add Action"
3. In the search field, type 'neatsvor'
4. Select the action 'Neatsvor: Clean room with preset'
5. Specify:
   - Targets → Add target: Select your robot vacuum
   - Room name: The exact name of the room (case-sensitive!)
   - 💡 Important: The room name must exactly match the room name on the robot's map (case-sensitive!).
   - Toggle 'Use Preset' should be ON! (This uses your saved settings for that room)
6. Click 'Save'
7. Enter a name for the script (e.g., Clean Kitchen)
8. Optionally, add a description, area, and icon.

In YAML mode:
```yaml
sequence:
  - action: neatsvor.clean_room_with_preset
    metadata: {}
    data:
      use_preset: true
      room: Kitchen
    target:
      entity_id: vacuum.neatsvor_<device_id>_vacuum
alias: Clean Kitchen
description: Start cleaning the kitchen
```

After creating the script, you need to expose it to Yandex Smart Home via the yandex_smart_home integration configuration (through the integration UI or in YAML):
```yaml
yandex_smart_home:
  filter:
    include_entities:
      - script.clean_kitchen
      - script.clean_living_room  # Create this script similarly to the example
      - script.clean_bedroom      # Create this script similarly to the example
```

After this, the scripts will appear as devices in the "Smart Home with Alice" app, and you can control them by voice:
  - _"Alice, turn on the kitchen cleaning"_
  - _"Alice, turn off the living room cleaning"_

When scripts are assigned to areas, they will be automatically added to the corresponding areas in Yandex Smart Home.

ℹ️ The "turn off" command will also work — the script will simply run, since it has no "on/off" state.

## Services

| Service | Description |
|---------|-------------|
| `neatsvor.vacuum_clean_zone` | Start zone cleaning |
| `neatsvor.clean_room_with_preset` | Clean a room using saved presets |
| `neatsvor.set_reference_map` | Set the current map as reference |
| `neatsvor.restore_reference_map` | Restore room config from reference map |
| `neatsvor.compare_with_reference` | Compare current map with reference |
| `neatsvor.request_all_data` | Request all data like the official app |
| `neatsvor.request_map` | Request the current map |
| `neatsvor.build_map` | Fast map build without cleaning |
| `neatsvor.empty_dust` | Force empty the dust bin |
| `neatsvor.use_cloud_map` | Use a specific cloud map as current |
| `neatsvor.use_selected_cloud_map` | Use the selected cloud map as current |
| `neatsvor.force_load_history` | Force-load all cleaning history maps |
| `neatsvor.cleanup_maps` | Remove old realtime maps and metadata |
| `neatsvor.cleanup_history_maps` | Clean up old history maps |
| `neatsvor.cleanup_all_except_current` | Clean up all history maps except current |
| `neatsvor.force_update_maps` | Force-refresh all map-related sensors |
| `neatsvor.save_select_states` | Save current select-entity states |
| `neatsvor.restore_select_states` | Restore saved select-entity states |

## Example Automation: Status Notifications

This example automation sends you notifications about your vacuum's status, including a map preview when an error occurs. It supports both persistent notifications in the Home Assistant UI and push notifications to your mobile device.

### Features

- 🔔 **Start/Pause/Return notifications** — get alerted when the vacuum starts, pauses, or returns to the dock.
- ✅ **Cleaning summary** — receive a report with cleaning time, area, battery level, and a link to the map.
- ⚠️ **Error alerts** — get a critical notification with the map showing the robot's last position.
- 🔋 **Charging status** — notifications when the vacuum is fully charged.

### How to use

1. Copy the automation code from the link below.
2. Replace the placeholder variables with your own entity names and personal details.
3. Paste the automation into your `automations.yaml` file or create it via the Home Assistant UI.

[📄 Download the automation example](SAMPLE_automation_neatsvor_status.yaml)

### Required entities

Make sure you have the following sensors from the Neatsvor integration:

- `sensor.neatsvor_<device_id>_status` — current vacuum status.
- `sensor.neatsvor_<device_id>_clean_history` — cleaning history records.
- `sensor.neatsvor_<device_id>_map_data` — map data with the `map_path` attribute.
- `sensor.neatsvor_<device_id>_current_clean_time` — current cleaning time.
- `sensor.neatsvor_<device_id>_current_clean_area` — current cleaning area.
- `sensor.neatsvor_<device_id>_battery` — battery level.

### Customization

You can easily customize the automation by modifying the variables at the top of the script:

```yaml
variables:
  # ========== PERSONAL DATA (REPLACE WITH YOUR OWN) ==========
  external_url: "https://YOUR-DOMAIN.duckdns.org:8123"    # Your Home Assistant URL
  mobile_notify_service: "notify.mobile_app_YOUR_DEVICE" # Your mobile notification service
  
  # ========== ENTITY NAMES (REPLACE WITH YOUR OWN) ==========
  vacuum_status_entity: "sensor.neatsvor_<device_id>_status"
  vacuum_clean_history: "sensor.neatsvor_<device_id>_clean_history"
  vacuum_map_data: "sensor.neatsvor_<device_id>_map_data"
  vacuum_clean_time: "sensor.neatsvor_<device_id>_current_clean_time"
  vacuum_clean_area: "sensor.neatsvor_<device_id>_current_clean_area"
  vacuum_battery: "sensor.neatsvor_<device_id>_battery"
```

## Supported Devices
### Neatsvor
  - [S700](https://neatsvor.ru/product/productDetail?spuId=28)
  - [N7](https://neatsvor.ru/product/productDetail?spuId=40)

### BlackVision
  - Other BlackVision platform devices

### JoyLife
  - Devices managed via JoyLife

## Troubleshooting
### Authentication Error
- Check your email and password
- Ensure the correct region (RU/CN/DE) is selected
- Verify the correct app is chosen

### Map Not Displayed
- Make sure the robot has completed at least one cleaning
- Check the MQTT connection in the logs
- Try calling the neatsvor.request_map service

### Zone Cleaning Doesn't Work
- Ensure xiaomi-vacuum-map-card is installed
- Check that the map is displayed correctly
- Make sure the robot is not on the dock

### MQTT Issues
- Ensure outgoing connections to port 8011 are allowed in your network
- Check that a firewall isn't blocking connections to the BlackVision MQTT servers

### Logs
Logs can be viewed at **Settings → System → Logs** → select `custom_components.neatsvor`.

## Known Limitations
- Zone cleaning coordinates are automatically adjusted for the map's origin offset
- Map editing (splitting/merging rooms) is not implemented
- Using multiple apps simultaneously requires separate integration instances

## Contributing
If you find a bug or want to suggest an improvement:
1. Create an Issue on GitHub
2. Submit a Pull Request with your changes

## Technical Details
### How the Integration Works
This integration uses **reverse-engineering** of the official mobile app to fully understand the data exchange protocol with the devices.

**Key implementation features:**

- 🔍 **Dynamic DP Schema**: The integration retrieves the current Data Point schema for your specific vacuum model directly from the cloud.
- 📡 **Native MQTT Protocol**: Direct interaction with the device via the MQTT broker, just like the official app.
- 🗺️ **Full Map Support**: Decoding of the proprietary map format.
- 🔄 **Up-to-Date**: When new models or functions are added to the app, the integration automatically supports them (if they use existing DPs).

### Why This Matters
By retrieving the DP schema from the cloud, the integration:
- Supports all vacuum models without needing an update for each one
- Automatically obtains new device capabilities
- Correctly displays all sensors and settings for your specific model

### Legal Information

This integration was created for educational purposes and for the Home Assistant community. The developer is not affiliated with BlackVision or Neatsvor. All trademarks are the property of their respective owners.

> **Note**: This integration does not modify device firmware, bypass security systems, or violate the terms of use of the official applications.

## License
MIT License - free use, modification, and distribution.
