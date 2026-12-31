"""Map message handler for MQTT."""

import asyncio
import logging
from typing import Optional, Tuple
from custom_components.neatsvor.liboshome.map.map_decoder import MapDecoder

_LOGGER = logging.getLogger(__name__)


class MapMessageHandler:
    """Handler for MAP_* and MAP_UNZIP_* topics."""

    def __init__(self, mac: str):
        """Initialize map handler."""
        self.mac = mac
        self.decoder = MapDecoder()
        # (device_id, base_dir, legacy_active) — выдаёт устройство
        self._dump_ctx: Optional[Tuple] = None

    def set_dump_context(self, device_id, base_dir, legacy_active: bool = False):
        """Раздать контекст дампа (вызывается из устройства/роутера)."""
        self._dump_ctx = (device_id, base_dir, legacy_active)

    async def parse(self, payload: bytes) -> dict:
        """Main method: parse payload -> return dict with map."""
        _LOGGER.debug("Processing map, MAC: %s", self.mac)
        try:
            result = await asyncio.to_thread(self.decoder.decode_mqtt_map, payload)
            _LOGGER.info("Successfully decoded map: %sx%s",
                         result.get('width', 0), result.get('height', 0))

            # === DEBUG DUMP ===
            if self._dump_ctx is not None:
                try:
                    from custom_components.neatsvor.liboshome.map.map_utils import MapDebugDumper
                    device_id, base_dir, legacy_active = self._dump_ctx
                    await asyncio.to_thread(
                        MapDebugDumper.dump, result, "realtime", "live",
                        device_id=device_id, base_dir=base_dir,
                        legacy_active=legacy_active,
                    )
                except Exception as e:
                    # Дамп — отладка: не должен ронять обработку карты
                    _LOGGER.warning("Debug dump failed (map processing continues): %s", e)
            else:
                _LOGGER.warning("Dump context not set, skipping debug dump")
            # === /DEBUG DUMP ===

            return result
        except Exception as e:
            _LOGGER.error("Error decoding map: %s", e)
            raise
