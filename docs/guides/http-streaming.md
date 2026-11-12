# HTTP streaming (API responses)

!!! tip "Added in 1.9"
    `StreamingResponse` streams NDJSON, Server-Sent Events (SSE), or raw bytes over **ASGI** (uvicorn). The built-in development `HttpServer` does not support streaming.

Use this for long-running API work where the client should receive data as it is produced — LLM tokens, progress events, export rows — without buffering the full body in memory.

File **uploads** are separate: see [File streaming](file-streaming.md).

## Requirements

- Serve the app with ASGI, for example:

```bash
uvicorn main:app --host 127.0.0.1 --port 8000
```

- Returning `StreamingResponse` from a route handled by the built-in socket server raises:

  `StreamingResponse requires an ASGI server (e.g. uvicorn)...`

## NDJSON example

```python
import asyncio
import pyweber as pw

app = pw.Pyweber()

@app.route('/events', methods=['GET'])
async def events():
    async def gen():
        for i in range(5):
            yield {'step': i}
            await asyncio.sleep(0.2)
    return pw.StreamingResponse(gen(), media_type='application/x-ndjson')
```

Each `dict` / `list` chunk becomes one JSON line. `bytes` and `str` are written as-is.

## Server-Sent Events (SSE)

```python
@app.route('/sse', methods=['GET'])
async def sse():
    async def gen():
        yield {'event': 'progress', 'data': {'pct': 10}, 'id': '1'}
        yield {'event': 'done', 'data': {'ok': True}}
    return pw.StreamingResponse.sse(gen())
```

`StreamingResponse.sse(...)` sets `Content-Type: text/event-stream`, `Cache-Control: no-cache`, and `X-Accel-Buffering: no` (helpful behind nginx).

Structured dict keys:

| Key | Meaning |
|-----|---------|
| `event` | SSE `event:` field |
| `data` | SSE `data:` (objects/lists are JSON-encoded) |
| `id` | SSE `id:` |
| `retry` | SSE `retry:` (milliseconds) |

A dict **without** those keys is sent as a single `data:` JSON object. Plain strings/bytes become `data:` lines.

## Behaviour notes

- No `Content-Length`. The ASGI adapter sends multiple `http.response.body` messages with `more_body=True`, then a final empty chunk.
- Gzip and ETag are **not** applied to streaming responses.
- If the client disconnects, Pyweber cancels the iterator (`aclose` on async generators).
- Sync and async iterators are both supported. Prefer `async def` generators so the event loop stays responsive between chunks.
- Session / CSRF cookies set for the request are still attached on the response headers before the first chunk.

## ASGI entrypoint

```python
# main.py
import pyweber as pw

app = pw.Pyweber()

@app.route('/sse')
async def sse():
    async def gen():
        yield {'event': 'ping', 'data': 'ok'}
    return pw.StreamingResponse.sse(gen())

# uvicorn main:app  — Pyweber is an ASGI callable (__call__)
```

See [Deployment](deployment.md) for production ASGI setup.
