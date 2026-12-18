# PyWeber CLI

The PyWeber Command Line Interface (CLI) provides tools to create, manage, and run PyWeber applications.

## Installation

The CLI is automatically installed with PyWeber:

```bash
pip install pyweber
```

## Basic Commands

### Check Version

Display the current version of PyWeber:

```bash
pyweber --version
# or
pyweber -v
```

### Update PyWeber

Update to the latest version of PyWeber:

```bash
pyweber --update
# or
pyweber -u
```

## Project Management

### Create a New Project

Create a new PyWeber project with the recommended directory structure:

```bash
pyweber create-new my_project
```

Add the `--with-config` flag to automatically create a configuration file:

```bash
pyweber create-new my_project --with-config
```

This command creates a new project with the following structure:

```
my_project/
├── src/
│   ├── assets/
│   │   └── favicon.ico
│   └── style/
│       └── style.css
├── templates/
│   └── index.html
└── main.py
```

If `--with-config` is specified, it also creates:

```
my_project/
├── .pyweber/
│   └── config.toml
```

### Run a Project

Run a PyWeber application:

```bash
pyweber run
```

By default, this command runs the `main.py` file in the current directory. You can specify a different file:

```bash
pyweber run app.py
```

#### Hot Reload

Enable hot reload during development to automatically refresh the browser when files change:

```bash
pyweber run --reload
```

You can also run with reload mode directly:

```bash
pyweber -r
```

This updates the configuration file to set `reload_mode` to `true`.

**What reloads (1.9.7+):**

| Change | Behaviour |
|--------|-----------|
| `.py` / `.toml` | Re-import project modules, rebuild routes, refresh browser |
| `.html` / `.css` / `.js` | Clear template cache, refresh browser (routes kept) |
| Files under `data/`, `uploads/`, `var/`, DBs, logs, `.venv`, … | Ignored |

Optional config:

```toml
[dev]
ignore_reload_time = 2
reload_ignore_dirs = ["mycache", "exports"]
```

Or `PYWEBER_RELOAD_IGNORE_DIRS=mycache,exports`. Skip heavy modules with `reload_skip_modules` / `PYWEBER_RELOAD_SKIP` (defaults already skip alembic/sqlalchemy/database).

## Configuration Management

### Create Configuration File

Create a configuration file for an existing project:

```bash
pyweber create-config-file
```

You can specify a custom path and filename:

```bash
pyweber create-config-file --config-path .config --config-name settings.toml
```

### Edit Configuration

Edit the project configuration interactively:

```bash
pyweber -e
```

This opens an interactive menu where you can:
- Edit existing fields
- Remove fields
- Remove sections
- Add new fields
- Add new sections

### Add Configuration Section

Add a new section to the configuration file:

```bash
pyweber add-section --section-name database
```

## Database migrations (optional)

!!! tip "Added in 1.6.0"
    Requires `pip install 'pyweber[db]'` (plus a driver extra). Thin wrappers around Alembic.

```bash
pyweber db init                  # alembic.ini + migrations/ (async)
pyweber db revision -m "add users"
pyweber db migrate               # apply all pending migrations
pyweber db upgrade head          # same as migrate (explicit target)
pyweber db downgrade -1
```

See [Database guide](guides/database.md).

## Desktop build

!!! tip "Added in 1.9.2"
    Package a project as a desktop application for the current operating system.

```bash
pip install "pyweber[desktop,build]"
pyweber desktop
pyweber build --project-name MinhaApp
pyweber build --url https://app.exemplo.com
pyweber build --nav-chrome icons
pyweber build --protect native
pyweber build --browser
pyweber build --installer
```

| Option | Purpose |
|--------|---------|
| `--project-name` | Name of the generated application |
| `--entry` | Entry file, default `main.py` |
| `--url` | Open this `https` address instead of the local server |
| `--nav-chrome` | `shortcuts` (default), `icons`, or `bar` — overrides `[build].nav_chrome` |
| `--persist-session` | Keep cookies between launches (off by default) |
| `--protect` | `bytecode` (default) or `native` |
| `--browser` | Open the system browser |
| `--window` | Force the native window |
| `--onefile` | Produce a single executable |
| `--installer` | Also write a per-user Windows Setup/Uninstall (Start Menu + Apps & features) |

`pyweber desktop` accepts `--file`, `--url`, `--browser`, `--project-name`, `--nav-chrome` and `--persist-session`.

See [Desktop applications](guides/desktop.md) for local mode, remote URLs, protection and platform output.

## Dependency Management

### Install Requirements

Install project dependencies defined in the configuration file:

```bash
pyweber install
```

You can specify a custom configuration file path:

```bash
pyweber install --config-file-path custom/path/config.toml
```

## Configuration File Format

PyWeber uses TOML for configuration files. A typical configuration includes:

```toml
[app]
name = "My PyWeber App"
description = "A PyWeber application"
keywords = ["pyweber", "web", "python"]
icon = "src/assets/favicon.ico"
# lang = "pt"   # <html lang> for spellcheck when the template omits it (not UI translation)

[server]
host = "localhost"
port = 8800

[session]
reload_mode = false

[dev]
ignore_reload_time = 2
# reload_ignore_dirs = ["mycache"]

[websocket]
host = "localhost"
port = 8801

[requirements]
packages = ["requests", "pillow"]

[build]
name = "My PyWeber App"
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

## Configuration Types

When adding new configuration fields, you can specify types:

| Type | Format Example |
|------|----------------|
| String | `name str Alex` |
| Integer | `age int 18` |
| Float | `price float 19.99` |
| List | `tags list python flask api` |
| Dictionary | `db dict user:str=admin; port:int=5432` |

## Example Workflows

### Create and Run a New Project

```bash
# Create a new project with configuration
pyweber create-new my_webapp --with-config

# Navigate to the project directory
cd my_webapp

# Run the application with hot reload
pyweber run --reload
```

### Update Configuration and Install Dependencies

```bash
# Edit configuration interactively
pyweber -e

# Install project dependencies
pyweber install
```

### Customize Project Configuration

```bash
# Add a new database section
pyweber add-section --section-name database

# Edit configuration to add database settings
pyweber -e
```

## Troubleshooting

If you encounter issues with the CLI:

1. Ensure you have the latest version of PyWeber installed
2. Check that you're in the correct directory
3. Verify that your project structure follows PyWeber conventions
4. Check the console for error messages