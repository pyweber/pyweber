# RFC: React / Vite bridge (hybrid frontend)

**Status:** Draft  
**Target:** Pyweber **2.0** (docs + conventions first; CLI helpers later)  
**Related:** static files, OpenAPI, mobile/desktop WebView shells, Jinja bridge

## Intent

Let teams use **React (or Vue/Svelte) where the market already does** — complex widgets, design systems, existing SPAs — **without** turning Pyweber into a React framework.

Pyweber keeps:

- Auth, routing, OpenAPI, sessions
- Reactive Python pages where that DX wins
- Desktop / mobile thin WebView shells

React keeps:

- Rich client UI islands or a full SPA under a path prefix

This matches how **Spring Boot + Vite**, **Django + SPA**, and **FastAPI + React** are usually composed: **API/server HTML + built assets**, not JSX-in-Python.

## Non-goals

- JSX → Python codegen or a React runtime inside Pyweber
- Replacing `TemplateDiff` with a React reconciler
- Making SPA the default “Hello World”
- Bundling Node/Vite into the Python package

## Patterns (choose per route)

### A. Static SPA mount (most common)

```text
frontend/          # Vite + React
  dist/            # build output
pyweber app        # API + optional Python pages
```

```python
app = pw.Pyweber('frontend/dist', 'templates')

# API / reactive pages under /api, /admin, …
# SPA fallback: serve index.html for /app/*
```

Convention:

- `pyweber build` / deploy serves `frontend/dist` as static
- Dev: Vite on `:5173` + Pyweber on `:8800` with CORS / proxy documented

### B. Island in a Python page

```html
<!-- templates/shell.html -->
<div id="chart-root"></div>
<script type="module" src="/assets/chart-island.js"></script>
```

Python owns layout, auth, and surrounding reactivity; React mounts into `#chart-root`. Use `include_uuid=False` on shells that must not rewrite the island DOM.

### C. Full remote SPA + Pyweber API only

Desktop/mobile remote URL points at the SPA host; Pyweber is JSON/WS backend only. Same as many Spring backends.

## What we will *not* do

| Idea | Why not |
| --- | --- |
| “React templates” as first-class `.tsx` in `templates/` compiled by Pyweber | Wrong boundary; use Vite |
| Ship `react` / `react-dom` from PyPI | Belongs in the Node project |
| Diff React VDOM over Pyweber WS | Conflicts with Element handoff |

## Polyglot note

TypeScript lives in `frontend/` (Vite). Optional native bridges (mobile shell RFC) stay outside React. Rust/Java only if a native module is required — not for “writing the app in Rust.”

## Phased delivery

1. **Guide** — `docs/guides/frontend-spa.md`: Vite proxy, static mount, island example.
2. **Cookie-cutter layout** — `examples/react_bridge/` with minimal Vite React + Pyweber OpenAPI fetch.
3. **CLI (optional)** — `pyweber create-frontend react` scaffolding (2.0).
4. **Desktop/mobile** — remote shell opens SPA URL; handoff/session docs cross-link.

## Success metrics

- A team can keep an existing React admin and add Pyweber APIs without rewriting UI.
- New users still learn Element reactivity first; SPA is documented as an **addition**.
- No new required runtime dependencies in core.

## Decision log

- **2026-12-17** — Hybrid bridge (static/island/API); not a React template engine inside Pyweber.
