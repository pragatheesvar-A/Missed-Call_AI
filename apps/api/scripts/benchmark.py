import asyncio
import time

import httpx

API_URL = "http://localhost:8000"


async def measure() -> None:
    async with httpx.AsyncClient(base_url=API_URL, follow_redirects=True) as client:
        # Measure ping
        start = time.perf_counter()
        r = await client.get("/healthz")
        if r.status_code != 200:
            print("API not running on 8000")
            return
        ping_latency = (time.perf_counter() - start) * 1000
        print(f"Healthz: {ping_latency:.2f}ms")

        # Create a demo session or use a static token
        # I need a valid token to test dashboard APIs

        # We can also measure DB queries.


if __name__ == "__main__":
    asyncio.run(measure())
