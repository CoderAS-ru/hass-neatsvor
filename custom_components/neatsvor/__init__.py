"""Neatsvor integration for Home Assistant."""

import logging
import asyncio
import voluptuous as vol
from homeassistant.helpers import config_validation as cv
from typing import Optional, Union, List
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.helpers import entity_registry as er

from pathlib import Path
from datetime import datetime

from .const import (
    DOMAIN, 
    PLATFORMS, 
    COUNTRIES, 
    DEFAULT_COUNTRY,
    DEFAULT_PHONE_CODE,
    CONF_PHONE_CODE,
    APP_CONFIGS, 
    DEFAULT_APP,
    MQTT_PORT,
    MQTT_USERNAME,
    MQTT_PASSWORD,
    DEFAULT_TIMEOUT,
    DEFAULT_COMMAND_DELAY,
    DEFAULT_RETRY_COUNT
)
from .coordinator import NeatsvorCoordinator
from .data_center_manager import get_data_center_manager
from .liboshome.config import NeatsvorConfig, RestConfig, MQTTConfig, Credentials, DeviceConfig
from .liboshome.device.vacuum import NeatsvorVacuum

LEGACY_CLOUD_MAP_IMAGE_UID = "neatsvor_cloud_map_image"
_LOGGER = logging.getLogger(__name__)
_SERVICE_STATE_KEY = f"{DOMAIN}_service_state"
_SERVICE_KEYS = frozenset({
    "services_registered", "stop_handler_registered",
    "service_names", "_entity_id_cache",
})

_SERVICE_SCHEMA_ENTITY = vol.Schema(
    {vol.Optional("entity_id"): vol.All(cv.ensure_list, [cv.string])},
    extra=vol.ALLOW_EXTRA,
)
_SERVICE_SCHEMA_ROOM_PRESET = vol.Schema(
    {
        vol.Required("room"): cv.string,
        vol.Optional("use_preset", default=True): cv.boolean,
        vol.Optional("entity_id"): vol.All(cv.ensure_list, [cv.string]),
    },
    extra=vol.ALLOW_EXTRA,
)
_SERVICE_SCHEMA_ZONE = vol.Schema(
    {
        vol.Required("entity_id"): vol.All(cv.ensure_list, [cv.string]),
        vol.Optional("zones", default=[]): vol.All(cv.ensure_list, [list]),
        vol.Optional("zone", default=[]): vol.All(cv.ensure_list, [list]),
    },
    extra=vol.ALLOW_EXTRA,
)
_SERVICE_SCHEMA_USE_CLOUD_MAP = vol.Schema(
    {
        vol.Optional("map_id"): vol.Any(int, cv.string),
        vol.Optional("map_url"): cv.string,
        vol.Optional("map_md5"): cv.string,
        vol.Optional("entity_id"): vol.All(cv.ensure_list, [cv.string]),
    },
    extra=vol.ALLOW_EXTRA,
)

def _service_state(hass: HomeAssistant) -> dict:
    """Служебное состояние интеграции (флаги сервисов, кэш entity_id)."""
    if _SERVICE_STATE_KEY not in hass.data:
        hass.data[_SERVICE_STATE_KEY] = {}
    return hass.data[_SERVICE_STATE_KEY]


def _entry_data_items(hass: HomeAssistant):
    """Итератор по (entry_id, entry_data) — только реальные entries."""
    domain_data = hass.data.get(DOMAIN, {})
    return ((k, v) for k, v in domain_data.items() if k not in _SERVICE_KEYS)


def _normalize_entity_ids(entity_id: Union[str, List[str], None]) -> List[str]:
    """Normalize entity_id to list of strings."""
    if entity_id is None:
        return []
    if isinstance(entity_id, str):
        return [entity_id]
    if isinstance(entity_id, list):
        return entity_id
    return []


