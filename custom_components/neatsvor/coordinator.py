"""Data update coordinator for Neatsvor."""

import logging
import asyncio
from datetime import timedelta, datetime
from typing import Any, Dict, Optional

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import DOMAIN, UPDATE_INTERVAL
from .liboshome.rest.async_client import NeatsvorSessionClosed

_LOGGER = logging.getLogger(__name__)

INITIAL_REINIT_BACKOFF = 30   # сек
MAX_REINIT_BACKOFF = 600      # сек (10 мин)


class NeatsvorCoordinator(DataUpdateCoordinator):
    """Coordinator for Neatsvor data updates."""

    def __init__(self, hass: HomeAssistant, vacuum):
        """Initialize with shared vacuum instance."""
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=timedelta(seconds=UPDATE_INTERVAL),
        )
        self.vacuum = vacuum
        self._device_id: Optional[int] = None
        self._device_name: str = "Neatsvor Vacuum"
        self._model: Optional[str] = None
        self.mac_address: Optional[str] = None
        self._initialized = False
        self._rest_failures = 0
        self._max_rest_failures = 3
        self._last_rest_success: Optional[datetime] = None

        # References to cloud map entities
        self.cloud_maps_sensor = None
        self.cloud_map_select = None
        self.cloud_map_image = None

        # References to clean history entities
        self.clean_history_sensor = None
        self.clean_history_select = None
        self.clean_history_camera = None
        
        self._reinit_lock = asyncio.Lock()
        self._reinit_backoff = INITIAL_REINIT_BACKOFF
        self._reinit_task: Optional[asyncio.Task] = None

    async def _async_setup(self):
        """Set up vacuum connection."""
        if not self._initialized:
            try:
                _LOGGER.info("Initializing NeatsvorVacuum...")
                if not self.vacuum.is_initialized:
                    await self.vacuum.initialize()

                # Set hass for visualizer
                self.vacuum.set_hass(self.hass)

                if self.vacuum.info:
                    self._device_id = self.vacuum.info.device_id
                    self.mac_address = self.vacuum.info.mac
                self._initialized = True
                self._rest_failures = 0
                _LOGGER.info("NeatsvorVacuum initialized")
            except Exception as err:
                _LOGGER.error("Initialization error: %s", err)
                raise UpdateFailed(f"Initialization error: {err}") from err

    def _schedule_reinit(self) -> None:
        """Запустить фоновую реинициализацию, если ещё не запущена."""
        if self._reinit_lock.locked():
            return
        if self._reinit_task and not self._reinit_task.done():
            return
        self._reinit_task = self.hass.async_create_task(
            self._async_reinitialize(), name="neatsvor_reinit"
        )
        
    async def _async_reinitialize(self) -> bool:
        """
        Внешний retry-цикл реинициализации с exponential backoff.
        Всегда начинает с REST_LOGIN (вариант A).
        Не блокирует _async_update_data — координатор отдаёт кэш.
        """
        if self._reinit_lock.locked():
            _LOGGER.debug("Reinit already in progress, skip")
            return False

        async with self._reinit_lock:
            backoff = self._reinit_backoff
            while True:
                try:
                    _LOGGER.info("Reinitializing NeatsvorVacuum (backoff %ss)...", backoff)
                    await self.vacuum.disconnect()
                    await asyncio.sleep(2)
                    await self.vacuum.initialize()

                    # Успех
                    self._reinit_backoff = INITIAL_REINIT_BACKOFF
                    self._rest_failures = 0
                    self._last_rest_success = datetime.now()
                    self._initialized = True
                    _LOGGER.info("Reinitialization succeeded")
                    return True

                except asyncio.CancelledError:
                    raise

                except Exception as err:
                    # NeatsvorStepNotReady (или любая другая) — логируем и спим.
                    step = getattr(err, "step", None)
                    if step is not None:
                        _LOGGER.warning(
                            "Init step %s not ready (%s); retry in %ss",
                            step.value, getattr(err, "cause", err), backoff,
                        )
                    else:
                        _LOGGER.warning("Reinit failed: %s; retry in %ss", err, backoff)

                    await asyncio.sleep(backoff)
                    backoff = min(backoff * 2, MAX_REINIT_BACKOFF)
                    self._reinit_backoff = backoff
                
    async def _ensure_rest_connection(self) -> bool:
        """Проверить REST-канал. При проблеме — запланировать реинициализацию."""
        if not self.vacuum or not self.vacuum.rest:
            _LOGGER.debug("REST client missing, scheduling reinit")
            self._schedule_reinit()
            return False

        try:
            await self.vacuum.rest.health_check()
            self._rest_failures = 0
            self._last_rest_success = datetime.now()
            return True

        except NeatsvorSessionClosed:
            _LOGGER.warning("REST session closed, scheduling reinit")
            self._schedule_reinit()
            return False

        except Exception as e:
            self._rest_failures += 1
            _LOGGER.warning(
                "REST error (%s/%s): %s",
                self._rest_failures, self._max_rest_failures, e,
            )
            if self._rest_failures >= self._max_rest_failures:
                self._schedule_reinit()
            return False

    async def _async_update_data(self) -> Dict[str, Any]:
        """Fetch data from vacuum."""
        try:
            if not self._initialized:
                # Первый старт: ждём setup (HA сам вызовет через _async_setup)
                if not self.vacuum.is_initialized:
                    # Если идёт реинициализация — отдаём кэш
                    if self._reinit_lock.locked():
                        _LOGGER.debug("Reinit in progress, returning cached data")
                        return self.data or {}
                    await self._async_setup()

            rest_ok = await self._ensure_rest_connection()

            # Если REST недоступен, но данные MQTT есть — отдаём их как есть.
            # Если данных вообще нет и реинициализация идёт — пустой dict вместо UpdateFailed.
            if not rest_ok and not self.data:
                if self._reinit_lock.locked() or (self._reinit_task and not self._reinit_task.done()):
                    _LOGGER.debug("No cached data yet, reinit in progress — returning empty")
                    return {}
                # Если реинит не идёт и кэша нет — это фатально для setup
                raise UpdateFailed("REST unavailable and no cached data")

            sensors = self.vacuum.state.sensors

            data = {
                # MQTT data
                "battery_level": sensors.battery,
                "status_code": sensors.status_code,
                "status_text": self._get_status_text(sensors),
                "online": self.vacuum.is_connected,
                "current_clean_time": sensors.clean_time_min,
                "current_clean_area": sensors.clean_area_m2,
                "fan_speed": sensors.fan_speed,
                "water_level": sensors.water_level,
                "clean_mode": sensors.clean_mode,

                # REST data (will be filled if connection is available)
                "software_version": "Unknown",
                "mac_address": self.mac_address,
                "device_pid": self.vacuum.info.pid if self.vacuum.info else None,
                "consumables": sensors.consumables,
                "statistics": {
                    "total_cleanings": 0,
                    "total_clean_time": 0,
                    "total_clean_area": 0,
                },
                "last_clean": {},
                "device_details": {
                    "device_name": "Neatsvor Vacuum",
                    "mac_address": self.mac_address,
                    "device_id": self.device_id,
                    "p_id": self.vacuum.info.pid if self.vacuum.info else None,
                }
            }

            data["malfunction_code"] = sensors.malfunction_code if hasattr(sensors, 'malfunction_code') else 0

            if rest_ok and self.vacuum and self.vacuum.info:
                max_retries = 3
                rest_error = None
                for attempt in range(max_retries):
                    try:
                        await self.vacuum.load_consumables()
                        data["consumables"] = sensors.consumables
                        _LOGGER.debug("Consumables after load: %s", sensors.consumables)

                        devices = await self.vacuum.rest.get_devices()
                        for device in devices:
                            if not self._model:
                                self._model = str(device.get("deviceName") or "") or None
                            if device.get("deviceId") == self.device_id:
                                data["software_version"] = device.get("softwareVersion", "Unknown")
                                data["device_details"].update({
                                    "image_url": device.get("imageUrl"),
                                    "software_version": device.get("softwareVersion", "Unknown"),
                                    "proto_version": device.get("protoVersion"),
                                })
                                break

                        total_stats = await self.vacuum.rest.get_clean_sum(self.vacuum.info.device_id)
                        if total_stats:
                            data["statistics"] = {
                                "total_cleanings": total_stats.get("cleanNums", 0),
                                "total_clean_time": round(total_stats.get("cleanLength", 0) / 3600, 1),
                                "total_clean_area": round(total_stats.get("cleanArea", 0) / 10, 1),
                            }

                        records = await self.vacuum.rest.get_clean_records(self.vacuum.info.device_id, 0, 50)
                        if records:
                            record = records[0]
                            clean_time_str = record.get("cleanTime")
                            clean_time = None
                            if clean_time_str:
                                try:
                                    naive_dt = datetime.strptime(clean_time_str, "%Y-%m-%d %H:%M:%S")
                                    clean_time = dt_util.as_utc(naive_dt)
                                except (ValueError, TypeError) as e:
                                    _LOGGER.warning("Error parsing time: %s", e)

                            data["last_clean"] = {
                                # record_id позволяет однозначно сопоставить последнюю
                                # уборку с записью в списке истории уборок (селект/камера).
                                "record_id": record.get("recordId"),
                                "clean_time_raw": clean_time_str,
                                "clean_time": clean_time,
                                "clean_duration": record.get("cleanLength", 0) // 60,
                                "clean_area": record.get("cleanArea", 0) / 10,
                                "finished": record.get("cleanFinishedFlag", False),
                            }

                        rest_error = None
                        break

                    except Exception as e:
                        rest_error = e
                        error_str = str(e)
                        
                        if "DNS" in error_str or "Timeout" in error_str or "getaddrinfo" in error_str:
                            if attempt < max_retries - 1:
                                wait_time = 2 ** attempt  # 1, 2, 4 секунды
                                _LOGGER.warning("DNS/Timeout error, retry %s/%s in %ss: %s", 
                                               attempt + 1, max_retries, wait_time, error_str)
                                await asyncio.sleep(wait_time)
                                continue
                            else:
                                _LOGGER.warning("DNS/Timeout error after %s attempts: %s", max_retries, e)
                                break
                        else:
                            _LOGGER.warning("REST error (non-retryable): %s", e)
                            break
                
                if rest_error and data.get("battery_level") is None and data.get("status_code") is None:
                    error_str = str(rest_error)
                    is_network = any(k in error_str for k in (
                        "DNS", "Timeout", "getaddrinfo",
                        "Cannot connect to host", "Connect call failed",
                    ))
                    if is_network:
                        _LOGGER.warning(
                            "REST data fetch failed (network) and no MQTT data yet: %s",
                            rest_error,
                        )
                    else:
                        _LOGGER.error("REST data fetch failed and no MQTT data available")
                    if self.data:
                        _LOGGER.warning("REST data fetch failed, returning cached data")
                        return self.data
                    raise UpdateFailed(f"Failed to fetch data: {rest_error}")

            return data

        except UpdateFailed:
            # Re-raise UpdateFailed to notify HA
            raise
            
        except Exception as err:
            _LOGGER.error("Update error: %s", err, exc_info=True)
            # If we have no data at all, raise UpdateFailed
            if not self.data:
                raise UpdateFailed(f"Error updating: {err}") from err
            # If we have cached data, return it but log the error
            _LOGGER.warning("Using cached data due to update error")
            return self.data or {}

    def _get_status_text(self, sensors) -> str:
        """Get combined status text with error details if needed."""
        if sensors.status_code == 13:  # Malfunction
            error_desc = sensors.malfunction_text or "Unknown error"
            return f"Malfunction: {error_desc}"
        return sensors.status_text or "Unknown"

    @property
    def rest_status(self) -> str:
        """REST connection status."""
        if self._rest_failures == 0 and self._last_rest_success:
            return f"OK (last success: {self._last_rest_success.strftime('%H:%M:%S')})"
        elif self._rest_failures > 0:
            return f"Problems ({self._rest_failures}/{self._max_rest_failures})"
        return "Not checked"

    @property
    def device_id(self) -> Optional[int]:
        """Return device ID."""
        return self._device_id

    @property
    def device_name(self) -> str:
        """Get device name."""
        if self.vacuum and self.vacuum.info and self.vacuum.info.name:
            if self.vacuum.info.name != "Unnamed device":
                return self.vacuum.info.name
        return self._device_name

    @property
    def device_info(self) -> Dict[str, Any]:
        """Return device information."""
        device_name = "Neatsvor Vacuum"
        if self.vacuum and self.vacuum.info:
            if self.vacuum.info.name and self.vacuum.info.name != "Unnamed device":
                device_name = self.vacuum.info.name

        info = {
            "identifiers": {(DOMAIN, str(self._device_id))},
            "name": device_name,
            "manufacturer": "Neatsvor",
        }
        if self._model:
            info["model"] = self._model
        sw = (self.data or {}).get("software_version")
        if sw and sw != "Unknown":
            info["sw_version"] = sw
        return info
        
    @property
    def map_base_dir(self):
        """Базовый каталог карт — от устройства (заполняется в set_hass)."""
        return getattr(self.vacuum, "map_base_dir", None) if self.vacuum else None

    @property
    def map_legacy_active(self) -> bool:
        """Флаг fallback на legacy-каталог — от устройства (писатель флага — шаг 3)."""
        return getattr(self.vacuum, "map_legacy_active", False) if self.vacuum else False

