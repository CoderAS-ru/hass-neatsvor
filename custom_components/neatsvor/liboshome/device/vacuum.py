"""
Unified class for controlling Neatsvor vacuum cleaner.
Combines REST, MQTT, DP and maps.
# custom_components/neatsvor/liboshome/device/
"""

import asyncio
import logging
import gzip
import tempfile
import os
import sys
import time
from enum import Enum
from typing import Dict, Any, Optional, List, Callable, Awaitable, Tuple
from dataclasses import dataclass
from pathlib import Path
from datetime import datetime

import aiohttp
import aiofiles

from custom_components.neatsvor.const import DEFAULT_APP
from custom_components.neatsvor.liboshome.dp.manager import DPManager
from custom_components.neatsvor.liboshome.device.state import DeviceState
from custom_components.neatsvor.liboshome.mqtt.encoder import NeatsvorEncoder
from custom_components.neatsvor.liboshome.mqtt.command_sender import CommandSender
from custom_components.neatsvor.liboshome.mqtt.message_router import MqttMessageRouter
from custom_components.neatsvor.liboshome.mqtt.client_async import AsyncMQTTClient
from custom_components.neatsvor.liboshome.map.async_visualizer import AsyncMapVisualizer
from custom_components.neatsvor.liboshome.map.cloud_map_manager import CloudMapManager
from custom_components.neatsvor.liboshome.map.clean_history_manager import CleanHistoryManager
from custom_components.neatsvor.liboshome.map.map_decoder import MapDecoder
from custom_components.neatsvor.liboshome.protobuf import sdk_com_pb2 as bvsdk
from custom_components.neatsvor.liboshome.map.map_utils import calculate_zone_coordinates, get_maps_base_dir

_LOGGER = logging.getLogger(__name__)

class InitStep(str, Enum):
    """Ступени инициализации — для диагностики, где именно упало."""
    REST_LOGIN = "rest_login"
    REST_SDK = "rest_sdk"
    REST_PING = "rest_ping"
    DEVICE_LIST = "device_list"
    DP_SCHEMA = "dp_schema"
    MQTT_CONNECT = "mqtt_connect"
    MQTT_PING = "mqtt_ping"


class NeatsvorStepNotReady(Exception):
    """Ступень инициализации не пройдена. Координатор поймёт: нужен reinit."""

    def __init__(self, step: InitStep, cause: Optional[Exception] = None):
        self.step = step
        self.cause = cause
        super().__init__(f"Init step {step.value} not ready: {cause}")

@dataclass
class VacuumInfo:
    """Device information."""
    device_id: int
    mac: str
    pid: str
    name: str
    client_id: str


