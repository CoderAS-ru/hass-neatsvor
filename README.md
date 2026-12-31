# Neatsvor Integration for Home Assistant

[![EN](https://img.shields.io/badge/English-blue)](README.md)
[![RU](https://img.shields.io/badge/Русский-red)](README_ru.md)
[![HACS Custom](https://img.shields.io/badge/HACS-Custom-orange.svg)](https://hacs.xyz/docs/faq/custom_repositories)
[![GitHub Release](https://img.shields.io/github/v/release/CoderAS-ru/hass-neatsvor)](https://github.com/CoderAS-ru/hass-neatsvor/releases/latest)
[![GitHub Downloads](https://img.shields.io/github/downloads/CoderAS-ru/hass-neatsvor/total)](https://github.com/CoderAS-ru/hass-neatsvor/releases)
[![License](https://img.shields.io/github/license/CoderAS-ru/hass-neatsvor)](LICENSE)
[![GitHub stars](https://img.shields.io/github/stars/CoderAS-ru/hass-neatsvor?style=popout&logo=github&logoColor=white)](https://github.com/CoderAS-ru/hass-neatsvor/stargazers)
[![GitHub last commit](https://img.shields.io/github/last-commit/CoderAS-ru/hass-neatsvor?style=popout&logo=github&logoColor=white)](https://github.com/CoderAS-ru/hass-neatsvor/commits/main)

Integration for controlling Neatsvor vacuums (and other devices on the [BlackVision](https://www.blackvision.net/) platform, controlled via the [Libos Home](https://play.google.com/store/apps/details?id=com.blackvision.libos2), [Neatsvor Home](https://play.google.com/store/apps/details?id=com.haibaina.neatsvor) and [Joy Life](https://play.google.com/store/apps/details?id=com.blackvision.joylife) apps) in Home Assistant.

<pre>
<img height="500" alt="image 1" src="https://github.com/user-attachments/assets/e140a6bf-8a7f-464d-b152-31dbb924f707" /> <img height="500" alt="image 2" src="https://github.com/user-attachments/assets/2f5d08e0-b3f0-441c-af36-a7f77d1ba803" /> <img height="500" alt="image 3" src="https://github.com/user-attachments/assets/29dae81d-5729-442c-b1e7-98fdd2d992c9" /> <img height="500" alt="image 4" src="https://github.com/user-attachments/assets/33639712-75e9-4605-9ac5-c203d22722e4" /> <img height="500" alt="image 5" src="https://github.com/user-attachments/assets/b232ab60-a8a9-4c75-87fd-507465f21ae0" />
</pre>

## Features

- 🎮 **Full control**: start/pause/stop cleaning, return to dock
- 🗺️ **Live map**: room map display with the robot position
- 📍 **Zone cleaning**: select a zone on the map for cleaning (requires [lovelace-xiaomi-vacuum-map-card](https://github.com/PiotrMachowski/lovelace-xiaomi-vacuum-map-card))
- 🧹 **Room cleaning**: ability to clean individual rooms
- 💧 **Water level control** (for models with a mopping mode)
- 💨 **Suction power control**
- 📊 **Sensors**: status, battery level, cleaning time/area
- 🔄 **Consumables**: filter and brush wear display
- 📸 **Cleaning history**: saving maps of previous cleanings
- 🛡️ **Connection WatchDog**: automatic recovery after MQTT failures
- 🕒 **Auto History**: the latest cleaning map is loaded and selected automatically
- ☁️ **Cloud maps**: loading and using saved maps
- 🌐 **Localization**: English and Russian

### Yandex Smart Home (Alice)
- 📱 **Voice control**: control and monitoring from the Yandex Smart Home app (requires [yandex_smart_home](https://github.com/dext0r/yandex_smart_home))
- 🔋 **Battery level**: battery level display in the Alice app
- 📊 **Sensors in the app**: digital sensor values available in the Yandex Smart Home app

## Installation

### Via Marketplace (ex-HACS)

1. Find and install the "Neatsvor" integration in Marketplace (ex-HACS) (default repository).
2. Restart Home Assistant.

### Via Marketplace (ex-HACS) — custom repository

If the integration is not shown in your Marketplace (ex-HACS) list, you can add it manually:

1. Add this repository to HACS as a custom repository.
2. Install the Neatsvor integration.
3. Restart Home Assistant.

### Manual installation

1. Copy the `custom_components/neatsvor` folder to `config/custom_components/`
2. Restart Home Assistant

## Configuration

### Adding the integration via UI

1. Go to **Settings → Devices & services**
2. Click **"+ Add integration"**
3. Find **"Neatsvor"** in the list
4. Select the **application** the vacuum is registered in:
   - **Libos Home** — for BlackVision devices (default)
   - **Neatsvor Home** — for official Neatsvor vacuums
   - **Joy Life** — for devices controlled via JoyLife
5. Enter the phone **country/region code** used for the account in the app (both "+7" and "7" formats are accepted)
6. Enter the **email and password** of the account in the selected app
7. Finish the setup

### Account requirements

- If needed, create an account in the selected app and bind the device
- **Important rule**: "one account — one connection"
- To control from several devices, use the "Share device" function in the app

### Switching between apps

If you have devices in different apps, you can:

1. Go to **Settings → Devices & services → Neatsvor → Configure**
2. Change the **"Application"** parameter to the needed one
3. The integration will automatically reload with the new settings

> **Note**: Using several apps at the same time requires separate integration instances.

## ⚠️ !!! Important update for v2.1.0 and above !!!

In v2.1.0 the integration architecture was fully reworked to support multiple devices. This changed the **`entity_id` format of ALL entities**.

**New format:** `sensor.neatsvor_<device_id>_status` (instead of `sensor.s700_status`).

**What this means for you:**

1. **After the update** your old entities (e.g. `sensor.s700_status`) **may become unavailable**.
2. **Important:** If you have **only one device**, the integration may keep the simplified format (`s700_*`) for backward compatibility. This is normal — you can keep using the old IDs.
3. **When you need to switch to the new format:**
   - You have multiple devices
   - You are installing the integration from scratch
   - You want to unify IDs for all entities
4. **How to switch to the new format:**
   - Delete the integration (Settings → Devices & services → Neatsvor → Delete)
   - Delete all old `s700_*` entities
   - Restart Home Assistant
   - Add the integration again
5. **If you use several devices**, each one gets its own unique `<device_id>`, allowing the integration to distinguish them.

**Recommendation:** If you have one device and everything works — you may change nothing. If you plan to add a second one — better switch to the new format right away.

## Usage

### Zone cleaning

To use zone cleaning you need to install [lovelace-xiaomi-vacuum-map-card](https://github.com/PiotrMachowski/lovelace-xiaomi-vacuum-map-card):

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

1. Go to **Settings → Automations & scenes → Scripts**
2. Click **"Create script" → "Create new script" → "Add action"**
3. Type **'neatsvor'** in the search field
4. Select the action **'Neatsvor: Clean room with preset'**
5. Specify:
   - **Targets → Add target**: Select your robot vacuum
   - In the **Room name** field: Enter the room name
   **💡 Important**: The room name must **exactly match the room name on the robot's map (case matters!)**.
   - The **'Use Preset'** switch **must be enabled!**
6. Click 'Save'.
7. Enter the script name:
   - **Name**: `Kitchen cleaning`
8. Optionally, add a description, an area, a label:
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
After creating the scenario, it must be exported to the Yandex Smart Home. Via the interface of the [yandex_smart_home](https://github.com/dext0r/yandex_smart_home) integration or in YAML:
```yaml
yandex_smart_home:
  filter:
    include_entities:
      - script.kitchen_cleaning
      - script.living_room_cleaning # Create the script similarly to the example
      - script.bedroom_cleaning     # Create the script similarly to the example
```
After that, devices/scripts controllable by voice will appear in the "Alice" app:

   - _"Alice, start cleaning in the kitchen"_
   - _"Alice, stop cleaning in the living room"_

When scripts are bound to areas, they are automatically added to the areas of the Yandex Smart Home

ℹ️ The "stop" command also works — the script simply runs, since it has no on/off state.

## Services

| Service | Description |
|---------|-------------|
| `neatsvor.vacuum_clean_zone` | Start zone cleaning |
| `neatsvor.clean_room_with_preset` | Clean a room using saved presets |
| `neatsvor.set_reference_map` | Set the current map as the reference one |
| `neatsvor.restore_reference_map` | Restore room configuration from the reference map |
| `neatsvor.compare_with_reference` | Compare the current map with the reference one |
| `neatsvor.request_all_data` | Request all data (like the official app) |
| `neatsvor.request_map` | Request the current map |
| `neatsvor.build_map` | Fast map build without cleaning |
| `neatsvor.empty_dust` | Force empty the dust container |
| `neatsvor.use_cloud_map` | Use a specific cloud map as the current one |
| `neatsvor.use_selected_cloud_map` | Use the selected cloud map as the current one |
| `neatsvor.force_update_maps` | Force refresh all map sensors |
| `neatsvor.save_select_states` | Save current states of select entities |
| `neatsvor.restore_select_states` | Restore saved select states |

## Example automation: Status notifications

This example automation sends you notifications about the vacuum status, including the map when an error occurs. Both persistent notifications in the Home Assistant UI and push notifications to a mobile device are supported.

### Features

- 🔔 **Start/pause/return notifications** — get notified about the cleaning start, pause and return to dock.
- ✅ **Cleaning report** — a report with the time, area, battery level and a link to the map.
- ⚠️ **Error alerts** — a critical notification with the map of the place where the robot stopped.
- 🔋 **Charging status** — a notification about a full charge.

### How to use

1. Copy the automation code via the link below.
2. Replace the placeholder variables with your own entity names and personal data.
3. Paste the automation into the `automations.yaml` file or create it via the Home Assistant UI.

[📄 Download the sample automation](SAMPLE_automation_neatsvor_status.yaml)

### Required entities

Make sure you have the following sensors from the Neatsvor integration:

- `sensor.neatsvor_<device_id>_status` — current vacuum status.
- `sensor.neatsvor_<device_id>_clean_history` — cleaning history records.
- `sensor.neatsvor_<device_id>_map_data` — map data with the `map_path` attribute.
- `sensor.neatsvor_<device_id>_current_clean_time` — current cleaning time.
- `sensor.neatsvor_<device_id>_current_clean_area` — current cleaning area.
- `sensor.neatsvor_<device_id>_battery` — battery level.

### Configuration

You can easily configure the automation by changing the variables at the beginning of the script:

```yaml
variables:
  # ========== PERSONAL DATA (REPLACE WITH YOURS) ==========
  external_url: "https://YOUR-DOMAIN.duckdns.org:8123"     # URL of your Home Assistant
  mobile_notify_service: "notify.mobile_app_YOUR_DEVICE"   # Your notification service
  
  # ========== ENTITY NAMES (REPLACE WITH YOURS) ==========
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
  - Other devices of the BlackVision platform (being tested)

### JoyLife
  - Devices running JoyLife (being tested)

## Troubleshooting

### Authentication error
- Check the email and password
- Make sure the correct region (RU/CN/DE) is selected
- Make sure the correct application is selected

### Map is not displayed
- Make sure the robot has completed at least one cleaning
- Check the MQTT connection in the logs
- Try calling the `neatsvor.request_map` service

### Zone cleaning does not work
- Make sure xiaomi-vacuum-map-card is installed
- Check that the map is displayed correctly
- Make sure the robot is not on the dock

### MQTT issues
- Check that outgoing connections to port 8011 are allowed in your network
- Make sure your firewall does not block connections to the BlackVision MQTT servers

### Logs
Logs are available in **Settings → System → Logs** → select `custom_components.neatsvor`

## Known limitations
- Zone cleaning coordinates are automatically corrected for the map origin offset
- Map editing (splitting/merging rooms) is not implemented
- Using several apps at the same time requires separate integration instances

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

The integration uses **reverse engineering** of the official mobile application to fully understand the data exchange protocol with the devices.

**Key implementation features:**

- 🔍 **Dynamic DP schema** — the integration receives the actual Data Point schema for the specific vacuum model directly from the cloud
- 📡 **Native MQTT protocol** — direct interaction with the device via an MQTT broker, same as the official app
- 🗺️ **Full map support** — decoding of the proprietary map format
- 🔄 **Up-to-date** — when new models or features are added to the app, the integration automatically supports them (if they use existing DPs)

### Why it matters

Thanks to receiving the DP schema from the cloud, the integration:
- Supports all vacuum models without the need for updates
- Automatically gains new device capabilities
- Correctly displays all sensors and settings of the exact model in use

### Legal information

The integration is created for educational purposes and for the Home Assistant community. The developer is not affiliated with BlackVision or Neatsvor. All trademarks belong to their rightful owners.

**Note**: The integration does not modify device firmware, does not bypass protection systems and does not violate the terms of use of the official apps.

## License
MIT License — free to use, modify and distribute
