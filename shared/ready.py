# SPDX-License-Identifier: Apache-2.0
"""Worker dependency readiness for Kubernetes exec probes."""

import asyncio
from .deployment import attested
from .config import connect_db, connect_temporal


async def healthy(pool, client):
    async with asyncio.timeout(4):
        await attested(pool, client)
        return await client.service_client.check_health()


async def main():
    pool = await connect_db()
    try:
        if not await healthy(pool, await connect_temporal()):
            raise SystemExit(1)
    finally:
        await pool.close()


if __name__ == "__main__":
    asyncio.run(main())