class NeatsvorVacuum:
    """
    Unified class for controlling Neatsvor vacuum cleaner.

    Example:
        vacuum = NeatsvorVacuum(config)
        await vacuum.initialize()
        await vacuum.start_cleaning()
        status = vacuum.status
        await vacuum.disconnect()
    """

    # DP command constants
    DP_SWITCH_CLEAN = 'switch_clean'
    DP_SWITCH_CHARGE = 'switch_charge'
    DP_LOCATE = 'locate'
    DP_FAN = 'fan'
    DP_WATER_TANK = 'water_tank'
    DP_BUILD_MAP = 'build_map'
    DP_VOLUME_SET = 'volume_set'
    DP_DUST_COLLECTION = 'dust_collection'

    # Water level mapping
    WATER_LEVEL_MAP = {1: "low", 2: "middle", 3: "high"}

    def __init__(self, config, app_type: str = DEFAULT_APP):
        """
        Initialize vacuum.

        Args:
            config: NeatsvorConfig object with configuration
            app_type: Application type (libos/joylife/neatsvor)
        """
        self.config = config
        self.app_type = app_type

        # Clients (initialized in initialize)
        self.rest = None
        self.mqtt = None
        self.router = None
        self._command_sender = None
        self._encoder = None

        # Managers
        self.dp_manager: Optional[DPManager] = None
        self.cloud_maps: Optional[CloudMapManager] = None
        self.clean_history: Optional[CleanHistoryManager] = None
        self.visualizer = None
        
        # Пути карт (заполняются в set_hass — единственном месте вычисления)
        self._map_base_dir: Optional[Path] = None
        self._map_legacy_active: bool = False  # читатель; писатель флага — шаг 3

        # State
        self.state = DeviceState()
        self.state.sensors.battery = None
        self.state.sensors.status = "unknown"
        self.state.sensors.charging = False
        self.state.sensors.clean_time_min = None
        self.state.sensors.clean_area_m2 = None
        self.state.sensors.online = False
        self.state.sensors.water_level = "middle"

        self.info: Optional[VacuumInfo] = None
        self._map_data: Optional[Dict] = None

        self._map_origin_x: int = 0
        self._map_origin_y: int = 0
        self._map_height: int = 200
        self._map_width: int = 200
        
        self._last_map_id = None
        self._last_map_check = None
        self._restore_in_progress = False

        # Callbacks
        self._map_callbacks: List[Callable[[Dict], Awaitable[None]]] = []
        self._state_callbacks: List[Callable[[Dict], Awaitable[None]]] = []
        self._dp_callbacks: List[Callable[[List], Awaitable[None]]] = []

        self._initialized = False
        self._connected = False
        
        # WatchDog (ping-подход)
        self._ping_failures: int = 0
        self._last_ping_at: Optional[datetime] = None
        self._last_ping_ok_at: Optional[datetime] = None
        self._reconnect_in_progress = False
        self._last_reconnect_at: Optional[datetime] = None
        self._reconnect_count: int = 0

    # ------------------------------------------------------------------
    # Initialization and connection
    # ------------------------------------------------------------------

    def set_hass(self, hass):
        """Set Home Assistant instance for visualizer."""
        _LOGGER.info("set_hass called, hass=%s", hass is not None)

        # Save reference to hass
        self.hass = hass

        if self.visualizer is None and hass:
            _LOGGER.info("Creating AsyncMapVisualizer...")

            # Единственное место вычисления базового пути карт
            base_dir = get_maps_base_dir(hass)
            self._map_base_dir = base_dir
            device_id = self.info.device_id if self.info else None
            self.visualizer = AsyncMapVisualizer(
                hass=hass, device_id=device_id, base_dir=base_dir,
                legacy_active=self._map_legacy_active,
            )
            _LOGGER.info("Visualizer created: base=%s device=%s", base_dir, device_id)


            # Set visualizer for clean_history
            if hasattr(self, 'clean_history'):
                _LOGGER.info("Setting visualizer for clean_history")
                self.clean_history.set_visualizer(self.visualizer)
                _LOGGER.info("Visualizer set for clean_history")
                self._configure_map_paths()

                # === DEBUG DUMP cleanup ===
                # Удаляем старые *_raw.json (старше 24ч) при старте HA.
                # Работает только при DEBUG_MAPS = True.
                try:
                    from custom_components.neatsvor.liboshome.map.map_utils import cleanup_old_debug_dumps
                    loop = asyncio.get_event_loop()
                    loop.run_in_executor(
                        None, cleanup_old_debug_dumps, base_dir, 24
                    )
                except Exception as e:
                    _LOGGER.debug("cleanup_old_debug_dumps failed: %s", e)
                # === /DEBUG DUMP cleanup ===

            else:
                _LOGGER.warning("clean_history not found in vacuum")
        else:
            _LOGGER.info("Visualizer already exists or no hass: %s", self.visualizer is not None)

    def _configure_map_paths(self):
        """Раздать пути карт менеджерам.

        Вызывается из set_hass (первая настройка) и из _step_dp_schema
        (реинициализация пересоздаёт менеджеры — без этого они вернутся
        на дефолтные пути).
        """
        if not self._map_base_dir:
            _LOGGER.debug("Map base dir not set yet, skipping path config")
            return
        device_id = self.info.device_id if self.info else None
        if device_id is None and not self._map_legacy_active:
            _LOGGER.warning("No device_id for map paths, skipping config")
            return
        if self.visualizer is not None:
            self.visualizer.reconfigure(
                device_id=device_id, base_dir=self._map_base_dir,
                legacy_active=self._map_legacy_active,
            )
        if self.cloud_maps is not None:
            self.cloud_maps.configure_paths(
                device_id=device_id, base_dir=self._map_base_dir,
                legacy_active=self._map_legacy_active,
            )
        if self.clean_history is not None:
            self.clean_history.configure_paths(
                device_id=device_id, base_dir=self._map_base_dir,
                legacy_active=self._map_legacy_active,
            )
        if self.router is not None:
            self.router.set_dump_context(
                device_id, self._map_base_dir, self._map_legacy_active
            )



            
    async def initialize(self) -> bool:
        """
        Инициализация как линейная цепочка health-check'ов.
        Каждая ступень делает ОДИН health-check и падает с NeatsvorStepNotReady
        при неудаче. Внешний retry-цикл — в координаторе (backoff).
        Вариант A: всегда начинаем с REST_LOGIN.
        """
        # Идемпотентность: только если всё действительно живо
        if (
            self._initialized
            and self._connected
            and self.rest is not None
            and self.mqtt is not None
            and self.mqtt.is_connected
        ):
            _LOGGER.debug("Vacuum already fully initialized, skipping")
            return True

        # Гарантированный teardown перед повторной инициализацией
        if self._initialized or self.rest or self.mqtt:
            _LOGGER.debug("Tearing down previous state before re-init")
            await self.disconnect()

        _LOGGER.debug("=== START INITIALIZATION ===")
        try:
            await self._step_rest_login()
            await self._step_rest_sdk()
            await self._step_rest_ping()
            await self._step_device_list()
            await self._step_dp_schema()
            await self._step_mqtt_connect()
            await self._step_mqtt_ping()
        except NeatsvorStepNotReady:
            await self.disconnect()
            raise
        except asyncio.CancelledError:
            await self.disconnect()
            raise
        except Exception as e:
            _LOGGER.error("Initialization error: %s", e)
            await self.disconnect()
            raise NeatsvorStepNotReady(InitStep.REST_LOGIN, e) from e

        self._initialized = True
        self._connected = True
        _LOGGER.info("Basic initialization complete, DP Manager ready")

        # Фоновые задачи — только вне test_mode
        if not getattr(self, '_test_mode', False):
            asyncio.create_task(self._request_initial_data())
            _LOGGER.debug("Initial data request task created")

        return True

    # ------------------------------------------------------------------
    # Init steps
    # ------------------------------------------------------------------

    async def _step_rest_login(self) -> None:
        """STEP 1-3: создать REST-клиент, войти в контекст, login()."""
        try:
            _LOGGER.debug("STEP 1 - Creating REST client")
            from custom_components.neatsvor.liboshome.rest.async_client import NeatsvorRestAsync

            self.rest = NeatsvorRestAsync(
                email=self.config.credentials.email,
                password=self.config.credentials.password,
                region=self.config.rest.country,
                app_type=self.app_type,
            )

            _LOGGER.debug("STEP 2 - Entering REST context")
            await self.rest.__aenter__()

            _LOGGER.debug("STEP 3 - Performing login()")
            await self.rest.login()

            # оборачиваем клиент в TTL-кэш. Логин и SDK-логин уже
            # выполнены на сыром клиенте — они не кэшируются. При каждой
            # реинициализации клиент пересоздаётся, кэш умирает вместе с ним —
            # привязка к аккаунту получается автоматически.
            from custom_components.neatsvor.liboshome.rest.request_cache import CachedRestClient
            self.rest = CachedRestClient(self.rest)

            _LOGGER.info("REST authentication successful, client_id=%s", self.rest.client_id)
        except NeatsvorStepNotReady:
            raise
        except Exception as e:
            raise NeatsvorStepNotReady(InitStep.REST_LOGIN, e) from e

    async def _step_rest_sdk(self) -> None:
        """STEP 4: login_sdk() — получить iot_token."""
        try:
            _LOGGER.debug("STEP 4 - Performing login_sdk()")
            await self.rest.login_sdk()
        except Exception as e:
            raise NeatsvorStepNotReady(InitStep.REST_SDK, e) from e

    async def _step_rest_ping(self) -> None:
        """Health-check REST: сессия жива, iot_token валиден."""
        try:
            await self.rest.health_check()
        except Exception as e:
            raise NeatsvorStepNotReady(InitStep.REST_PING, e) from e

    async def _step_device_list(self) -> None:
        """STEP 5: список устройств, заполнить self.info."""
        try:
            _LOGGER.debug("STEP 5 - Getting device list")
            devices = await self.rest.get_devices()
            _LOGGER.debug("Found %s devices", len(devices))

            if not devices:
                raise RuntimeError("No devices found")

            device = devices[0]
            self.info = VacuumInfo(
                device_id=device["deviceId"],
                mac=device["macAddress"],
                pid=device["pId"],
                name=device.get("deviceName", "Unnamed device"),
                client_id=self.rest.client_id,
            )
            _LOGGER.info("Device: %s (MAC: %s)", self.info.name, self.info.mac)

            # Кэш картинки устройства — в фоне, не критично
            try:
                image_url = device.get("imageUrl")
                if image_url:
                    asyncio.create_task(self._cache_device_image(image_url))
            except Exception as e:
                _LOGGER.warning("Failed to cache device image: %s", e)
        except Exception as e:
            raise NeatsvorStepNotReady(InitStep.DEVICE_LIST, e) from e

    async def _step_dp_schema(self) -> None:
        """STEP 6: DP-схема + менеджеры карт/истории."""
        try:
            _LOGGER.debug("STEP 6 - Loading DP schema")
            dp_list = await self.rest.get_device_dp(self.info.device_id, self.info.pid)
            _LOGGER.debug("Received %s DP items", len(dp_list))

            self.dp_manager = DPManager()
            self.dp_manager.load_from_api_list(dp_list)
            _LOGGER.info("Loaded DP: %s", len(self.dp_manager))

            self.cloud_maps = CloudMapManager(self.rest)
            self.clean_history = CleanHistoryManager(self.rest)
            self._configure_map_paths()

        except Exception as e:
            raise NeatsvorStepNotReady(InitStep.DP_SCHEMA, e) from e

    async def _step_mqtt_connect(self) -> None:
        """MQTT: создать клиент, подключиться, подписаться, создать encoder/sender."""
        try:
            _LOGGER.info("Connecting MQTT...")
            await self._connect_mqtt()
        except Exception as e:
            raise NeatsvorStepNotReady(InitStep.MQTT_CONNECT, e) from e

    async def _step_mqtt_ping(self) -> None:
        """
        Health-check MQTT: шлём request_data([8]), ждём до 15 сек.
        Логика (решение A):
          - MQTT отвалился во время пинга → NeatsvorStepNotReady(MQTT_PING);
          - пришло любое сообщение от устройства → OK;
          - таймаут, но MQTT всё ещё подключён → OK (канал жив, устройство молчит).
        """
        before = self.last_message_at

        try:
            await self.request_data([8])
        except Exception as e:
            raise NeatsvorStepNotReady(InitStep.MQTT_PING, e) from e

        deadline = time.time() + 15.0
        while time.time() < deadline:
            await asyncio.sleep(1)
            if not self.mqtt or not self.mqtt.is_connected:
                raise NeatsvorStepNotReady(
                    InitStep.MQTT_PING, RuntimeError("mqtt disconnected during ping")
                )
            current = self.last_message_at
            if current is not None and (before is None or current > before):
                _LOGGER.debug("MQTT ping: got reply")
                return

        # Таймаут. Если канал всё ещё жив — считаем ступень пройденной.
        if self.mqtt and self.mqtt.is_connected:
            _LOGGER.debug("MQTT ping: no reply in 15s, but channel alive — OK")
            return

        raise NeatsvorStepNotReady(
            InitStep.MQTT_PING, RuntimeError("ping timeout")
        )

    async def _connect_mqtt_async(self):
        """Connect MQTT in background."""
        try:
            _LOGGER.info("Background MQTT connection...")
            await self._connect_mqtt()
            _LOGGER.info("MQTT connected in background")
        except Exception as e:
            _LOGGER.error("Background MQTT error: %s", e)

    async def _request_initial_data(self):
        """Request initial data in background with retry."""
        try:
            _LOGGER.info("Background data request...")
            
            # Ждём готовности MQTT командера
            for attempt in range(10):
                if self._command_sender and self._connected:
                    break
                _LOGGER.debug("Waiting for MQTT command sender (attempt %s/10)", attempt + 1)
                await asyncio.sleep(1)
            else:
                _LOGGER.warning("MQTT command sender not ready after 10 seconds, will retry later")
                # Запланировать повторную попытку
                asyncio.create_task(self._retry_initial_data())
                return
            
            # Небольшая задержка перед запросом
            await asyncio.sleep(2)
            await self.request_all_data()
            _LOGGER.info("Initial data requested")
        except Exception as e:
            _LOGGER.error("Data request error: %s", e)

    async def _retry_initial_data(self):
        """Retry initial data request after delay."""
        await asyncio.sleep(10)
        if self._command_sender and self._connected:
            await self.request_all_data()
            _LOGGER.info("Initial data requested on retry")
        else:
            _LOGGER.warning("Still cannot request initial data after retry")

    async def _connect_mqtt(self) -> None:
        """Internal method for MQTT connection."""
        # MQTT client
        self.mqtt = AsyncMQTTClient(
            host=self.config.mqtt.host,
            port=self.config.mqtt.port,
            username=self.config.mqtt.username,
            password=self.config.mqtt.password,
            client_id=f"APP_{self.info.client_id}"
        )
        await self.mqtt.connect()

        # Message router
        self.router = MqttMessageRouter(
            client_id=f"APP_{self.info.client_id}",
            mac=self.info.mac
        )
        self.mqtt.add_handler(self.router.on_mqtt_message)
        self.mqtt.set_disconnect_handler(self._on_mqtt_disconnect)

        # Register callbacks
        self.router.register_map_callback(self._on_map_data)
        self.router.register_state_callback(self._on_state_data)
        self.router.register_dp_callback(self._on_dp_data)

        # Subscribe to topics
        await self.router.subscribe_to_device_topics(self.mqtt)

        # Create encoder
        self._encoder = NeatsvorEncoder.from_dp_manager(
            device_mac=self.info.mac,
            dp_manager=self.dp_manager,
            login_name='appuser',
            version=1
        )

        # Create command sender
        self._command_sender = CommandSender(
            mqtt_client=self.mqtt,
            mac=self.info.mac,
            command_delay=self.config.device.command_delay
        )

        self._connected = True
        _LOGGER.info("MQTT connected and configured")

    async def _on_mqtt_disconnect(self):
        """
        Вызывается client_async при неожиданном разрыве MQTT.
        Не делаем свой retry-цикл: сигнализируем координатору,
        что нужна полная реинициализация (у неё уже есть backoff).
        """
        _LOGGER.warning("MQTT disconnected unexpectedly, requesting reinit")
        self._connected = False

        coordinator = getattr(self, "coordinator", None)
        if coordinator is not None and hasattr(coordinator, "_schedule_reinit"):
            coordinator._schedule_reinit()
        else:
            _LOGGER.debug("No coordinator available for reinit signal")

    async def disconnect(self) -> None:
        """Disconnect all clients."""
        self._connected = False
        self._initialized = False

        # MQTT - disconnect first
        if self.mqtt:
            try:
                await self.mqtt.disconnect()
                _LOGGER.info("MQTT disconnected")
            except Exception as e:
                _LOGGER.error("Error disconnecting MQTT: %s", e)
            finally:
                self.mqtt = None
                self.router = None
                self._command_sender = None
                self._encoder = None

        await asyncio.sleep(0.1)

        # REST
        if self.rest:
            try:
                await self.rest.__aexit__(None, None, None)
                _LOGGER.info("REST session closed")
            except Exception as e:
                _LOGGER.error("Error closing REST: %s", e)
            finally:
                self.rest = None

    # ------------------------------------------------------------------
    # Basic commands
    # ------------------------------------------------------------------

    def _get_dp_id(self, code: str, fallback: Optional[int] = None) -> Optional[int]:
        """
        Get DP ID by code from DP manager with fallback.
        
        Args:
            code: DP code (e.g., 'room_clean', 'zone_clean', 'map_reuse', 'map_save')
            fallback: Hardcoded ID to use if DP not found in schema
        
        Returns:
            DP ID or None if not found and no fallback
        """
        if self.dp_manager:
            dp_id = self.dp_manager.get_id(code)
            if dp_id is not None:
                _LOGGER.debug("DP '%s' found in schema: %s", code, dp_id)
                return dp_id
        
        if fallback is not None:
            _LOGGER.warning("DP '%s' not found in schema, using fallback: %s", code, fallback)
            return fallback
        
        _LOGGER.error("DP '%s' not found in schema and no fallback provided", code)
        return None
        
    async def _send_dp_command(self, dp_name: str, value: Any, dp_id: Optional[int] = None) -> bool:
        """
        Universal method for sending DP commands.

        Args:
            dp_name: DP name in manager
            value: Value to send
            dp_id: Direct DP ID (if known)

        Returns:
            True if command was sent successfully
        """
        # Проверка готовности
        if not self._encoder or not self._command_sender:
            _LOGGER.warning("Device not ready (encoder/command_sender not initialized), command '%s' skipped", dp_name)
            return False
        
        try:
            if dp_id is None:
                dp_id = self.dp_manager.get_id(dp_name)

            if dp_id is not None:
                command_bytes = self._encoder.create_dp_command(dp_id, value)
                await self._command_sender.publish_command(command_bytes)
                _LOGGER.debug("Command sent: %s=%s", dp_name, value)
                return True
            else:
                _LOGGER.error("DP '%s' not found", dp_name)
                return False

        except Exception as e:
            _LOGGER.error("Error sending command %s: %s", dp_name, e)
            return False

    async def start_cleaning(self) -> bool:
        """Start cleaning."""
        return await self._send_dp_command(self.DP_SWITCH_CLEAN, 2)

    async def pause_cleaning(self) -> bool:
        """Pause cleaning."""
        return await self._send_dp_command(self.DP_SWITCH_CLEAN, 1)

    async def stop_cleaning(self) -> bool:
        """Stop cleaning."""
        return await self._send_dp_command(self.DP_SWITCH_CLEAN, 0)

    async def return_to_base(self) -> bool:
        """Return to base."""
        return await self._send_dp_command(self.DP_SWITCH_CHARGE, 2)

    async def locate(self) -> bool:
        """Locate robot."""
        return await self._send_dp_command(self.DP_LOCATE, True)

    async def set_fan_speed(self, level: int) -> bool:
        """Set fan speed (1-4)."""
        if not 1 <= level <= 4:
            _LOGGER.error("Invalid fan level: %s", level)
            return False
        return await self._send_dp_command(self.DP_FAN, level)

    async def set_water_level(self, level: int) -> bool:
        """Set water level (1-3)."""
        if not 1 <= level <= 3:
            _LOGGER.error("Invalid water level: %s", level)
            return False
        return await self._send_dp_command(self.DP_WATER_TANK, level)

    async def build_map(self) -> bool:
        """Fast map building without cleaning."""
        return await self._send_dp_command(self.DP_BUILD_MAP, True)

    async def set_volume(self, level: int) -> bool:
        """Set voice volume (0-100)."""
        if not 0 <= level <= 100:
            _LOGGER.error("Invalid volume level: %s", level)
            return False
        return await self._send_dp_command(self.DP_VOLUME_SET, level)

    async def empty_dust(self) -> bool:
        """Force empty dust bin."""
        if self.dp_manager is None:
            _LOGGER.error("DP manager not initialized yet")
            return False

        # Try different possible DP names
        dp_names = ['dust_collection', 'empty_dust', 'dust_collection_switch']
        for name in dp_names:
            dp_id = self.dp_manager.get_id(name)
            if dp_id is not None:
                result = await self._send_dp_command(name, True)
                if result and hasattr(self, 'hass') and self.hass:
                    self.hass.bus.async_fire("persistent_notification", {
                        "message": "Dust bin empty command sent successfully",
                        "title": "Neatsvor"
                    })
                return result

        _LOGGER.error("DP for dust collection not found")
        
        # Notify user about failure
        if hasattr(self, 'hass') and self.hass:
            self.hass.bus.async_fire("persistent_notification", {
                "message": "Failed to send dust bin empty command: DP not found",
                "title": "Neatsvor Error"
            })
        
        return False

    async def start_room_clean(self, room_ids: List[int]) -> bool:
        """Room cleaning."""
        try:
            dp_id = self._get_dp_id('room_clean', 31)
            if dp_id is None:
                _LOGGER.error("Cannot get DP ID for room_clean")
                return False

            # Setup protobuf path
            proto_dir = Path(__file__).parent.parent / "protobuf"
            if str(proto_dir) not in sys.path:
                sys.path.insert(0, str(proto_dir))

            import sweeper_any_pb2 as sweeper_any
            from google.protobuf import any_pb2

            room_data = sweeper_any.Rooms()
            room_data.room_ids.extend(room_ids)
            room_data.fan_level = 2
            room_data.water_level = 2
            room_data.mode = 2

            body_any = any_pb2.Any()
            # ВАЖНО: указываем тип явно!
            body_any.Pack(room_data, "type.googleapis.com/sweeper.Rooms")

            command_bytes = self._encoder.create_dp_command(dp_id, body_any.SerializeToString())

            await self._command_sender.publish_command(command_bytes)
            _LOGGER.info("Room clean command sent: %s", room_ids)
            return True

        except Exception as e:
            _LOGGER.error("Error in room cleaning: %s", e)
            return False

    async def save_reference_map(self) -> bool:
        """Save current map as reference on the device."""
        _LOGGER.info("Saving reference map")
        try:
            dp_id = self._get_dp_id('map_reuse', 30)
            if dp_id is None:
                _LOGGER.error("Cannot get DP ID for map_reuse")
                return False

            from custom_components.neatsvor.liboshome.protobuf import sweeper_any_pb2
            from google.protobuf import any_pb2

            use_map = sweeper_any_pb2.UseMap()
            use_map.map_id = 0
            use_map.url = ""
            use_map.md5 = ""

            body_any = any_pb2.Any()
            body_any.Pack(use_map)

            await self.send_raw_command(dp_id, body_any.SerializeToString())
            _LOGGER.info("Reference map save command sent (DP %s)", dp_id)
            return True

        except Exception as e:
            _LOGGER.error("Error saving reference map: %s", e)
            return False

    async def restore_reference_map(self, map_id: int, map_url: str = "", map_md5: str = "") -> bool:
        """Restore reference map using DP 30 (map_reuse)."""
        _LOGGER.info("Restoring reference map %s...", map_id)
        try:
            dp_id = self._get_dp_id('map_reuse', 30)
            if dp_id is None:
                _LOGGER.error("Cannot get DP ID for map_reuse")
                return False

            from custom_components.neatsvor.liboshome.protobuf import sweeper_any_pb2
            from google.protobuf import any_pb2

            use_map = sweeper_any_pb2.UseMap()
            use_map.map_id = map_id
            if map_url:
                use_map.url = map_url
            if map_md5:
                use_map.md5 = map_md5

            body_any = any_pb2.Any()
            body_any.Pack(use_map)

            command_bytes = self._encoder.create_dp_command(dp_id, body_any.SerializeToString())
            await self._command_sender.publish_command(command_bytes)

            _LOGGER.info("Restore command sent for map %s (DP %s)", map_id, dp_id)
            return True

        except Exception as e:
            _LOGGER.error("Error restoring reference map: %s", e)
            return False

    async def load_reference_map(self) -> bool:
        """Load reference map from device."""
        _LOGGER.info("Loading reference map from device")
        try:
            # Получаем reference_map_id из coordinator
            if not hasattr(self, 'coordinator') or not self.coordinator:
                _LOGGER.error("Coordinator not available")
                return False
            
            if not hasattr(self.coordinator, 'cloud_maps_sensor'):
                _LOGGER.error("cloud_maps_sensor not available")
                return False
            
            sensor = self.coordinator.cloud_maps_sensor
            reference_id = getattr(sensor, '_reference_map_id', None)
            
            if not reference_id:
                _LOGGER.warning("No reference map set")
                return False
            
            # Находим карту в сенсоре
            reference_map = sensor.get_map_by_id(reference_id)
            if not reference_map:
                _LOGGER.error("Reference map %s not found", reference_id)
                return False
            
            _LOGGER.info("Restoring reference map %s: %s", reference_id, reference_map.get('name'))
            
            # Восстанавливаем карту через use_cloud_map
            if reference_map.get('app_map_url') and reference_map.get('app_map_md5'):
                await self.use_cloud_map(
                    reference_id,
                    reference_map['app_map_url'],
                    reference_map['app_map_md5']
                )
            else:
                await self.use_cloud_map(
                    reference_id,
                    reference_map['dev_map_url'],
                    reference_map['dev_map_md5']
                )
            
            _LOGGER.info("Reference map %s restored", reference_id)
            return True
            
        except Exception as e:
            _LOGGER.error("Error loading reference map: %s", e)
            return False

    async def use_cloud_map(self, map_id: int, map_url: str, map_md5: str) -> bool:
        """Use a cloud map as the current map (DP 30)."""
        _LOGGER.info("Using cloud map %s as current map", map_id)
        try:
            dp_id = self._get_dp_id('map_reuse', 30)
            if dp_id is None:
                _LOGGER.error("Cannot get DP ID for map_reuse")
                return False

            from custom_components.neatsvor.liboshome.protobuf import sweeper_any_pb2
            from google.protobuf import any_pb2

            use_map = sweeper_any_pb2.UseMap()
            use_map.map_id = map_id
            use_map.url = map_url
            use_map.md5 = map_md5

            command_bytes = self._encoder.create_dp_command(dp_id, use_map)
            await self._command_sender.publish_command(command_bytes)

            _LOGGER.info("Command to use map %s sent (DP %s)", map_id, dp_id)

            async def delayed_map_request():
                await asyncio.sleep(2)
                await self.request_map()

            asyncio.create_task(delayed_map_request())
            return True

        except Exception as e:
            _LOGGER.error("Error using cloud map: %s", e)
            import traceback
            traceback.print_exc()
            return False

    async def save_current_map_to_cloud(self) -> bool:
        """Save current map to cloud (DP 14)."""
        _LOGGER.info("Saving map to cloud")
        try:
            dp_id = self._get_dp_id('map_save', 14)
            if dp_id is None:
                _LOGGER.error("Cannot get DP ID for map_save")
                return False

            await self.send_raw_command(dp_id, True)  # ← None → True
            _LOGGER.info("Command to save map to cloud sent (DP %s)", dp_id)
            return True

        except Exception as e:
            _LOGGER.error("Error saving map to cloud: %s", e)
            return False

    async def send_raw_command(self, dp_id: int, value) -> bool:
        """Send raw command."""
        try:
            command_bytes = self._encoder.create_dp_command(dp_id, value)
            await self._command_sender.publish_command(command_bytes)
            _LOGGER.info("Raw command sent: DP %s=%s", dp_id, value)
            return True
        except Exception as e:
            _LOGGER.error("Error sending DP %s command: %s", dp_id, e)
            return False

    async def _check_map_changed(self, map_data: Dict):
        """Check if map changed and restore if needed."""
        if self._restore_in_progress:
            return

        # Get current map_id from map data
        # MapData has frame_id field, not header.map_id
        current_map_id = None
        if 'raw' in map_data and hasattr(map_data['raw'], 'frame_id'):
            current_map_id = map_data['raw'].frame_id

        if not current_map_id:
            return

        # If this is the first map - just remember
        if self._last_map_id is None:
            self._last_map_id = current_map_id
            self._last_map_check = datetime.now()
            return

        # Check if map changed
        if current_map_id != self._last_map_id:
            _LOGGER.warning("Map changed from %s to %s", self._last_map_id, current_map_id)

            # Check if auto-restore is enabled
            if hasattr(self, '_auto_restore_enabled') and self._auto_restore_enabled:
                await self._restore_reference_map_if_needed()

            self._last_map_id = current_map_id
            self._last_map_check = datetime.now()

    async def _restore_reference_map_if_needed(self):
        """Restore reference map if available."""
        if not hasattr(self, 'coordinator') or not self.coordinator:
            return

        if not hasattr(self.coordinator, 'cloud_maps_sensor'):
            return

        sensor = self.coordinator.cloud_maps_sensor
        reference_id = getattr(sensor, '_reference_map_id', None)

        if not reference_id:
            _LOGGER.debug("No reference map set, skipping restore")
            return

        _LOGGER.info("Attempting to restore reference map %s", reference_id)

        self._restore_in_progress = True
        try:
            # Find map in sensor
            reference_map = sensor.get_map_by_id(reference_id)
            if not reference_map:
                _LOGGER.error("Reference map %s not found", reference_id)
                return

            # Use existing method for restoration
            if reference_map.get('app_map_url') and reference_map.get('app_map_md5'):
                await self.use_cloud_map(
                    reference_id,
                    reference_map['app_map_url'],
                    reference_map['app_map_md5']
                )
            else:
                await self.use_cloud_map(
                    reference_id,
                    reference_map['dev_map_url'],
                    reference_map['dev_map_md5']
                )

            _LOGGER.info("Reference map %s restored", reference_id)

            # Notify user
            if hasattr(self, 'hass') and self.hass:
                self.hass.bus.async_fire("persistent_notification", {
                    "message": "Map auto-restored from reference",
                    "title": "Neatsvor"
                })

        except Exception as e:
            _LOGGER.error("Error restoring reference map: %s", e)
        finally:
            self._restore_in_progress = False
            
    async def request_map(self, priority=False) -> bool:
        """Request map (DP 4)."""
        if priority:
            _LOGGER.info("High priority map request")
            # Отправляем запрос дважды с интервалом
            result1 = await self.request_data([4])
            await asyncio.sleep(0.5)
            result2 = await self.request_data([4])
            return result1 and result2
        return await self.request_data([4])

    # ------------------------------------------------------------------
    # Data requests
    # ------------------------------------------------------------------

    async def request_data(self, dp_ids: List[int]) -> bool:
        """Request data for specified DPs. Raises on MQTT failure."""
        if not self._connected or not self._command_sender:
            raise ConnectionError("MQTT not connected or command sender not ready")

        _LOGGER.info("Requesting data for %s DPs", len(dp_ids))

        header = bvsdk.MqttMsgHeader()
        header.version = 1
        header.login_name = self.info.client_id
        header.cmd_id.extend(dp_ids)
        header.cmd_type = bvsdk.MqttMsgHeader.CmdType.kAppRequest

        msg = bvsdk.MqttMsg()
        msg.header.CopyFrom(header)

        serialized = msg.SerializeToString()
        compressed = gzip.compress(serialized)

        await self._command_sender.publish_command(compressed)
        _LOGGER.info("Data request sent")
        return True

    async def request_all_data(self) -> bool:
        """Request all data like the official app."""
        dp_ids = [3, 4, 5, 1, 2, 15, 6, 7, 8, 9, 10, 16, 24, 37, 36, 34, 38, 40, 49, 47, 25, 33, 35]
        _LOGGER.info("Requesting all data: %s", dp_ids)
        return await self.request_data(dp_ids)

    # ------------------------------------------------------------------
    # Incoming data handlers
    # ------------------------------------------------------------------

    async def _on_map_data(self, map_data: Dict):
        """Handle map data."""
        try:
            _LOGGER.debug("Received map! Size: %sx%s", map_data.get('width', 0), map_data.get('height', 0))

            # Save to state
            self._map_data = map_data
            self.state._map_data = map_data

            # Check for map change
            await self._check_map_changed(map_data)

            # Visualization
            try:
                robot_pos = map_data.get('robot_position')
                if hasattr(self, 'visualizer') and self.visualizer:
                    if hasattr(self.visualizer, 'base_dir'):
                        _LOGGER.debug("Visualizer base dir: %s", self.visualizer.base_dir)

                    await self.visualizer.render_realtime_frame(map_data, robot_pos=robot_pos)
                else:
                    _LOGGER.debug("Visualizer not initialized")
            except Exception as e:
                _LOGGER.error("Error visualizing map: %s", e)

            # Callbacks
            for i, callback in enumerate(self._map_callbacks):
                try:
                    if asyncio.iscoroutinefunction(callback):
                        await callback(map_data)
                    else:
                        callback(map_data)
                except Exception as e:
                    _LOGGER.error("Error in map callback #%s: %s", i, e)

        except Exception as e:
            _LOGGER.error("Error in _on_map_data: %s", e, exc_info=True)

    async def _on_state_data(self, state_data: Dict):
        """Handle state data."""
        if state_data.get('type') == 'state_update':
            new_status = "charging" if state_data.get('flag') == 1 else "working"
            prev_status = self.state.sensors.status
            # уборка завершилась (working -> charging) — сбрасываем кэш
            # истории и суммарной статистики, чтобы новая запись появилась сразу.
            if prev_status == "working" and new_status == "charging":
                rest = self.rest
                if rest is not None and hasattr(rest, "invalidate"):
                    rest.invalidate("get_clean_records")
                    rest.invalidate("get_clean_sum")
                    _LOGGER.info("Cleaning finished: REST cache invalidated (history, stats)")
            self.state.sensors.status = new_status
            self.state.sensors.battery = state_data.get('battery')
            _LOGGER.debug("State: %s, battery: %s%%", self.state.sensors.status, self.state.sensors.battery)


    async def _on_dp_data(self, dp_list: List):
        """Handle DP data using updated state."""
        if not self._connected:
            _LOGGER.debug("MQTT disconnected, skipping DP processing")
            return

        _LOGGER.info("MQTT: Received %s DP updates", len(dp_list))

        for dp_id, value in dp_list:
            # Log received DPs for debugging
            _LOGGER.info("DP %s = %s", dp_id, type(value).__name__)

            # Special attention to DP 32
            if dp_id == 32:
                _LOGGER.debug("DP 32 RECEIVED! Type: %s", type(value))
                if isinstance(value, bytes):
                    _LOGGER.debug("Bytes length: %s", len(value))
                    _LOGGER.debug("First 50 bytes: %s", value[:50].hex())
                    # Try to parse
                    try:
                        from custom_components.neatsvor.liboshome.protobuf import sweeper_com_pb2
                        zone_clean = sweeper_com_pb2.ZoneClean()
                        zone_clean.ParseFromString(value)
                        _LOGGER.debug("Parsed: times=%s", zone_clean.times)
                        for i, zone in enumerate(zone_clean.zones):
                            _LOGGER.debug("Zone %s: number=%s", i, zone.number)
                            for point in zone.points:
                                _LOGGER.debug("point: (%s, %s)", point.x, point.y)
                    except Exception as e:
                        _LOGGER.debug("Failed to parse: %s", e)

            # Log status change
            if dp_id == 5:
                status_map = {
                    0: "idle", 1: "relocation", 2: "upgrade", 3: "building_map",
                    4: "paused", 5: "returning", 6: "charging", 7: "charged",
                    8: "cleaning", 9: "zone_cleaning", 10: "room_cleaning",
                    11: "spot_cleaning", 12: "manual", 13: "error", 14: "sleeping",
                    15: "dust_collecting", 50: "washing_mop", 51: "filling_water",
                    52: "drying_mop", 53: "station_cleaning", 54: "returning_to_wash"
                }
                _LOGGER.info("Robot status: %s (DP5=%s)", status_map.get(value, f"Unknown({value})"), value)
                
            # Update state
            self.state.sensors.update_from_dp(dp_id, value, self.dp_manager)
            self.state.update_dp(dp_id, value)

            # Process through DP manager
            result = self.dp_manager.process_dp_for_state(dp_id, value)
            if result:
                attr_name, transformed = result
                setattr(self.state.sensors, attr_name, transformed)

        # Notify subscribers
        for callback in self._dp_callbacks:
            try:
                await callback(dp_list)
            except Exception as e:
                _LOGGER.error("Error in dp callback: %s", e)

    # ------------------------------------------------------------------
    # Room operations
    # ------------------------------------------------------------------

    async def get_available_rooms(self, timeout: int = 10) -> list:
        """
        Return list of rooms from the latest received map.
        Waits for map receipt up to timeout seconds.
        """
        # If map already exists - return immediately
        if self._map_data:
            rooms_from_map = self._map_data.get('room_names', [])
            if rooms_from_map:
                _LOGGER.info("Found rooms in current map: %s", len(rooms_from_map))
                return sorted(rooms_from_map, key=lambda x: x['id'])

        # If no map - wait for it
        _LOGGER.debug("Waiting for map to get rooms (up to %s sec)...", timeout)

        for i in range(timeout):
            await asyncio.sleep(1)
            if self._map_data:
                rooms_from_map = self._map_data.get('room_names', [])
                if rooms_from_map:
                    _LOGGER.info("Got rooms after waiting: %s", len(rooms_from_map))
                    return sorted(rooms_from_map, key=lambda x: x['id'])

        _LOGGER.warning("No map received within %s sec, rooms not found", timeout)
        return []

    async def get_room_presets(self) -> Dict[int, Dict]:
        """
        Get room presets from the latest map.
        Returns {room_id: {'fan': 1-4, 'water': 1-3, 'times': 1-3, 'mode': 0-2}}
        """
        if not self._map_data:
            _LOGGER.debug("No map data for presets")
            return {}

        try:
            # Try to get from raw map data
            if 'raw' in self._map_data and hasattr(self._map_data['raw'], 'room_info'):
                raw = self._map_data['raw']
                if hasattr(raw.room_info, 'room_attrs'):
                    presets = {}
                    for attr in raw.room_info.room_attrs:
                        presets[attr.room_id] = {
                            'fan': attr.fan_level,
                            'water': attr.tank_level,
                            'times': attr.clean_times,
                            'mode': attr.clean_mode
                        }
                    _LOGGER.info("Loaded %s presets from map", len(presets))
                    return presets
        except Exception as e:
            _LOGGER.debug("Failed to load presets: %s", e)

        return {}

    async def start_room_clean_with_preset(self, room_ids: List[int]) -> bool:
        """Clean rooms using saved presets from map."""
        try:
            _LOGGER.info("start_room_clean_with_preset called with rooms: %s", room_ids)
            
            dp_id = self._get_dp_id('room_clean', 31)
            if dp_id is None:
                _LOGGER.error("Cannot get DP ID for room_clean")
                return False

            # Get presets from current map (for logging, not for sending)
            presets = await self.get_room_presets()
            _LOGGER.info("Presets loaded: %s", presets)

            # Setup protobuf path
            proto_dir = Path(__file__).parent.parent / "protobuf"
            if str(proto_dir) not in sys.path:
                sys.path.insert(0, str(proto_dir))

            import sweeper_any_pb2 as sweeper_any
            from google.protobuf import any_pb2

            # Create Rooms message
            room_data = sweeper_any.Rooms()
            room_data.room_ids.extend(room_ids)

            # Parameters below are NOT used if map has presets
            # But keep default values
            room_data.fan_level = 2
            room_data.water_level = 2
            room_data.mode = 2

            room_names = [self._get_room_name(room_id) for room_id in room_ids]
            _LOGGER.info("Rooms to clean: %s (IDs: %s)", room_names, room_ids)

            body_any = any_pb2.Any()
            # ВАЖНО: указываем тип явно!
            body_any.Pack(room_data, "type.googleapis.com/sweeper.Rooms")

            serialized = body_any.SerializeToString()
            _LOGGER.debug("RoomAttrs serialized size: %s bytes", len(serialized))

            command_bytes = self._encoder.create_dp_command(dp_id, serialized)
            _LOGGER.debug("Command size: %s bytes", len(command_bytes))

            await self._command_sender.publish_command(command_bytes)
            _LOGGER.info("Room cleaning started for %s (presets from map)", room_names)
            return True

        except Exception as e:
            _LOGGER.error("Error in room cleaning with presets: %s", e, exc_info=True)
            return False
            
    def _get_room_name(self, room_id: int) -> str:
        """Get room name by ID from latest map."""
        if self._map_data:
            rooms = self._map_data.get('room_names', [])
            for room in rooms:
                if room['id'] == room_id:
                    return room['name']
        return f"Room_{room_id}"

    async def zone_clean(self, x1: int, y1: int, x2: int, y2: int, repeats: int = 1) -> bool:
        """Clean a specific zone with coordinates (unified version with origin support)."""
        _LOGGER.info("Zone clean: app(%d,%d)-(%d,%d), repeats=%d", x1, y1, x2, y2, repeats)
        
        dp_id = self._get_dp_id('zone_clean', 32)
        if dp_id is None:
            _LOGGER.error("Cannot get DP ID for zone_clean")
            return False

        map_data = self._map_data
        if not map_data:
            _LOGGER.error("No map data available for zone cleaning")
            return False
        
        # Get origin from map_data (always present, even if (0,0))
        origin_x = map_data.get('origin', {}).get('x', 0)
        origin_y = map_data.get('origin', {}).get('y', 0)
        
        # Use unified coordinate conversion
        from custom_components.neatsvor.liboshome.map.map_utils import calculate_zone_coordinates
        
        robot_x1, robot_y1, robot_x2, robot_y2 = calculate_zone_coordinates(
            x1, y1, x2, y2, origin_x, origin_y
        )
        
        _LOGGER.info("Zone converted: robot(%d,%d)-(%d,%d), origin=(%d,%d)", 
                     robot_x1, robot_y1, robot_x2, robot_y2, origin_x, origin_y)
        
        # Send mode command once (not in loop)
        await self._send_dp_command('mode', 3)
        await asyncio.sleep(0.3)
        
        # Encode with origin=0 (coordinates already converted)
        from custom_components.neatsvor.liboshome.mqtt.zone_encoder import encode_zone_clean_command
        
        command_bytes = await encode_zone_clean_command(
            self._encoder, dp_id,
            robot_x1, robot_y1,
            robot_x2, robot_y2,
            repeats,
            origin_x=0,
            origin_y=0,
            already_scaled=True
        )
        
        await self._command_sender.publish_command(command_bytes)
        _LOGGER.info("Zone cleaning command sent successfully")
        return True
    
    async def multiple_zones_clean(self, zones: List[Tuple[int, int, int, int, int]]) -> bool:
        """Clean multiple zones (unified version with origin support)."""
        _LOGGER.info("Cleaning %s zones", len(zones))

        dp_id = self._get_dp_id('zone_clean', 32)
        if dp_id is None:
            _LOGGER.error("Cannot get DP ID for zone_clean")
            return False

        map_data = self._map_data
        if not map_data:
            _LOGGER.error("No map data available for multiple zone cleaning")
            return False

        origin_x = map_data.get('origin', {}).get('x', 0)
        origin_y = map_data.get('origin', {}).get('y', 0)

        # Convert all zones using unified function
        from custom_components.neatsvor.liboshome.map.map_utils import calculate_zone_coordinates
        
        adjusted_zones = []
        for zone in zones:
            if len(zone) >= 4:
                x1, y1, x2, y2 = zone[:4]
                repeats = zone[4] if len(zone) > 4 else 1
                
                robot_x1, robot_y1, robot_x2, robot_y2 = calculate_zone_coordinates(
                    x1, y1, x2, y2, origin_x, origin_y
                )
                adjusted_zones.append((robot_x1, robot_y1, robot_x2, robot_y2, repeats))
                _LOGGER.debug("Zone converted: (%d,%d)-(%d,%d) -> (%d,%d)-(%d,%d)",
                             x1, y1, x2, y2, robot_x1, robot_y1, robot_x2, robot_y2)
            else:
                _LOGGER.error("Invalid zone format: %s", zone)
                continue

        if not adjusted_zones:
            _LOGGER.error("No valid zones after adjustment")
            return False

        # Send mode command once before all zones
        await self._send_dp_command('mode', 3)
        await asyncio.sleep(0.3)

        # Encode with origin=0 (coordinates already converted)
        from custom_components.neatsvor.liboshome.mqtt.zone_encoder import encode_multiple_zones_command
        
        command_bytes = await encode_multiple_zones_command(
            self._encoder, dp_id, adjusted_zones,
            origin_x=0,
            origin_y=0,
            already_scaled=True
        )
        
        await self._command_sender.publish_command(command_bytes)
        _LOGGER.info("Command for %s zones sent successfully", len(adjusted_zones))
        return True
    
    # ------------------------------------------------------------------
    # Data and statistics
    # ------------------------------------------------------------------

    async def _cache_device_image(self, image_url: str) -> Optional[str]:
        """Download and cache device image."""
        try:
            images_dir = Path(__file__).parent.parent / "images"
            images_dir.mkdir(exist_ok=True, parents=True)

            safe_mac = self.info.mac.replace(':', '_').replace('-', '_')
            image_path = images_dir / f"{safe_mac}.png"

            if image_path.exists():
                _LOGGER.debug("Image already cached: %s", image_path)
                return str(image_path)

            _LOGGER.info("Downloading device image: %s", image_url)
            async with aiohttp.ClientSession() as session:
                async with session.get(image_url) as resp:
                    if resp.status == 200:
                        async with aiofiles.open(image_path, 'wb') as f:
                            await f.write(await resp.read())
                        _LOGGER.info("Image saved: %s", image_path)
                        return str(image_path)
                    else:
                        _LOGGER.warning("Failed to download image: %s", resp.status)
                        return None

        except Exception as e:
            _LOGGER.error("Error caching device image: %s", e)
            return None

    async def load_consumables(self) -> bool:
        """Load consumables information."""
        if not self.rest or not self.info:
            return False

        try:
            total_stats = await self.rest.get_clean_sum(self.info.device_id)
            total_hours = total_stats.get("cleanLength", 0) / 3600 if total_stats else 0
            _LOGGER.debug("Total hours: %s", total_hours)

            consume_data = await self.rest.get_consumables(self.info.device_id)
            _LOGGER.debug("Raw consume data: %s", consume_data)

            if consume_data:
                self.state.sensors.update_consumables(consume_data, total_hours)
                _LOGGER.debug("Loaded consumables: %s", self.state.sensors.consumables)
                return True
        except Exception as e:
            _LOGGER.error("Error loading consumables: %s", e)

        return False

    async def get_cleaning_history(self, limit: int = 20) -> List:
        """Get cleaning history."""
        if not self.clean_history or not self.info:
            return []
        return await self.clean_history.get_clean_history(self.info.device_id, limit)

    async def get_cloud_maps(self, limit: int = 10) -> List:
        """Get list of cloud maps."""
        if not self.cloud_maps or not self.info:
            return []
        return await self.cloud_maps.get_map_list(self.info.device_id, limit)

    # ------------------------------------------------------------------
    # Properties
    # ------------------------------------------------------------------

    @property
    def status(self) -> Dict[str, Any]:
        """Current device state."""
        return {
            'battery': self.state.sensors.battery,
            'status': self.state.sensors.status or "unknown",
            'charging': self.state.sensors.charging if self.state.sensors.charging is not None else False,
            'clean_time': self.state.sensors.clean_time_min,
            'clean_area': self.state.sensors.clean_area_m2,
            'online': self._connected,
            'consumables': self.state.sensors.consumables,
            'water_level': self.state.sensors.water_level
        }

    @property
    def is_connected(self) -> bool:
        """Whether device is connected."""
        return self._connected

    @property
    def is_initialized(self) -> bool:
        """Whether device is initialized."""
        return self._initialized

    @property
    def name(self) -> str:
        """Device name."""
        return self.info.name if self.info else "Unknown"

    @property
    def mac(self) -> str:
        """MAC address."""
        return self.info.mac if self.info else ""

    @property
    def map_base_dir(self) -> Optional[Path]:
        """Базовый каталог карт (заполняется в set_hass)."""
        return self._map_base_dir

    @property
    def map_legacy_active(self) -> bool:
        """Флаг fallback на legacy-каталог (писатель — шаг 3)."""
        return self._map_legacy_active

    # ------------------------------------------------------------------
    # WatchDog
    # ------------------------------------------------------------------

    @property
    def last_message_at(self) -> Optional[datetime]:
        """Время последнего MQTT-сообщения (None, если ещё не было)."""
        if not self.mqtt:
            return None
        ts = self.mqtt.last_message_at
        if ts is None:
            return None
        return datetime.fromtimestamp(ts)

    @property
    def message_count(self) -> int:
        """Сколько сообщений получено от MQTT за всё время."""
        if not self.mqtt:
            return 0
        return self.mqtt.message_count

    @property
    def reconnect_count(self) -> int:
        """Сколько раз WatchDog переподключался."""
        return self._reconnect_count

    @property
    def last_reconnect_at(self) -> Optional[datetime]:
        """Время последнего reconnect от WatchDog."""
        return self._last_reconnect_at

    @property
    def reconnect_in_progress(self) -> bool:
        """Идёт ли сейчас переподключение."""
        return self._reconnect_in_progress

    async def reconnect(self) -> bool:
        """Полный reconnect MQTT + REST."""
        if self._reconnect_in_progress:
            _LOGGER.debug("WatchDog: reconnect already in progress, skip")
            return False

        self._reconnect_in_progress = True
        self._reconnect_count += 1
        self._last_reconnect_at = datetime.now()

        try:
            _LOGGER.warning(
                "WatchDog: full reconnect (attempt %s)",
                self._reconnect_count,
            )

            # initialize() сам делает teardown, если нужно.
            # Не оборачиваем в wait_for: внутри initialize() уже есть
            # таймауты на уровне aiohttp, а _step_mqtt_ping ждёт 15с.
            # Жёсткий wait_for(60s) обрывал бы инициализацию на середине
            # при медленном облаке.
            await asyncio.sleep(2)
            await self.initialize()

            # Сбрасываем счётчики после успешного reconnect
            self._ping_failures = 0
            self._last_ping_ok_at = datetime.now()

            _LOGGER.warning("WatchDog: reconnect successful")
            return True
        except Exception as e:
            _LOGGER.error("WatchDog: reconnect failed: %s", e, exc_info=True)
            return False
        finally:
            self._reconnect_in_progress = False
            
    async def ping(self, timeout: float = 15.0) -> bool:
        """
        Проверка живости MQTT: отправляет request_data([8]) (battery)
        и ждёт, пока обновится battery (или придёт любое DP-сообщение).

        Returns:
            True — связь жива, False — нет.
        """
        # Проверяем и внутренний флаг, и реальное состояние MQTT-клиента.
        # Иначе при «полу-мёртвом» клиенте (TCP отвалился, а _connected ещё True)
        # publish() кинет [code:4] в ERROR-лог.
        if not self._connected or not self._command_sender:
            _LOGGER.debug("WatchDog: ping skipped (not connected)")
            return False
        if self.mqtt is None or not self.mqtt.is_connected:
            _LOGGER.debug("WatchDog: ping skipped (mqtt client not connected)")
            return False

        self._last_ping_at = datetime.now()

        # Запоминаем текущее время последнего сообщения
        before = self.last_message_at

        try:
            await self.request_data([8])
        except Exception as e:
            # code:4 «not connected» — штатная ситуация при обрыве, не ERROR.
            err_str = str(e)
            if "code:4" in err_str or "not currently connected" in err_str:
                _LOGGER.debug("WatchDog: ping skipped (mqtt not connected): %s", e)
            else:
                _LOGGER.debug("WatchDog: ping send error: %s", e)
            return False

        # Ждём, пока придёт ЛЮБОЕ сообщение (battery или другое)
        deadline = datetime.now().timestamp() + timeout
        while datetime.now().timestamp() < deadline:
            await asyncio.sleep(1)
            current = self.last_message_at
            if current is not None and (before is None or current > before):
                self._last_ping_ok_at = datetime.now()
                _LOGGER.debug("WatchDog: ping OK (reply in %.1fs)", 
                            (datetime.now() - self._last_ping_at).total_seconds())
                return True

        _LOGGER.warning("WatchDog: ping timeout after %.0fs", timeout)
        return False

    # ------------------------------------------------------------------
    # Callbacks
    # ------------------------------------------------------------------

    def on_map(self, callback: Callable[[Dict], Awaitable[None]]):
        """Subscribe to map updates."""
        self._map_callbacks.append(callback)
        _LOGGER.debug("Added map callback, total: %s", len(self._map_callbacks))
        return callback

    def on_state(self, callback: Callable[[Dict], Awaitable[None]]):
        """Subscribe to state updates."""
        self._state_callbacks.append(callback)
        return callback

    def on_dp(self, callback: Callable[[List], Awaitable[None]]):
        """Subscribe to DP updates."""
        self._dp_callbacks.append(callback)
        return callback