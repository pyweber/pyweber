# RFC: Jinja2 bridge (optional template engine)

**Status:** Draft  
**Target:** Pyweber **2.0** (additive extra); docs can land earlier  
**Related:** Element/`Template` reactivity, `Response.html`

## Intent

Add **market-familiar** Jinja2 support for teams coming from Flask/Django/FastAPI — **without** replacing Pyweber’s nature (Python DOM + WebSocket diff).

Jinja is a **bridge** for:

- Marketing / docs / email HTML
- Pages that do not need live `e.update()`
- Gradual migration of existing Jinja templates into a Pyweber project

Reactive dashboards, forms, and components stay on **`Template` / `Element`**.

## Non-goals

- Making Jinja the primary reactive engine
- Diffing Jinja output over WebSocket as if it were an Element tree
- Bundling Jinja in the core install (keep core thin → `pyweber[jinja]`)

## Proposed API (sketch)

```python
# Optional extra: pip install "pyweber[jinja]"
from pyweber.jinja import JinjaTemplates

templates = JinjaTemplates('templates/jinja')

@app.route('/about')
def about():
    # Returns HTML Response — no reactive handoff required
    return templates.render('about.html', title='About')

@app.route('/invoice/{id}')
def invoice(id: int):
    html = templates.render_string('<h1>{{ name }}</h1>', name='Acme')
    return pw.Response(content=html, content_type=ContentTypes.html)
```

Optional escape hatch into the Element world (explicit, not default):

```python
# One-shot parse for rare cases — still not a live Jinja tree
return pw.Template(templates.render('shell.html', **ctx), include_uuid=False)
```

## Behaviour

| Concern | Decision |
| --- | --- |
| Inheritance / macros / filters | Native Jinja2 |
| Autoescape | On by default |
| Reactivity / `e.update()` | **Not** supported on Jinja responses |
| Static files | Existing `StaticFiles` / `/_pyweber/static/` |
| Package | `pyweber[jinja]` → depends on `jinja2` |

## Compatibility with other frameworks

| Pattern | Mapping |
| --- | --- |
| Flask `render_template` | `JinjaTemplates.render` |
| FastAPI Jinja2Templates | Same mental model; return `Response` or raw HTML string |
| Django DTL | Not emulated — document “use Jinja or Element layouts” |

## Phased delivery

1. **Docs** — formalize the DIY snippet already in `docs/core/pyweber.md` as a supported pattern.
2. **`pyweber.jinja.JinjaTemplates`** — thin wrapper (loader, env, render helpers).
3. **Tests + example** — `examples/jinja_bridge/`.
4. Later: optional Element **layouts/partials** (separate RFC) so people who want inheritance *and* reactivity do not need Jinja for that.

## Success metrics

- A Flask-style marketing site can share a Pyweber process with a reactive `/app` area.
- No regression in Template Handoff / Diff for Element pages.
- Core install size unchanged without the extra.

## Decision log

- **2026-12-17** — Bridge only; do not make Jinja the reactive core.
