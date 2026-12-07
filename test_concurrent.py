import asyncio
import time
import httpx

URL = "http://localhost:8000/chat/stream"
payload = {"message": "Write a 400-word essay about recursion"}


async def one(name: str, start: float) -> None:
    first = None
    count = 0
    async with httpx.AsyncClient(timeout=60) as c:
        async with c.stream("POST", URL, json=payload) as r:
            async for _ in r.aiter_text():
                count += 1
                if first is None:
                    first = time.perf_counter() - start
    total = time.perf_counter() - start
    print(f"{name}: status {r.status_code} | chunks {count} | first {first} | total {total:.2f}s")


async def main() -> None:
    start = time.perf_counter()
    await asyncio.gather(one("A", start), one("B", start))


asyncio.run(main())
