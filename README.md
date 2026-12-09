# Neatsvor Integration for Home Assistant

[![EN](https://img.shields.io/badge/English-blue)](README.md)
[![RU](https://img.shields.io/badge/Русский-red)](README_ru.md)
[![HACS Custom](https://img.shields.io/badge/HACS-Custom-orange.svg)](https://hacs.xyz/docs/faq/custom_repositories)
[![GitHub Release](https://img.shields.io/github/v/release/CoderAS-ru/hass-neatsvor)](https://github.com/CoderAS-ru/hass-neatsvor/releases/latest)
[![GitHub Downloads](https://img.shields.io/github/downloads/CoderAS-ru/hass-neatsvor/total)](https://github.com/CoderAS-ru/hass-neatsvor/releases)
[![License](https://img.shields.io/github/license/CoderAS-ru/hass-neatsvor)](LICENSE)
[![GitHub stars](https://img.shields.io/github/stars/CoderAS-ru/hass-neatsvor?style=popout&logo=github&logoColor=white)](https://github.com/CoderAS-ru/hass-neatsvor/stargazers)
[![GitHub last commit](https://img.shields.io/github/last-commit/CoderAS-ru/hass-neatsvor?style=popout&logo=github&logoColor=white)](https://github.com/CoderAS-ru/hass-neatsvor/commits/main)

Integration for controlling Neatsvor vacuum cleaners (and other devices on the [BlackVision](https://www.blackvision.net/) platform, controlled via the [Libos Home](https://play.google.com/store/apps/details?id=com.blackvision.libos2), [Neatsvor Home](https://play.google.com/store/apps/details?id=com.haibaina.neatsvor), [Joy Life](https://play.google.com/store/apps/details?id=com.blackvision.joylife) apps) in Home Assistant.

<pre>
<img height="500" alt="image 1" src="https://github.com/user-attachments/assets/e140a6bf-8a7f-464d-b152-31dbb924f707" /> <img height="500" alt="image 2" src="https://github.com/user-attachments/assets/2f5d08e0-b3f0-441c-af36-a7f77d1ba803" /> <img height="500" alt="image 3" src="https://github.com/user-attachments/assets/29dae81d-5729-442c-b1e7-98fdd2d992c9" /> <img height="500" alt="image 4" src="https://github.com/user-attachments/assets/33639712-75e9-4605-9ac5-c203d22722e4" /> <img height="500" alt="image 5" src="https://github.com/user-attachments/assets/b232ab60-a8a9-4c75-87fd-507465f21ae0" />
</pre>

## Features

- 🎮 **Full control**: start/pause/stop cleaning, return to dock
- 🗺️ **Live map**: room map display with the robot position
- 📍 **Zone cleaning**: selecting a cleaning zone on the map (requires [lovelace-xiaomi-vacuum-map-card](https://github.com/PiotrMachowski/lovelace-xiaomi-vacuum-map-card))
- 🧹 **Room cleaning**: ability to clean individual rooms
- 💧 **Water level adjustment** (for models with mopping mode)
- 💨 **Suction power adjustment**
- 📊 **Sensors**: status, battery level, cleaning time/area
- 🔄 **Consumables**: filter and brush wear display
- 📸 **Cleaning history**: saving maps of previous cleanings
- ☁️ **Cloud maps**: loading and using saved maps
- 🌐 **Localization**: Russian and English support

### Alice smart home
- 📱 **Voice control**: control and monitoring from the Alice smart home app (requires [yandex_smart_home](https://github.com/dext0r/yandex_smart_home))
- 🔋 **Battery charge**: battery level display in the Alice smart home app
- 📊 **In-app sensors**: ability to get numeric sensor values in the Alice smart home app

## Installation

### Via Marketplace (ex-HACS)

1. Find and install the "Neatsvor" integration in Marketplace (ex-HACS) (default repository).
2. Restart Home Assistant.

### Via Marketplace (ex-HACS) — custom repository

If the integration does not appear in your Marketplace (ex-HACS) list, you can add it manually:

1. Add this repository to HACS as a custom repository.
2. Install the Neatsvor integration.
3. Restart Home Assistant.

### Manual installation

1. Copy the `custom_components/neatsvor` folder to `config/custom_components/`
2. Restart Home Assistant

## Configuration

### Adding the integration via UI

1. Go to **Settings → Devices & Services**
2. Click **"+ Add Integration"**
3. Find **"Neatsvor"** in the list
4. Select the **app** the vacuum is registered in:
   - **Libos Home** — for BlackVision devices (default)
   - **Neatsvor Home** — for official Neatsvor vacuums
   - **Joy Life** — for devices controlled via JoyLife
5. Enter the phone **country/region code** used for the account in the app (you can enter it both as "+7" and "7")
6. Enter the **email and password** of the account in the selected app
7. Complete the setup

### Account requirements

- If necessary, create an account in the selected app and link the device
- **Important rule**: "one account — one connection"
- To control the device from multiple accounts, use the "Share device" feature in the app

### Switching between apps

If you have devices in different apps, you can:

1. Go to **Settings → Devices & Services → Neatsvor → Configure**
2. Change the **"App"** parameter to the desired one
3. The integration will automatically reload with the new settings

> **Note**: Using multiple apps simultaneously requires separate integration instances.

## ⚠️ !!! Important update for v2.1.0 and above !!!

In v2.1.0 the integration architecture was completely reworked to support multiple devices. This changed the **`entity_id` format for ALL entities**.

**New format:** `sensor.neatsvor_<device_id>_status` (instead of `sensor.s700_status`).

**What this means for you:**

1. **After updating**, your old entities (e.g., `sensor.s700_status`) **may become unavailable**.
2. **Important:** If you have **only one device**, the integration may keep the simplified format (`s700_*`) for backward compatibility. This is fine — you can keep using the old IDs.
3. **When you should switch to the new format:**
   - You have several devices
   - You install the integration from scratch
   - You want unified IDs for all entities
4. **How to switch to the new format:**
   - Remove the integration (Settings → Devices & Services → Neatsvor → Delete)
   - Delete all old `s700_*` entities
   - Restart Home Assistant
   - Add the integration again
5. **If you use multiple devices**, each will have its own unique `<device_id>`, allowing the integration to distinguish them.

**Recommendation:** If you have one device and everything works — you can change nothing. If you plan to add a second device — it is better to switch to the new format right away.

## Usage

### Zone cleaning

To use zone cleaning, install [lovelace-xiaomi-vacuum-map-card](https://github.com/PiotrMachowski/lovelace-xiaomi-vacuum-map-card):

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

### Voice cleaning of individual rooms

1. Go to **Settings → Automations & Scenes → Scripts**
2. Click **"Create Script" → "Create a new script" → "Add Action"**
3. Type **'neatsvor'** in the search box
4. Select the action **'Neatsvor: Clean room with preset'**
5. Specify:
   - **Target → Add target**: select your robot vacuum
   - In the **Room name** field: enter the room name
   **💡 Important**: The room name must **exactly match the room name on the robot's map (case matters!)**.
   - The **'Use Preset'** switch must be enabled!
6. Click 'Save'.
7. Enter the script name:
   - **Name**: `Kitchen cleaning`
8. Optionally add a description, area, label:
   - **Description**: `Start cleaning in the kitchen`

Or in YAML mode:
```yaml
sequence:
  - action: neatsvor.clean_room_with_preset
    metadata: {}
    data:
      use_preset: true
      room: Kitchen
    target:
      entity_id: vacuum.neatsvor_<device_id>_vacuum
alias: Kitchen cleaning
description: Start cleaning in the kitchen
```
After creating the script, it must be exported to Yandex Smart Home. Via the [yandex_smart_home](https://github.com/dext0r/yandex_smart_home) integration UI or in YAML:
```yaml
yandex_smart_home:
  filter:
    include_entities:
      - script.kitchen_cleaning
      - script.living_room_cleaning # Create a script similarly
      - script.bedroom_cleaning     # Create a script similarly
```
After that, devices/scripts will appear in the "Alice smart home" app that can be voice-controlled:

   - _"Alice, start cleaning in the kitchen"_
   - _"Alice, stop cleaning in the living room"_

When scripts are bound to areas, they are automatically added to Yandex Smart Home areas.

ℹ️ The "stop" command will also work — the script will simply run, as it has no on/off state.

## Services

| Service | Description |
|---------|-------------|
| `neatsvor.vacuum_clean_zone` | Start zone cleaning |
| `neatsvor.clean_room_with_preset` | Clean a room using saved presets |
| `neatsvor.set_reference_map` | Save the current map as the reference map |
| `neatsvor.restore_reference_map` | Restore the room configuration from the reference map |
| `neatsvor.compare_with_reference` | Compare the current map with the reference map |
| `neatsvor.request_all_data` | Request all data, as in the official app |
| `neatsvor.request_map` | Request the current map |
| `neatsvor.build_map` | Quick map building without cleaning |
| `neatsvor.empty_dust` | Force-empty the dust bin |
| `neatsvor.use_cloud_map` | Use a specific cloud map as the current one |
| `neatsvor.use_selected_cloud_map` | Use the selected cloud map as the current one |
| `neatsvor.force_load_history` | Force-load all cleaning history maps |
| `neatsvor.cleanup_maps` | Delete old real-time cleaning maps and their metadata |
| `neatsvor.cleanup_history_maps` | Clean up old history maps |
| `neatsvor.cleanup_all_except_current` | Delete all history maps except the current one |
| `neatsvor.force_update_maps` | Force-update all map sensors |
| `neatsvor.save_select_states` | Save the current states of select entities |
| `neatsvor.restore_select_states` | Restore the saved states of select entities |

## Automation example: Status notifications

This automation example sends you vacuum status notifications, including a map when an error occurs. Both persistent notifications in the Home Assistant UI and push notifications to a mobile device are supported.

### Features

- 🔔 **Start/pause/return notifications** — get alerts when cleaning starts, is paused, and when the robot returns to the dock.
- ✅ **Cleaning report** — a report with time, area, battery level and a map link.
- ⚠️ **Error alerts** — a critical notification with a map of where the robot stopped.
- 🔋 **Charging status** — a notification about the full charge.

### How to use

1. Copy the automation code from the link below.
2. Replace the placeholder variables with your own entity names and personal data.
3. Paste the automation into the `automations.yaml` file or create it via the Home Assistant UI.

[📄 Download the automation example](SAMPLE_automation_neatsvor_status.yaml)

### Required entities

Make sure you have the following Neatsvor integration sensors:

- `sensor.neatsvor_<device_id>_status` — current vacuum status.
- `sensor.neatsvor_<device_id>_clean_history` — cleaning history records.
- `sensor.neatsvor_<device_id>_map_data` — map data with the `map_path` attribute.
- `sensor.neatsvor_<device_id>_current_clean_time` — current cleaning time.
- `sensor.neatsvor_<device_id>_current_clean_area` — current cleaning area.
- `sensor.neatsvor_<device_id>_battery` — battery level.

### Configuration

You can easily customize the automation by changing the variables at the beginning of the script:

```yaml
variables:
  # ========== PERSONAL DATA (REPLACE WITH YOUR OWN) ==========
  external_url: "https://YOUR-DOMAIN.duckdns.org:8123"       # Your Home Assistant URL
  mobile_notify_service: "notify.mobile_app_YOUR_DEVICE" # Your notification service
  
  # ========== ENTITY NAMES (REPLACE WITH YOUR OWN) ==========
  vacuum_status_entity: "sensor.neatsvor_<device_id>_status"
  vacuum_clean_history: "sensor.neatsvor_<device_id>_clean_history"
  vacuum_map_data: "sensor.neatsvor_<device_id>_map_data"
  vacuum_clean_time: "sensor.neatsvor_<device_id>_current_clean_time"
  vacuum_clean_area: "sensor.neatsvor_<device_id>_current_clean_area"
  vacuum_battery: "sensor.neatsvor_<device_id>_battery"
```

## Supported devices
### Neatsvor 
  - [S700](https://neatsvor.ru/product/productDetail?spuId=28)
  - [N7](https://neatsvor.ru/product/productDetail?spuId=40)

### BlackVision
  - Other BlackVision platform devices (being tested)

### JoyLife
  - Devices running JoyLife (being tested)

## Troubleshooting

### Authentication error
- Check that the email and password are correct
- Make sure the correct region (RU/CN/DE) is selected
- Make sure the correct app is selected

### Map is not displayed
- Make sure the robot has completed at least one cleaning
- Check the MQTT connection in the logs
- Try calling the `neatsvor.request_map` service

### Zone cleaning does not work
- Make sure xiaomi-vacuum-map-card is installed
- Check that the map is displayed correctly
- Make sure the robot is not on the dock

### MQTT issues
- Make sure outgoing connections to port 8011 are allowed on your network
- Make sure your firewall does not block connections to BlackVision MQTT servers

### Logs
Logs can be viewed in **Settings → System → Logs** → select `custom_components.neatsvor`

## Known limitations
- Zone cleaning coordinates are automatically adjusted for the map origin offset
- Map editing (splitting/merging rooms) is not implemented
- Using multiple apps simultaneously requires separate integration instances

## Contributing
If you found a bug or want to suggest an improvement:
1. Create an [Issue](https://github.com/CoderAS-ru/hass-neatsvor/issues) on GitHub
2. Submit a Pull Request with your changes

## Acknowledgements
- [Piotr Machowski (PiotrMachowski)](https://github.com/PiotrMachowski) for [xiaomi-vacuum-map-card](https://github.com/PiotrMachowski/lovelace-xiaomi-vacuum-map-card)
- [Artem Sorokin (dext0r)](https://github.com/dext0r) for [yandex_smart_home](https://github.com/dext0r/yandex_smart_home)
- All testers and users of the integration

## Technical details

### How the integration works

The integration uses **reverse engineering** of the official mobile app to fully understand the data exchange protocol with the devices.

**Key implementation features:**

- 🔍 **Dynamic DP scheme** — the integration receives the actual Data Point scheme for the specific vacuum model directly from the cloud
- 📡 **Native MQTT protocol** — direct interaction with the device via an MQTT broker, just like the official app
- 🗺️ **Full map support** — decoding of the proprietary map format
- 🔄 **Up to date** — when new models or features are added to the app, the integration automatically supports them (if they use existing DPs)

### Why this matters

Thanks to receiving the DP scheme from the cloud, the integration:
- Supports all vacuum models without requiring updates
- Automatically picks up new device features
- Correctly displays all sensors and settings of the specific model in use

### Legal information

The integration is created for educational purposes and for the Home Assistant community. The developer is not affiliated with BlackVision or Neatsvor. All trademarks belong to their respective owners.

**Note**: The integration does not modify device firmware, bypass protection systems, or violate the terms of use of the official apps.

## License
MIT License — free use, modification and distribution
