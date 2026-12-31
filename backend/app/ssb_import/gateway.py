"""The only way out of the closed network: passes bytes to the one configured source.

    python -m app.ssb_import.gateway

The production network has no way to the outside. This small service is in both networks and
connects to the host and port of ``SSB_SOURCE_URL`` and to nothing else. It knows no password.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
from urllib.parse import urlsplit

logger = logging.getLogger(__name__)
PORT = 9036
DEFAULT_PORTS = {"http": 80, "https": 443, "postgresql": 5432, "postgres": 5432}


def address(url: str) -> tuple[str, int] | None:
    """Host and port of the source; None when no network source is configured."""
    u = urlsplit(url)
    if not u.hostname or u.scheme not in DEFAULT_PORTS:
        return None
    return u.hostname, u.port or DEFAULT_PORTS[u.scheme]


async def _copy(a: asyncio.StreamReader, b: asyncio.StreamWriter) -> None:
    with contextlib.suppress(ConnectionError, TimeoutError):
        while data := await a.read(65536):
            b.write(data)
            await b.drain()
    with contextlib.suppress(OSError, RuntimeError):
        b.write_eof()


async def serve(target: tuple[str, int], host: str, port: int) -> asyncio.Server:
    """Forward every connection to ``target``."""

    async def one(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
        try:
            up_r, up_w = await asyncio.wait_for(asyncio.open_connection(*target), 15)
        except (OSError, TimeoutError):
            logger.warning("the source does not answer")
            w.close()
            return
        try:
            await asyncio.gather(_copy(r, up_w), _copy(up_r, w))
        finally:
            up_w.close()
            w.close()

    return await asyncio.start_server(one, host, port)


async def _main() -> None:
    logging.basicConfig(level=logging.INFO)
    target = address(os.environ.get("SSB_SOURCE_URL", ""))
    if target is None:
        logger.info("no network source configured: nothing is forwarded")
        await asyncio.Event().wait()
        return
    server = await serve(target, "0.0.0.0", PORT)
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    asyncio.run(_main())
