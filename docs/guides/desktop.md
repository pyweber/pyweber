# Desktop applications

!!! tip "Added in 1.9.2"
    `pyweber build` packages a project for Windows, macOS and Linux. `pyweber desktop` opens the preview window.

!!! tip "Changed in 1.9.3"
    Remote (`--url`) builds ship a thin window shell only — local project modules are not included. Ownership checks require `allowed_hosts`, a well-known proof file, or `--allow-foreign-url`.

!!! tip "Changed in 1.9.4"
    Compact installer UI; remote builds fetch the site favicon (fallback: Pyweber favicon).

!!! tip "Added in 1.9.5"
    Configurable nav chrome (`shortcuts` / `icons` / `bar`), documents open externally, optional one-time browser handoff token.

Pyweber can package a project so it opens on a computer without requiring the user to install Python. The build runs on the target system: Windows produces the Windows application, macOS produces the macOS bundle, and Linux produces the Linux folder.

The output is written to `dist/`. Close a running copy of the application before building it again.

## Install

```bash
pip install "pyweber[desktop,build]"
```

Native protection also needs a C compiler and:

```bash
pip install "pyweber[build-native]"
```

## Preview

```bash
pyweber desktop
pyweber desktop --browser
pyweber desktop --file main.py
pyweber desktop --url https://app.exemplo.com
```

`--file` selects the entry module. `--project-name` sets the window title.

## Build

```bash
pyweber build --project-name MinhaApp
pyweber build --url https://app.exemplo.com
pyweber build --protect native
pyweber build --browser
pyweber build --installer
pyweber build --onefile
pyweber build --entry main.py
pyweber build --window
```

Local mode is the default. The executable starts the Pyweber server on `127.0.0.1`, on a free port, and opens the interface in a native window. When `[build].url` or `--url` is set, the window opens that remote address instead and **does not package** the Python modules from the current project — only the launcher, icon and sealed `desktop.pwb`.

`--browser` opens the system browser. `--window` forces the native window.

## Configuration

```toml
[build]
name = "MinhaApp"
entry = "main.py"
mode = "local"
url = ""
window = true
width = 1200
height = 800
min_width = 640
min_height = 420
allowed_hosts = ["app.exemplo.com"]
verify_remote = false
nav_chrome = "shortcuts"
persist_session = false
version = "1.0.0"
# update_url = "https://app.exemplo.com/.well-known/pyweber-app.json"

publisher = "A Sua Empresa"
icon = "src/assets/favicon.ico"
include = ["templates", "src", ".pyweber"]
protect = "bytecode"
onefile = false
```

`width` and `height` set the opening size. The window is centered in the screen work area and never opens larger than the usable desktop (taskbar excluded). On Windows, the size is re-applied after show so DPI scaling cannot ignore the height.

### Navigation chrome (`nav_chrome`)

!!! tip "Changed in 1.9.8"
    While a navigation is in flight, the reload control becomes a three-dot loader.

| Value | Behaviour |
| --- | --- |
| `shortcuts` (default) | Only `Alt+←/→` (macOS `⌘[` / `⌘]` ) and mouse back/forward buttons |
| `icons` | Floating icon cluster (back / forward / home / reload), edge-peek when collapsed |
| `bar` | Thin top bar, collapsible to a handle |

Set in `[build].nav_chrome` or on the CLI (`pyweber build --nav-chrome icons`, `pyweber desktop --nav-chrome bar`). The CLI flag overrides the config for that run. Shortcuts always work in every mode. Chrome is injected in a Shadow DOM so it does not fight the app CSS. While a navigation is in flight (reload, back, forward, home, or a page change), the reload control becomes a three-dot loader so the click is acknowledged before the next route paints.

### Session persistence

!!! tip "Added in 1.9.6"
    Opt-in session persistence for desktop WebViews.

By default the desktop WebView runs in **private mode** (cookies cleared on close). Enable persistence with `[build].persist_session = true` or `pyweber build --persist-session` / `pyweber desktop --persist-session`. Data is stored under the per-user app folder (`…/<AppName>/webview`). Local apps then also reuse a saved loopback port so cookies stay bound to the same origin. Cookie lifetime still follows what your server sets (`Max-Age` / `Expires`).

### Packaged config (`desktop.pwb`)

Build no longer writes a readable `desktop.json` into the package. Runtime settings (`nav_chrome`, `update_url`, `shell_rev`, …) live in **`desktop.pwb`**: a compressed, HMAC-sealed blob. Opening it in Notepad does not show the values. If the file is edited or truncated, the app refuses to start. This stops casual edits; it is not a substitute for OS permissions. Older installs that still have `desktop.json` continue to load.

