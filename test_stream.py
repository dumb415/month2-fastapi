import time
import httpx

URL = "http://localhost:8000/chat/stream"
payload = {"message": "Write a 400-word essay about recursion"}   # longer output makes a live stream vs. a burst obvious
start = time.perf_counter()
count = 0

with httpx.stream("POST", URL, json=payload, timeout=60) as r:
    for chunk in r.iter_text():
        count += 1
        elapsed = time.perf_counter() - start
        print(f"{elapsed:5.2f}s  chunk {count}: {chunk!r}")

print(f"\n{count} chunks total")
