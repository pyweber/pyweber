# Changelog

This page summarizes recent releases in plain language. For the full history, see [CHANGELOG.md on GitHub](https://github.com/pyweber/pyweber/blob/master/CHANGELOG.md).

Feature pages also use **Added in X.Y** tips — see [Doc conventions](guides/doc-conventions.md). Security policy for old releases: [Supported versions](guides/supported-versions.md).

---

## 1.9.8 — 2026-12-18

### Changed

- Desktop nav chrome shows a three-dot loader on the reload button while a navigation is in progress.

### New

- `[app].lang` for spellcheck language (not translation).
- Opt-in desktop shell update banner via `[build].update_url` (compares `shell_rev`, independent of the app version).
- Packaged desktop config is `desktop.pwb` (sealed), not readable `desktop.json`.
- Installer detects an existing install and offers update/reinstall.
- Installer window uses the Pyweber logo instead of the Tkinter default icon.

## 1.9.7 — 2026-12-17

### Fixed

- Hot reload: template/static edits clear cache; runtime folders ignored; shorter startup grace; optional ignore dirs.

### New

- RFC drafts: mobile shell, Jinja bridge, React/Vite bridge (`docs/rfcs/`).

## 1.9.6 — 2026-12-17

### New

- Desktop can keep login/session cookies between launches (`persist_session` / `--persist-session`; off by default).

## 1.9.5 — 2026-12-17

### New

- Desktop `nav_chrome`: `shortcuts` | `icons` | `bar` (collapsible); CLI `--nav-chrome` on `build` / `desktop`.
- Documents open outside the WebView; optional one-time handoff token for the system browser.

## 1.9.4 — 2026-12-16

### Changed

- Installer UI uses compact modern buttons.
- Remote builds fetch the site favicon; otherwise the Pyweber favicon is packaged.

## 1.9.3 — 2026-12-15

### New

- Remote desktop builds require ownership: `[build].allowed_hosts`, `/.well-known/pyweber-desktop.json`, or `--allow-foreign-url`.
- Window `width` / `height` / `min_*` are configurable under `[build]`.
- `--installer` produces a normal per-user Setup/Uninstall flow (Start Menu, Apps & features, confirmation UI).

### Fixed

- Desktop window size stays within the screen work area and is re-applied after show on Windows.
- `pyweber build --url` no longer bundles local project modules — only a thin remote shell.

## 1.9.2 — 2026-12-14

### New

- **Desktop applications** — `pyweber build` packages a project so it can open on Windows, macOS or Linux without a separate Python install. Local mode serves the app on the computer; a configured URL opens the published app. `pyweber desktop` opens the preview window. See [Desktop applications](guides/desktop.md).
- Optional extras: `pyweber[desktop]`, `pyweber[build]`, `pyweber[build-native]`.
- Packaged modules are compiled, and startup checks an integrity manifest. `--installer` produces a per-user Windows setup program.

## 1.9.1 — 2026-11-30

### Fixed

- Empty `application/json` bodies (and JSON `null`) are treated as `{}`, so GET/API calls that send the JSON content type without a payload no longer return 500. Invalid JSON returns 400.

## 1.9.0 — 2026-11-12

### New

- **`StreamingResponse`** — stream NDJSON, Server-Sent Events (`StreamingResponse.sse`), or raw bytes from API routes over ASGI. Disconnect cancels the generator. Requires uvicorn (or another ASGI server); the built-in HTTP server does not stream ([guide](guides/http-streaming.md))

## 1.8.5 — 2026-10-22

### Security

- Built-in WebSocket frames cannot exceed `max_body_size`
- A reactive session resumes only from the signed `pyweber_sid` cookie, or from the socket that already owns it
- Cookie values are percent-encoded; names and values cannot inject extra `Set-Cookie` headers
- `validate_uploads` requires `allowed_upload_types`. An empty list rejects every upload, including WebSocket file inputs
- An OpenAPI security scheme without a `verify` callback no longer authenticates
- Listening on a public address in development is refused. Production on a public address requires HTTPS or `trust_proxy`. New projects bind `127.0.0.1`
- Handoff tokens are checked (route, expiry, session) before they are consumed
- The CLI no longer runs child processes with `shell=True`

## 1.8.3 — 2026-10-05

### Security

- JSON and other dynamic responses are no longer sent with `Cache-Control: public` — only static files are cached, and a route's own `Cache-Control` is respected
- Returning a `Response` from a route keeps the session / CSRF cookies and anything set with `app.set_cookie`

### New

- `csrf_exempt=True` on routes, plus `csrf_exempt_paths` / `PYWEBER_CSRF_EXEMPT_PATHS` for webhooks and OAuth endpoints ([details](guides/authentication.md#exempting-server-to-server-endpoints))
- Swagger groups routes by section, shows readable summaries, marks `@login_required` routes with a lock, and "Try it out" works with CSRF ([guide](documentation.md#organising-the-swagger-page))

### Fixed

- Redirects no longer fail with 500 when the URL has `state` (OAuth) — or `route` / `method` / `callback` on any page
- Cookie values containing `=` (base64, JWT) are read correctly
- `Template(status_code=400)` returned by a route is sent as 400
- The CLI starts on Windows consoles that are not UTF-8
- The development secret key survives restarts (stored in `.pyweber/dev_secret_key`) and its warning is shown once

## 1.8.2 — 2026-10-03

### Fixed

- Hot reload now picks up changes in every module (nested pages using `from x import y` no longer keep old code)
- One failed reload (e.g. saving mid-edit) no longer stops reloading for the rest of the session; the error is logged
- Editors with atomic save (temp file + rename) trigger the reload
- A `.venv` inside the project folder is no longer reloaded

## 1.8.1 — 2026-10-03

### Fixed

- No more `HTTP Error: 'NoneType' object has no attribute 'partition'` in the log ~5 s after page loads — idle browser preconnect sockets are now closed silently

## 1.8.0 — 2026-10-03

### Changed

- `pyweber[db]` now installs `greenlet` (via `sqlalchemy[asyncio]`), so SQLAlchemy upgrades no longer break async DB apps; a missing `greenlet` gives a clear error at startup ([Database](guides/database.md))

### Fixed

- Cookies keep their `Expires` / `Max-Age` — a missing `;` after `SameSite` made browsers treat login and other cookies as session-only

## 1.7.0 — 2026-09-07

### New

- **`${VAR}` in `config.toml`** — interpolate process env and `.env` (`${VAR:-default}`). `save()` keeps the placeholders so the toml can be committed. See [Environment](environment.md).

### Fixed

- Alembic logging no longer swallows server INFO lines (refresh `env.py` with `pyweber db init`)
- `<textarea>` keeps `content=` and is not pretty-print indented
- `pyweber run` no longer overwrites `config.toml` on every start
- Non-UTF-8 `config.toml` loads via cp1252/Latin-1 instead of erroring

## 1.6.0 — 2026-08-05

### New

- **Optional ORM** — `pyweber[db]`: SQLAlchemy 2 async (`db` / `Model`), Alembic via `pyweber db …` ([guide](guides/database.md))
- **Session backends** — memory (default) or Redis (`pyweber[redis]`) ([guide](guides/session-backends.md))
- **Safe redirects** — relative `/…` or allowlisted hosts for `Window.open` / `to_url` / `launch_url`
- **JS DOM adopt** — `MutationObserver` + `__pyweber_adopt` / `__pyweber_resyncDom` merge browser-injected nodes into the session ([reactivity](guides/reactivity.md))
- Docs: **Added in** badges, deprecation inventory, supported-versions / yank guidance for ≤1.3.1

### Changed

- Static routes resolve in **O(1)**; static paths win over dynamic for the same URL
- **WS sync preserves `self`** — merge-by-uuid + handoff move; `Template.clone` rebinds handlers ([reactivity](guides/reactivity.md))
- EventBook cleaned on session remove; WS `close`/`send` no longer drop coroutines
- `JWTAlgorithms` public import warns (enum-only; prefer `pyjwt` + `pyweber.auth`)

### Fixed

- **Reactive WebSocket** — clicks and `e.update()` work reliably (Form/Input clone, event dispatch, WS validation, WSGI `async for`, session bind before template sync, form `values` with `template: null`, thread-safe `e.update()`, authoritative `setSessionId`)
- **Inline `<script>` / `<style>`** — bodies are not HTML-escaped when `sanitize=True`

### Removed

- `Element.update()` stub — use `e.update()`

### Upgrade tips (1.6)

| Topic | Action |
|-------|--------|
| Install | `pip install -U 'pyweber>=1.6'` |
| ORM / Redis | Optional extras only — core install stays light |
| Custom JS DOM | Prefer `__pyweber_adopt(el)` or leave auto-watch on; set `pyweber-dom-watch=off` if noisy |
| After upgrade | Hard-refresh the browser so `static/js.js` updates |

## 1.5.2 — 2026-08-05

### Fixed

- **Inline `<script>` / `<style>`** — bodies are no longer HTML-escaped when `sanitize=True` (JS/CSS in head/body stay valid). Other tags still escape by default.

## 1.5.0.dev3 — Unreleased

### New

- **Deprecation policy** — warnings for APIs removed in **2.0** ([guide](guides/deprecations.md))
- **Onion middleware** — `@app.middleware` with `(request, call_next)`
- **Flask-style hooks** — `@app.before_request` / `@app.after_request`, plus `add_before_request` / `add_after_request`
- **`pyweber.auth`** — `@login_required`, password hashing, signed login cookie, lightweight **RBAC** (`register_roles`, `@permission_required`) ([guide](guides/authentication.md))
- **Easier `Response`** — `Response.json(...)`, `.text()`, `.html()`, and `content=` / `status=` without wiring every route argument
- **`TestClient`** — in-process HTTP testing (`pyweber.testing`)
- **Ops** — optional rate limit (429), ETag/304 for static files, gzip, upload MIME validation
- **Configurable CSP** — `PYWEBER_CSP` or `[security].csp` (`off` disables the header)
- Redesigned default **404 / 401 / 500** pages

### Changed

- Route params (`int` / `float` / `bool`) are coerced; bad values → **400**
- Docs/OpenAPI auto-disabled in production unless `expose_in_production=True`
- **`WWW-Authenticate` only when you ask** — not on every 401; schemes / `headers=` set it explicitly
- CORS works correctly under uvicorn (header filtering, OPTIONS preflight when origins are whitelisted)
- **Default CSP allows HTTPS CDNs** (Bootstrap, Google Fonts, jsDelivr) — the old `'self'`-only policy blocked remote CSS
- **`include_uuid=False`** means static HTML: no WS script, no handoff (reactivity needs `include_uuid=True`)

### Fixed

- Landing pages with CDN CSS no longer lose Bootstrap/Fonts because of CSP
- **Form POSTs with `Content-Type: …; charset=UTF-8`** — body/`_csrf` parse correctly (`request.media_type`)
- Static pages no longer get a reactive WS client that rewrites the document and breaks layout
- Client never does `document.documentElement.innerHTML = …` on root diffs
- OpenAPI `int | None` on Python 3.10 (`types.UnionType`)
- `safe_join` rejects absolute / drive escapes on Linux

### Upgrade tips (1.5)

| Topic | Action |
|-------|--------|
| Marketing / static HTML | `Template(..., include_uuid=False)` |
| Tighten CSP | `PYWEBER_CSP=...` or `[security] csp = '...'` |
| After upgrade | Restart the server so new response headers load |
| Middleware | Prefer `@app.middleware(request, call_next)` for cross-cutting work |

---

## 1.4.0.dev0 — Unreleased

### Security (breaking)

- **CORS closed by default** — whitelist via `allowed_origins` / `PYWEBER_ALLOWED_ORIGINS`
- **HTML auto-escape on** (`sanitize=True`); use `sanitize=False` only for trusted markup
- **CSRF** on POST/PUT/PATCH/DELETE (disable with `csrf_enabled = false`)
- Signed WebSocket session cookie; path traversal jail; production 500s hide details
- Security headers + configurable `max_body_size` (413 when exceeded)
- `secure_filename()` for uploads

### New

- OpenAPI 3.0 overhaul, security schemes (`HTTPBearer`, `HTTPBasic`, API keys), runtime enforcement
- Pluggable HTML parser (stdlib by default; `pyweber[fast-html]` for lxml)
- Same path, different HTTP methods without overlapping verbs

### Fixed

- String / postponed OpenAPI annotations no longer crash schema generation
- OpenAPI paths include group prefix (`full_route`)

### Upgrade tips (1.4)

| Topic | Action |
|-------|--------|
| Secret | Set a real `session.secret_key` / `PYWEBER_SECRET_KEY` |
| CORS | List browser origins in `allowed_origins` |
| Forms | `Form(method='POST')` gets `_csrf` automatically |
| Raw HTML | `sanitize=False` or build Element trees |

---

## 1.3.0 — June 2026

### New

- **Template Handoff** — reactive pages register the HTTP-rendered template under a one-time token; WebSocket connect reuses it instead of re-running the route handler ([guide](guides/reactivity.md#template-handoff-http--websocket))
- **`allowed_methods` on responses** — HTTP **405** responses include an accurate `Allow` header for the route

### Changed

- **Route visit tracking** — recursion detection is scoped per HTTP request (ContextVar), not shared across the app instance
- **WebSocket open payload** — first connect sends `handoffToken`; later events omit full-page HTML (smaller messages)

### Fixed

- **False `RecursionError`** between sequential requests to the same route or redirect
- **Wrong status for disallowed methods** — unsupported verb on an existing path returns **405**, not **404**
- **Multi-method routes** — one route per path with `methods=['GET', 'POST', 'DELETE']`; use `update_route()` to add verbs (duplicate path registration still raises `RouteAlreadyExistError`)
- Request / cookie isolation between concurrent clients (`ContextVar`)
- Dev reload noise from static assets; offline startup when no network (`get_local_ip` fallback)
- Element child order when mixing `childs`, `content`, and `{{placeholders}}`

---

## 1.2.0 — March 2026

### New

- **Query parameters in routes** — `/login?session={session}` injects query values into handlers ([guide](guides/routing-advanced.md))
- **File streaming** — `app.stream()` for large uploads without blocking the server ([guide](guides/file-streaming.md))
- **Static directories** — restrict static file serving to declared folders via `Pyweber('static')` or `app.static(...)`
- **Child navigation** — `first_child`, `last_child`, `next_child`, `previous_child`, `index`
- **`include_uuid`** — hide internal UUIDs when exporting HTML
- **Mobile QR code** — optional QR when starting the dev server from CLI
- **OpenAPI** — multipart and octet-stream support for API testing

### Changed

- Static files only served from registered asset directories
- `Response.code` removed — use `status_code`

### Fixed

- Recursion error when running under Uvicorn
- CLI `--route` and config `route` ignored on startup
- `None` values on file inputs
- Query params no longer treated as path params in Swagger

---

## 1.1.x — February 2026

### New

- **`e.target` and `e.current_target`** — clearer event targeting (`e.element` deprecated)
- **Input selection API** — `selection_start`, `selection_end`, `focus`, `blur`, `select`, `click`, `scroll_into_view`
- WebSocket port auto-detection (same host/port as HTTP)

### Changed

- **License** — MIT → **Apache License 2.0** (Pyweber Technology)

### Fixed

- Dynamic value rendering in elements
- LocalStorage sync issues
- WebSocket handshake on deployed sites

---

## 1.0.x — Late 2025

### New

- **Template cache** — stable element UUIDs per route/method
- **Unified WebSocket manager** — HTTP and WS on same address
- **Hot reload** for Python modules with project-aware module filtering
- **`getElement` / `getElements`** — replace deprecated `getElementById`, `getElementByClass`, `getElementByUUID`
- **OpenAPI / Swagger** at `/docs`
- **TemplateDiff** — incremental DOM updates over WebSocket
- **Form components** — `InputText`, `InputFile`, `TextArea`, etc.

---

## Documentation updates (2026)

Recent doc improvements (this site):

- [Deprecations](guides/deprecations.md) — SemVer policy through 2.0
- [Environment](environment.md) — `PYWEBER_CSP`, CORS, CSRF, secrets
- [Template Handoff](guides/reactivity.md#template-handoff-http--websocket) — HTTP→WebSocket without re-running handlers
- [Multi-method routing](guides/routing-advanced.md#multiple-http-methods-on-one-path) — GET/POST/DELETE on a single route, 405 behaviour
- [Element model guide](guides/element-model.md) — `childs`, `content`, and `{{placeholders}}`
- [Reactivity guide](guides/reactivity.md) — `e.update()` and sessions
- [Components](guides/components.md) and [file streaming](guides/file-streaming.md)
- [Deployment](guides/deployment.md) — ASGI and production checklist
- Corrected placeholder syntax (`{{uuid}}`, not `{uuid}`)
- Removed references to deprecated element lookup methods

---

## Upgrade tips

| From | Action |
|------|--------|
| `< 1.5` | Restart after upgrade (CSP headers); use `include_uuid=False` for static landings; see tips above |
| `< 1.4` | Set `secret_key`, configure CORS whitelist, expect CSRF on mutating forms |
| `< 1.3.0` | List every HTTP verb on one `@app.route(..., methods=[...])`; use `update_route()` instead of a second route on the same path |
| `< 1.3.0` | No app changes needed for Template Handoff — enabled automatically on reactive HTML pages |
| `< 1.2.0` | Replace `Response.code` with `status_code` |
| `< 1.1.0` | Prefer `e.target` over `e.element` |
| `< 1.0.2` | Use `getElement(by=GetBy.ID, value='...')` instead of `getElementById` |
| Any | Register static dirs with `app.static()` after 1.2.0 |