async def _migrate_old_config(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Migrate old configuration (with region) to new format (with phone_code)."""
    if CONF_PHONE_CODE in entry.data:
        return False
    
    if "region" not in entry.data:
        return False
    
    old_region = entry.data.get("region")
    region_to_phone = {
        "ru": "7",
        "cn": "86",
        "de": "49",
        "us": "1",
        "sg": "65",
    }
    
    phone_code = region_to_phone.get(old_region, DEFAULT_PHONE_CODE)
    manager = get_data_center_manager(hass)
    data_center = await hass.async_add_executor_job(
        manager.get_data_center_by_phone_code, phone_code, hass.config.language
    )
    
    new_data = dict(entry.data)
    new_data[CONF_PHONE_CODE] = phone_code
    
    if data_center:
        new_data["rest_url"] = data_center["rest_url"]
        new_data["mqtt_host"] = data_center["mqtt_host"]
        new_data["mqtt_port"] = data_center.get("mqtt_port", MQTT_PORT)
        new_data["country_code"] = data_center.get("country_code", "")
        new_data["country_name"] = data_center.get("country_name", "")
    else:
        country_data = COUNTRIES.get(old_region, COUNTRIES[DEFAULT_COUNTRY])
        new_data["rest_url"] = country_data["rest_url"]
        new_data["mqtt_host"] = country_data["mqtt_host"]
        new_data["mqtt_port"] = MQTT_PORT
    
    new_data.pop("region", None)
    hass.config_entries.async_update_entry(entry, data=new_data)
    _LOGGER.info("Migrated configuration from region '%s' to phone_code '%s'", old_region, phone_code)
    return True


async def _async_migrate_cloud_map_image_uid(
    hass: HomeAssistant, entry: ConfigEntry, device_id: int
) -> None:
    """миграция unique_id облачной картинки на device-scoped.

    Вызывается ПОСЛЕ первого refresh (device_id известен) и ДО
    async_forward_entry_setups — тогда платформа image подхватит
    переименованную запись реестра, и сущность не пересоздастся.
    """
    old_uid = LEGACY_CLOUD_MAP_IMAGE_UID
    new_uid = f"neatsvor_{device_id}_cloud_map_image"

    registry = er.async_get(hass)
    matches = [
        e for e in registry.entities.values()
        if e.platform == DOMAIN and e.config_entry_id == entry.entry_id
        and e.unique_id == old_uid
    ]

    if not matches:
        # 0 сущностей — уже мигрировано или первая установка: no-op
        _LOGGER.debug(
            "unique_id migration: no legacy cloud map image found, nothing to do"
        )
        return

    if len(matches) > 1:
        # >1 — не трогаем, ждём ручного разбора
        _LOGGER.warning(
            "unique_id migration: found %d entities with legacy unique_id "
            "'%s' (%s). Not migrating automatically — remove duplicates "
            "manually in the registry.",
            len(matches), old_uid,
            ", ".join(e.entity_id for e in matches),
        )
        return

    registry.async_update_entity(matches[0].entity_id, new_unique_id=new_uid)
    _LOGGER.info(
        "unique_id migration: %s -> %s (entity preserved)",
        matches[0].entity_id, new_uid,
    )

    
async def _build_config(hass: HomeAssistant, entry: ConfigEntry) -> NeatsvorConfig:
    """Build NeatsvorConfig from entry data."""
    phone_code = entry.data.get(CONF_PHONE_CODE, DEFAULT_PHONE_CODE)
    app_type = entry.data.get("app_type", DEFAULT_APP)
    
    rest_url = entry.data.get("rest_url")
    mqtt_host = entry.data.get("mqtt_host")
    mqtt_port = entry.data.get("mqtt_port", MQTT_PORT)
    
    if not rest_url or not mqtt_host:
        manager = get_data_center_manager(hass)
        data_center = await hass.async_add_executor_job(
            manager.get_data_center_by_phone_code, phone_code, hass.config.language
        )
        if data_center:
            rest_url = data_center["rest_url"]
            mqtt_host = data_center["mqtt_host"]
            mqtt_port = data_center.get("mqtt_port", MQTT_PORT)
        else:
            country_map = {"7": "ru", "86": "cn", "49": "de", "1": "us", "65": "sg"}
            region = country_map.get(phone_code, DEFAULT_COUNTRY)
            country_data = COUNTRIES.get(region, COUNTRIES[DEFAULT_COUNTRY])
            rest_url = country_data["rest_url"]
            mqtt_host = country_data["mqtt_host"]
            mqtt_port = MQTT_PORT
    
    app_config = APP_CONFIGS.get(app_type, APP_CONFIGS[DEFAULT_APP])
    
    rest_config = RestConfig(
        base_url=rest_url,
        app_key=app_config["app_key"],
        app_secret=app_config["app_secret"],
        package_name=app_config["package_name"],
        source=app_config["source"],
        reg_id="",
        country=entry.data.get("country_code", "unknown"),
        user_agent="okhttp/4.9.1"
    )

    mqtt_config = MQTTConfig(
        host=mqtt_host,
        port=mqtt_port,
        username=MQTT_USERNAME,
        password=MQTT_PASSWORD
    )

    credentials = Credentials(
        email=entry.data["email"],
        password=entry.data["password"]
    )

    device_config = DeviceConfig(
        default_timeout=DEFAULT_TIMEOUT,
        command_delay=DEFAULT_COMMAND_DELAY,
        retry_count=DEFAULT_RETRY_COUNT
    )

    return NeatsvorConfig(
        rest=rest_config,
        mqtt=mqtt_config,
        credentials=credentials,
        device=device_config
    )


def _get_entry_id_from_entity_id(hass: HomeAssistant, entity_id: str) -> Optional[str]:
    """Find entry_id by entity_id."""
    if not entity_id:
        return None

    svc = _service_state(hass)

    # Проверяем кэш
    cache = svc.get('_entity_id_cache', {})
    if entity_id in cache:
        return cache[entity_id]

    registry = er.async_get(hass)

    entity_entry = registry.async_get(entity_id)
    if entity_entry:
        config_entry_id = entity_entry.config_entry_id
        if config_entry_id and config_entry_id in hass.data.get(DOMAIN, {}):
            entry_data = hass.data[DOMAIN].get(config_entry_id)
            if entry_data and 'coordinator' in entry_data:
                cache[entity_id] = config_entry_id
                svc['_entity_id_cache'] = cache
                _LOGGER.debug("Found entry_id %s for entity_id %s via registry", config_entry_id, entity_id)
                return config_entry_id

    # Если только один entry — используем его
    entries = [k for k, _ in _entry_data_items(hass)]
    if len(entries) == 1:
        _LOGGER.info("Only one entry found, using it as fallback: %s", entries[0])
        cache[entity_id] = entries[0]
        svc['_entity_id_cache'] = cache
        return entries[0]

    _LOGGER.warning("No entry found for entity_id: %s", entity_id)
    return None


async def _get_coordinator_by_entity_ids(hass: HomeAssistant, entity_ids: List[str]) -> List[NeatsvorCoordinator]:
    """Get coordinators by entity_ids."""
    coordinators = []
    for entity_id in entity_ids:
        entry_id = _get_entry_id_from_entity_id(hass, entity_id)
        if entry_id:
            entry_data = hass.data[DOMAIN].get(entry_id)
            if entry_data:
                coordinator = entry_data.get('coordinator')
                if coordinator and coordinator not in coordinators:
                    coordinators.append(coordinator)
    return coordinators


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Neatsvor from a config entry."""
    
    await _migrate_old_config(hass, entry)

    if entry.entry_id in hass.data.get(DOMAIN, {}):
        _LOGGER.warning("Entry %s already initialized, skipping", entry.entry_id)
        return True

    hass.data.setdefault(DOMAIN, {})
    _service_state(hass)

    config = await _build_config(hass, entry)
    app_type = entry.data.get("app_type", DEFAULT_APP)
    vacuum = NeatsvorVacuum(config, app_type=app_type)

    coordinator = NeatsvorCoordinator(hass, vacuum)
    vacuum.coordinator = coordinator

    from .select_storage import NeatsvorSelectStorage

    coordinator.select_storage = NeatsvorSelectStorage(hass, entry.entry_id)

    old_storage_path = hass.config.path(f"custom_components/neatsvor/select_states_{entry.entry_id}.json")
    await coordinator.select_storage.async_migrate_from_file(Path(old_storage_path))
    await coordinator.select_storage.async_ensure_loaded()

    # entry_data в hass.data попадает ТОЛЬКО после успешного
    # refresh. При неудаче — полный cleanup и re-raise (HA сам сделает retry).
    try:
        await coordinator.async_config_entry_first_refresh()
    except Exception:
        try:
            await vacuum.disconnect()
        except Exception as cleanup_err:
            _LOGGER.debug("Setup failed, disconnect cleanup error: %s", cleanup_err)
        raise

    # миграция unique_id cloud map image — ДО регистрации entry_data
    # и форварда платформ (сущность не пересоздаётся)
    device_id = getattr(coordinator, "device_id", None)
    if device_id:
        await _async_migrate_cloud_map_image_uid(hass, entry, device_id)
    else:
        _LOGGER.warning("unique_id migration skipped: device_id unknown after first refresh")

    entry_data = {
        'coordinator': coordinator,
        'vacuum': vacuum,
        'config': config,
    }
    hass.data[DOMAIN][entry.entry_id] = entry_data

    # === WatchDog: стартуем ПОСЛЕ регистрации entry_data — он читает
    # hass.data[DOMAIN][entry.entry_id]['coordinator'] при реинициализации ===
    watchdog_task = asyncio.create_task(
        _watchdog_loop(hass, entry, vacuum),
        name=f"neatsvor_watchdog_{entry.entry_id}",
    )
    entry_data['watchdog_task'] = watchdog_task
    _LOGGER.info("WatchDog started for entry %s", entry.entry_id)
    # === /WatchDog ===

    _LOGGER.info("Registering platforms: %s", PLATFORMS)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    svc = _service_state(hass)
    if not svc.get('services_registered'):
        svc['service_names'] = await _async_register_services(hass)
        svc['services_registered'] = True

    if not svc.get('stop_handler_registered'):
        hass.bus.async_listen_once("homeassistant_stop",
            lambda event: hass.async_create_task(_async_close_all_vacuums(hass)))
        svc['stop_handler_registered'] = True

    _LOGGER.info("Neatsvor integration initialized for entry %s", entry.entry_id)
    return True


async def _async_register_services(hass: HomeAssistant) -> List[str]:
    """Register integration services from a single registry (шаг 7б)."""

    async def _resolve_coordinators(entity_ids, prefer='vacuum'):
        """Координаторы по entity_id; без него — все entries с атрибутом prefer."""
        if entity_ids:
            return await _get_coordinator_by_entity_ids(hass, entity_ids)
        return [
            ed['coordinator']
            for _, ed in _entry_data_items(hass)
            if ed.get('coordinator')
            and (prefer is None or hasattr(ed['coordinator'], prefer))
        ]

    def _vacuum_handler(method_name: str):
        """Фабрика простых сервисов: один метод vacuum + refresh."""
        async def handler(call: ServiceCall) -> None:
            entity_ids = _normalize_entity_ids(call.data.get("entity_id"))
            _LOGGER.info("Service call: %s for %s", method_name, entity_ids)
            for coordinator in await _resolve_coordinators(entity_ids):
                vacuum = getattr(coordinator, 'vacuum', None)
                if vacuum:
                    await getattr(vacuum, method_name)()
                    await coordinator.async_request_refresh()
        return handler

    async def async_clean_room_with_preset(call: ServiceCall) -> None:
        """Clean a room with its saved preset."""
        room_name = call.data.get("room")
        use_preset = call.data.get("use_preset", True)
        entity_ids = _normalize_entity_ids(call.data.get("entity_id"))
        _LOGGER.info("Service call: clean_room_with_preset: %s for %s",
                     room_name, entity_ids)

        coordinators = await _resolve_coordinators(entity_ids)
        if not coordinators:
            _LOGGER.error("No coordinator found for clean_room_with_preset")
            return

        for coordinator in coordinators:
            vacuum = getattr(coordinator, 'vacuum', None)
            if not vacuum:
                continue
            rooms = await vacuum.get_available_rooms()
            room_map = {r['name']: r['id'] for r in rooms}
            if room_name in room_map:
                method = (vacuum.start_room_clean_with_preset if use_preset
                          else vacuum.start_room_clean)
                await method([room_map[room_name]])
                await coordinator.async_request_refresh()
                _LOGGER.info("Room cleaning started for: %s", room_name)
            else:
                _LOGGER.error("Room '%s' not found", room_name)

    async def async_use_cloud_map(call: ServiceCall) -> None:
        """Use a specific cloud map as the current map."""
        map_id = call.data.get("map_id")
        map_url = call.data.get("map_url")
        map_md5 = call.data.get("map_md5")
        entity_ids = _normalize_entity_ids(call.data.get("entity_id"))
        _LOGGER.info("Service call: use_cloud_map (map_id=%s) for %s",
                     map_id, entity_ids)

        for coordinator in await _resolve_coordinators(entity_ids):
            vacuum = getattr(coordinator, 'vacuum', None)
            if vacuum:
                await vacuum.use_cloud_map(map_id, map_url, map_md5)
                await coordinator.async_request_refresh()

    async def async_use_selected_cloud_map(call: ServiceCall) -> None:
        """Use the selected cloud map as the current map."""
        entity_ids = _normalize_entity_ids(call.data.get("entity_id"))
        _LOGGER.info("Service call: use_selected_cloud_map for %s", entity_ids)

        for coordinator in await _resolve_coordinators(
                entity_ids, prefer='cloud_maps_sensor'):
            await coordinator.cloud_maps_sensor.use_selected_cloud_map()

    async def async_vacuum_zone_clean(call: ServiceCall) -> None:
        """Zone cleaning service for xiaomi-vacuum-map-card compatibility."""
        entity_ids = _normalize_entity_ids(call.data.get("entity_id"))
        zones = call.data.get("zones") or call.data.get("zone") or []
        _LOGGER.info("Service call: vacuum_clean_zone for %s, zones: %s",
                     entity_ids, zones)

        if not entity_ids:
            _LOGGER.error("No entity_id provided")
            return
        coordinators = await _resolve_coordinators(entity_ids)
        if not coordinators:
            _LOGGER.error("Coordinator not found for entity_ids: %s", entity_ids)
            return

        for coordinator in coordinators:
            vacuum = getattr(coordinator, 'vacuum', None)
            if not vacuum:
                _LOGGER.error("Vacuum not available for coordinator")
                continue
            for zone in zones:
                if len(zone) == 4:
                    x1, y1, x2, y2 = zone
                    repeats = 1
                elif len(zone) == 5:
                    x1, y1, x2, y2, repeats = zone
                else:
                    _LOGGER.error("Invalid zone format: %s", zone)
                    continue
                _LOGGER.info("Zone: (%s,%s)-(%s,%s) x%s",
                             x1, y1, x2, y2, repeats)
                await vacuum.zone_clean(x1, y1, x2, y2, repeats)
            await coordinator.async_request_refresh()
            _LOGGER.info("Zone clean commands sent")

    async def async_restore_reference_map(call: ServiceCall) -> None:
        """Restore room configuration from the reference map."""
        entity_ids = _normalize_entity_ids(call.data.get("entity_id"))
        _LOGGER.info("Service call: restore_reference_map for %s", entity_ids)

        coordinators = await _resolve_coordinators(
            entity_ids, prefer='cloud_maps_sensor')
        if not coordinators:
            _LOGGER.error("No cloud_maps_sensor found")
            return

        for coordinator in coordinators:
            sensor = coordinator.cloud_maps_sensor
            reference_id = getattr(sensor, '_reference_map_id', None)
            if not reference_id:
                _LOGGER.warning("No reference map set")
                hass.bus.async_fire("persistent_notification", {
                    "message": "No reference map has been set. "
                               "Please set a reference map first.",
                    "title": "Neatsvor Cloud Maps",
                })
                return

            reference_map = sensor.get_map_by_id(reference_id)
            if not reference_map:
                _LOGGER.error("Reference map %s not found", reference_id)
                continue

            _LOGGER.info("Restoring from reference map: %s",
                         reference_map.get('name'))
            vacuum = getattr(coordinator, 'vacuum', None)
            if vacuum:
                try:
                    await vacuum.restore_reference_map(
                        reference_id,
                        reference_map.get('dev_map_url', ''),
                        reference_map.get('dev_map_md5', ''),
                    )
                    _LOGGER.info("Reference map restore command sent")
                except Exception as e:
                    _LOGGER.error("Error restoring reference map: %s", e)

    async def async_compare_with_reference(call: ServiceCall) -> None:
        """Compare the current map with the reference map."""
        entity_ids = _normalize_entity_ids(call.data.get("entity_id"))
        _LOGGER.info("Service call: compare_with_reference for %s", entity_ids)

        coordinators = await _resolve_coordinators(
            entity_ids, prefer='cloud_maps_sensor')
        if not coordinators:
            _LOGGER.error("No cloud_maps_sensor found")
            return

        for coordinator in coordinators:
            sensor = coordinator.cloud_maps_sensor
            reference_id = getattr(sensor, '_reference_map_id', None)
            selected_id = sensor.selected_map_id

            if not reference_id:
                hass.bus.async_fire("persistent_notification", {
                    "message": "No reference map has been set.",
                    "title": "Neatsvor Cloud Maps",
                })
                return
            if not selected_id:
                hass.bus.async_fire("persistent_notification", {
                    "message": "Please select a map to compare.",
                    "title": "Neatsvor Cloud Maps",
                })
                return

            reference_map = sensor.get_map_by_id(reference_id)
            selected_map = sensor.get_map_by_id(selected_id)
            if not reference_map or not selected_map:
                _LOGGER.error("Maps not found")
                continue

            diff = []
            if reference_map.get('room_count') != selected_map.get('room_count'):
                diff.append("Rooms: %s vs %s" % (
                    reference_map.get('room_count'),
                    selected_map.get('room_count')))
            if abs(reference_map.get('area', 0)
                   - selected_map.get('area', 0)) > 1:
                diff.append("Area: %sm² vs %sm²" % (
                    reference_map.get('area'), selected_map.get('area')))

            msg = ("Comparing '%s' with reference '%s'\n" % (
                selected_map.get('name'), reference_map.get('name')))
            msg += ("Differences found:\n" + "\n".join(diff) if diff
                    else "Maps are identical!")
            hass.bus.async_fire("persistent_notification", {
                "message": msg,
                "title": "Neatsvor Cloud Maps",
            })

    async def async_force_update_maps(call: ServiceCall) -> None:
        """Force update all map-related sensors."""
        entity_ids = _normalize_entity_ids(call.data.get("entity_id"))
        _LOGGER.info("Service call: force_update_maps for %s", entity_ids)

        for coordinator in await _resolve_coordinators(entity_ids, prefer=None):
            # Сброс кэша облачных запросов ПЕРЕД обновлением сенсоров —
            # иначе они прочитают устаревшие данные из кэша.
            rest = getattr(getattr(coordinator, 'vacuum', None), 'rest', None)
            if rest is not None and hasattr(rest, "invalidate"):
                rest.invalidate()
                _LOGGER.info("force_update_maps: request cache invalidated")

            if hasattr(coordinator, 'cloud_maps_sensor'):
                await coordinator.cloud_maps_sensor.async_force_update()
            if hasattr(coordinator, 'cloud_map_presets'):
                await coordinator.cloud_map_presets.async_update()
            if hasattr(coordinator, 'preset_comparison'):
                await coordinator.preset_comparison.async_update()
            if hasattr(coordinator, 'room_list'):
                await coordinator.room_list.async_update()

    async def async_save_select_states(call: ServiceCall) -> None:
        """Save current select states to persistent storage."""
        entity_ids = _normalize_entity_ids(call.data.get("entity_id"))
        _LOGGER.info("Service call: save_select_states for %s", entity_ids)

        saved = 0
        for coordinator in await _resolve_coordinators(
                entity_ids, prefer='select_storage'):
            try:
                await coordinator.select_storage.async_save()
                saved += 1
            except Exception as e:
                _LOGGER.error("Error saving select states: %s", e)
        _LOGGER.info("Saved select states for %d coordinator(s)", saved)

    async def async_restore_select_states(call: ServiceCall) -> None:
        """Restore select states from persistent storage."""
        entity_ids = _normalize_entity_ids(call.data.get("entity_id"))
        _LOGGER.info("Service call: restore_select_states for %s", entity_ids)

        restored = 0
        for coordinator in await _resolve_coordinators(
                entity_ids, prefer='select_storage'):
            try:
                await coordinator.select_storage.async_ensure_loaded()
                restored += 1
            except Exception as e:
                _LOGGER.error("Error restoring select states: %s", e)
        _LOGGER.info("Restored select states for %d coordinator(s)", restored)

    SERVICE_REGISTRY = {
        "request_all_data": (_vacuum_handler("request_all_data"),
                             _SERVICE_SCHEMA_ENTITY),
        "request_map": (_vacuum_handler("request_map"),
                        _SERVICE_SCHEMA_ENTITY),
        "build_map": (_vacuum_handler("build_map"),
                      _SERVICE_SCHEMA_ENTITY),
        "empty_dust": (_vacuum_handler("empty_dust"),
                       _SERVICE_SCHEMA_ENTITY),
        "set_reference_map": (_vacuum_handler("save_reference_map"),
                              _SERVICE_SCHEMA_ENTITY),
        "clean_room_with_preset": (async_clean_room_with_preset,
                                   _SERVICE_SCHEMA_ROOM_PRESET),
        "vacuum_clean_zone": (async_vacuum_zone_clean,
                              _SERVICE_SCHEMA_ZONE),
        "use_cloud_map": (async_use_cloud_map,
                          _SERVICE_SCHEMA_USE_CLOUD_MAP),
        "use_selected_cloud_map": (async_use_selected_cloud_map,
                                   _SERVICE_SCHEMA_ENTITY),
        "restore_reference_map": (async_restore_reference_map,
                                  _SERVICE_SCHEMA_ENTITY),
        "compare_with_reference": (async_compare_with_reference,
                                   _SERVICE_SCHEMA_ENTITY),
        "force_update_maps": (async_force_update_maps,
                              _SERVICE_SCHEMA_ENTITY),
        "save_select_states": (async_save_select_states,
                               _SERVICE_SCHEMA_ENTITY),
        "restore_select_states": (async_restore_select_states,
                                  _SERVICE_SCHEMA_ENTITY),
    }

    for name, (handler, schema) in SERVICE_REGISTRY.items():
        hass.services.async_register(DOMAIN, name, handler, schema=schema)

    _LOGGER.info("All services registered: %d (%s)",
                 len(SERVICE_REGISTRY), ", ".join(SERVICE_REGISTRY))
    return list(SERVICE_REGISTRY)

async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)

    if unload_ok and entry.entry_id in hass.data.get(DOMAIN, {}):
        entry_data = hass.data[DOMAIN][entry.entry_id]
        
        # === WatchDog: остановка ПЕРЕД disconnect ===
        watchdog_task = entry_data.get('watchdog_task')
        if watchdog_task and not watchdog_task.done():
            watchdog_task.cancel()
            try:
                await watchdog_task
            except asyncio.CancelledError:
                pass
            _LOGGER.info("WatchDog stopped for entry %s", entry.entry_id)
        # === /WatchDog ===
        
        if 'vacuum' in entry_data:
            try:
                await entry_data['vacuum'].disconnect()
                _LOGGER.info("Vacuum disconnected for entry %s", entry.entry_id)
            except Exception as e:
                _LOGGER.error("Error disconnecting vacuum: %s", e)
        
        hass.data[DOMAIN].pop(entry.entry_id)
        _LOGGER.info("Entry %s unloaded", entry.entry_id)

    entries = [k for k, _ in _entry_data_items(hass)]
    if not entries:
        svc = _service_state(hass)
        svc['services_registered'] = False
        for service_name in svc.get('service_names', []):

            if hass.services.has_service(DOMAIN, service_name):
                hass.services.async_remove(DOMAIN, service_name)
        _LOGGER.info("All entries unloaded, services removed")

    return unload_ok