`[build].version` remains the **product** version (it can stay `1.0.0`). The window identity is **`shell_rev`**, computed at build time from the Pyweber version plus chrome/size/session flags. Changing nav chrome or persist settings produces a new `shell_rev` even when the app version does not move. A new installer is still required — the shell is frozen into the package.

### Shell updates (opt-in)

When you change the **desktop shell**, rebuild and publish a new Setup, then point `[build].update_url` at a JSON file you host:

```json
{
  "version": "1.0.0",
  "shell_rev": "1.9.8.2.a1b2c3d4e5f6",
  "download_url": "https://cdn.exemplo.com/MinhaApp-Setup.exe",
  "notes": "Barra de navegação"
}
```

`pyweber build` prints `shell_rev …` — publish that value (it changes whenever the window structure changes). On start, if the remote `shell_rev` differs from the packaged one, the window shows a banner with **Atualizar** (opens the download) and **Mais tarde**. If the JSON has no `shell_rev`, the check falls back to comparing `version` with `[build].version`. This is not an auto-installer and does not update the remote/web app content.

The Setup program detects an existing install: first run says **Instalar**; a newer shell or app version says **Atualizar**; the same versions say **Reinstalar**.

### Documents and external links

PDF and Office/OpenDocument links open in the **system browser** (or default app), not inside the WebView — so the app page is not replaced.

### One-time browser handoff (opt-in)

When the desktop shell opens an external URL, it tries:

`POST /_pyweber/desktop/handoff` with the WebView session cookies and `{ "url": "...", "purpose": "external_open" }`.

Success response: `{ "token": "<opaque>", "expires_in": 60 }` — **single use**, short TTL. The browser opens `url?pyweber_desktop_token=...`. The server must redeem once (local apps: `GET /_pyweber/desktop/handoff/redeem?token=...`), set the session cookie, and redirect to a clean URL. Reusing the token fails. If mint fails (404/timeout), the URL opens without a token (user may need to sign in again).

## Remote URL ownership

Remote builds refuse URLs that are not clearly yours:

1. Put the domain in `[build].allowed_hosts` (subdomains of a listed parent are accepted), or
2. Publish `/.well-known/pyweber-desktop.json` on that origin:

```json
{
  "pyweber_desktop": true,
  "name": "MinhaApp"
}
```

If `allowed_hosts` is empty, the well-known file is required. If `allowed_hosts` is set, that list is enough unless `verify_remote = true` (then both checks run). For a deliberate exception: `pyweber build --url … --allow-foreign-url`.

## Protection

Packaged project modules are compiled and the readable `.py` files are not left as the distribution format. `protect = "bytecode"` stores optimized bytecode. `protect = "native"` compiles project modules with Nuitka before freezing.

An integrity manifest records SHA-256 hashes of the protected modules. Startup stops if a listed file is missing or changed.

Code that runs on the user's machine can still be analysed. Protection raises the cost of reading and changing the program. Production secrets and sensitive rules belong on the server. Remote mode keeps that logic off the installed machine.

HTML, CSS and JavaScript sent to the window remain readable. Do not place secrets in templates, packaged config or JavaScript.

On first local start, the session key is created and stored in the user data directory.

## Platforms

| System | Window | Output |
| --- | --- | --- |
| Windows | WebView2 | Folder with the executable. `--installer` writes a per-user setup program. |
| macOS | WKWebView | `.app` bundle. Signing and notarization are a manual step. |
| Linux | Qt WebEngine via `pywebview[qt]` | Executable folder |

The native window uses the system web engine through pywebview. The same interface can also open in the system browser.

## Windows installer and uninstaller

```bash
pyweber build --installer
pyweber build --url https://app.exemplo.com --installer --project-name MinhaApp
```

This produces `dist/MinhaApp-Setup.exe` in addition to the app folder. The Setup:

- installs under `%LOCALAPPDATA%\Programs\<nome>` (no admin rights)
- creates **Start Menu** and optional **Desktop** shortcuts
- registers the app in **Settings → Apps** (Add/Remove Programs)
- copies itself into the install folder so uninstall works later

Uninstall options:

- Settings → Apps → MinhaApp → Uninstall
- Start Menu → **Desinstalar MinhaApp**
- `MinhaApp-Setup.exe --desinstalar` (UI confirmation) or `--desinstalar --silencioso`

Optional metadata in config:

```toml
[build]
name = "MinhaApp"
version = "1.2.0"
publisher = "A Sua Empresa"
icon = "src/assets/favicon.ico"
```

Icon order *(1.9.4)*: configured `[build].icon` → for remote builds, favicon from the site → bundled Pyweber favicon.

## Mobile

Android and iOS are not produced by this build. The practical path is remote mode: a WebView shell or a PWA opens the published address.
