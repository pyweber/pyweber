# Desktop applications

!!! tip "Added in 1.9.2"
    `pyweber build` packages a project for Windows, macOS and Linux. `pyweber desktop` opens the preview window.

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

Local mode is the default. The executable starts the Pyweber server on `127.0.0.1`, on a free port, and opens the interface in a native window. When `[build].url` or `--url` is set, the window opens that remote address instead.

`--browser` opens the system browser. `--window` forces the native window.

## Configuration

```toml
[build]
name = "MinhaApp"
entry = "main.py"
mode = "local"
url = ""
window = true
icon = "src/assets/favicon.ico"
include = ["templates", "src", ".pyweber"]
protect = "bytecode"
onefile = false
```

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

## Mobile

Android and iOS are not produced by this build. The practical path is remote mode: a WebView shell or a PWA opens the published address.
