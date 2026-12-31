"""Account-level TTL cache for cloud REST requests (шаг 6).

Прозрачный прокси над REST-клиентом: кэширует whitelisted GET-методы
на 15 минут. Кэш привязан к экземпляру клиента — новый клиент
(новый аккаунт) получает пустой кэш, отдельный сброс не нужен.
"""

import asyncio
import logging
import time
from typing import Any, Dict, Optional, Tuple

_LOGGER = logging.getLogger(__name__)

CACHE_TTL_SECONDS = 15 * 60   # 15 минут
CACHE_MAX_ENTRIES = 64        # страховка от разрастания

# Только чтение облака. Команды, POST и авторизация — мимо кэша.
DEFAULT_CACHED_METHODS = frozenset({
    "get_homes",          # /mis/home/query/infoList
    "get_devices",        # /mis/device/home/device
    "get_consumables",    # /mis/device/query/consume
    "get_clean_records",  # /mis/device/query/clean/record
    "get_clean_sum",      # /mis/device/query/clean/sum
    "get_map_list",       # /mis/device/query/map
})




class CachedRestClient:
    """Прокси над REST-клиентом с TTL-кэшем и in-flight дедупликацией.

    - Методы вне whitelist проходят напрямую: команды и POST не кэшируются.
    - Повторный вызов в пределах TTL отдаёт кэш без сети.
    - Параллельные вызовы одного метода ждут один сетевой запрос.
    """

    def __init__(self, client, ttl: int = CACHE_TTL_SECONDS):
        self._client = client
        self._ttl = ttl
        self._cache: Dict[Tuple, Tuple[float, Any]] = {}
        self._inflight: Dict[Tuple, asyncio.Future] = {}
        self._cached_methods = set(DEFAULT_CACHED_METHODS)

    def __getattr__(self, name: str):
        attr = getattr(self._client, name)
        if name in self._cached_methods and callable(attr):
            return self._make_cached(name, attr)
        return attr

    def _make_cached(self, name: str, orig):
        async def wrapper(*args, **kwargs):
            key = (name, args, tuple(sorted(kwargs.items())))
            now = time.monotonic()

            hit = self._cache.get(key)
            if hit and now - hit[0] < self._ttl:
                _LOGGER.debug("REST cache HIT %s (age %.0fs)", name, now - hit[0])
                return hit[1]

            fut = self._inflight.get(key)
            if fut is not None:
                _LOGGER.debug("REST cache WAIT %s (in-flight)", name)
                return await fut

            fut = asyncio.get_running_loop().create_future()
            self._inflight[key] = fut
            try:
                result = await orig(*args, **kwargs)
            except BaseException as e:
                # Ошибку (включая NeatsvorSessionClosed) не кэшируем — пробрасываем
                if not fut.done():
                    fut.set_exception(e)
                raise
            else:
                self._cache[key] = (now, result)
                self._trim()
                if not fut.done():
                    fut.set_result(result)
                return result
            finally:
                self._inflight.pop(key, None)
        return wrapper

    def _trim(self) -> None:
        while len(self._cache) > CACHE_MAX_ENTRIES:
            oldest = min(self._cache, key=lambda k: self._cache[k][0])
            self._cache.pop(oldest)

    def add_cached_method(self, name: str) -> None:
        self._cached_methods.add(name)

    def invalidate(self, method_name: Optional[str] = None) -> None:
        """Сброс кэша: весь или по методу (например, после уборки — история)."""
        if method_name is None:
            self._cache.clear()
            _LOGGER.info("Request cache: cleared all")
        else:
            dropped = [k for k in self._cache if k[0] == method_name]
            for k in dropped:
                self._cache.pop(k, None)
            _LOGGER.info("Request cache: invalidated %s (%d entries)",
                         method_name, len(dropped))

        # внутренний кэш клиента (для self-вызовов) сбрасываем всегда
        inner_clear = getattr(self._client, "clear_get_cache", None)
        if callable(inner_clear):
            inner_clear()