async def _async_close_all_vacuums(hass):
    """Close all vacuum instances when HA stops."""
    _LOGGER.info("Closing all Neatsvor vacuum instances")
    for entry_id, entry_data in _entry_data_items(hass):
        if 'vacuum' in entry_data:
            try:
                await entry_data['vacuum'].disconnect()
                _LOGGER.info("Vacuum closed for entry %s", entry_id)
            except Exception as e:
                _LOGGER.error("Error closing vacuum: %s", e)
                
async def _watchdog_loop(hass: HomeAssistant, entry: ConfigEntry, vacuum) -> None:
    """
    WatchDog: пингует робота и реконнектит при отсутствии ответа.

    Логика:
    - каждые WATCHDOG_INTERVAL сек — ping
    - если ping неудачный — счётчик +1
    - если WATCHDOG_MAX_FAILURES подряд — reconnect
    - после reconnect — cooldown, счётчик сбрасывается
    """
    from .const import (
        WATCHDOG_INTERVAL,
        WATCHDOG_PING_TIMEOUT,
        WATCHDOG_MAX_FAILURES,
        WATCHDOG_RECONNECT_COOLDOWN,
    )

    _LOGGER.info("WatchDog loop started (ping-based)")

    await asyncio.sleep(30)  # даём интеграции стартовать

    while True:
        try:
            await asyncio.sleep(WATCHDOG_INTERVAL)

            if not vacuum or not vacuum.is_initialized:
                continue

            if vacuum.reconnect_in_progress:
                _LOGGER.debug("WatchDog: reconnect in progress, skip ping")
                continue

            # Пропускаем ping, если недавно был reconnect (cooldown)
            if vacuum.last_reconnect_at:
                since = (datetime.now() - vacuum.last_reconnect_at).total_seconds()
                if since < WATCHDOG_RECONNECT_COOLDOWN:
                    _LOGGER.debug(
                        "WatchDog: cooldown (%.0fs < %ss), skip ping",
                        since, WATCHDOG_RECONNECT_COOLDOWN,
                    )
                    continue

            # Пингуем
            ok = await vacuum.ping(timeout=WATCHDOG_PING_TIMEOUT)

            if ok:
                if vacuum._ping_failures > 0:
                    _LOGGER.info(
                        "WatchDog: ping OK, reset failures (was %s)",
                        vacuum._ping_failures,
                    )
                vacuum._ping_failures = 0
                continue

            # Ping failed
            vacuum._ping_failures += 1
            _LOGGER.warning(
                "WatchDog: ping failed (%s/%s)",
                vacuum._ping_failures, WATCHDOG_MAX_FAILURES,
            )

            if vacuum._ping_failures < WATCHDOG_MAX_FAILURES:
                continue

            # Порог достигнут — просим координатор о полной реинициализации.
            _LOGGER.error(
                "WatchDog: %s ping failures in a row, requesting reinit",
                vacuum._ping_failures,
            )
            vacuum._ping_failures = 0

            try:
                coordinator = hass.data[DOMAIN][entry.entry_id]['coordinator']
                if coordinator and hasattr(coordinator, "_schedule_reinit"):
                    coordinator._schedule_reinit()
            except Exception as e:
                _LOGGER.debug("WatchDog: failed to schedule reinit: %s", e)

        except asyncio.CancelledError:
            _LOGGER.info("WatchDog loop cancelled")
            raise
        except Exception as e:
            _LOGGER.error("WatchDog loop error: %s", e, exc_info=True)
            await asyncio.sleep(WATCHDOG_INTERVAL)




