import logging
import random
import time
from collections.abc import Callable

import httpx

log = logging.getLogger(__name__)

RETRY_STATUS = {429, 502, 503, 504}


class UpstreamError(RuntimeError):
    def __init__(self, system: str, message: str, status: int | None = None):
        super().__init__(f"{system}: {message}")
        self.system = system
        self.status = status


def send_with_retries(
    client: httpx.Client,
    request: httpx.Request,
    *,
    system: str,
    attempts: int = 5,
    base_delay: float = 1.0,
    sleep: Callable[[float], None] = time.sleep,
) -> httpx.Response:
    """Send a request, retrying on connection errors, 429 and 5xx with jittered backoff.

    4xx other than 429 are returned to the caller unchanged: they are the caller's
    problem (bad credentials, validation), not the network's.
    """
    last_error: str = ""
    for attempt in range(1, attempts + 1):
        try:
            response = client.send(request)
        except httpx.TransportError as exc:
            last_error = f"{type(exc).__name__}: {exc}"
            response = None
        if response is not None and response.status_code not in RETRY_STATUS:
            return response
        if response is not None:
            last_error = f"HTTP {response.status_code}"
        if attempt == attempts:
            break
        delay = base_delay * (2 ** (attempt - 1)) * (0.5 + random.random())
        log.warning(
            "upstream retry",
            extra={
                "system": system,
                "method": request.method,
                "path": request.url.path,
                "attempt": attempt,
                "error": last_error,
                "delay_s": round(delay, 2),
            },
        )
        sleep(delay)
    raise UpstreamError(system, f"gave up after {attempts} attempts ({last_error})")
