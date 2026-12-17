# RFC: Mobile shell (thin WebView client)

**Status:** Draft  
**Target:** Pyweber **2.0** beta (scaffolding); size hygiene continues on **1.9.x**  
**Related:** desktop remote mode, one-time handoff, `persist_session`

## Problem

- PWA / “Add to Home Screen” on **iOS** is unreliable (standalone quirks, storage, push).
- Shipping **CPython inside an APK/IPA** (PyInstaller-style) is too large (~desktop 64MB+) and fragile for stores.
- Teams need a **Flet-like preview path**: install a small test app → point at a running Pyweber URL — without rebuilding a full native stack every time.

## Goals

1. **Thin native shell** (Android first, then iOS) that loads a Pyweber **https** origin in a system WebView.
2. Reuse desktop remote contracts: ownership proof / `allowed_hosts`, optional handoff token, optional session persistence.
3. Keep **business logic on the server** (Python). No Python runtime on the device in v1.
4. Optional **polyglot bridges** only where the OS requires them (permissions, biometrics, share sheet).

## Non-goals (v1)

- Embedding CPython / BeeWare / Briefcase as the default mobile runtime.
- Replacing Pyweber’s reactive model with React Native.
- Full offline-first sync.
- Relying on PWA as the primary distribution channel.

## Architecture

```text
┌─────────────────────────────┐
│  Mobile shell (small)       │
│  Capacitor or WebView app   │
│  - splash / icons           │
│  - deep links               │
│  - optional JS bridges      │
└─────────────┬───────────────┘
              │ https + cookies / handoff
              ▼
┌─────────────────────────────┐
│  Pyweber backend            │
│  (same app as web/desktop)  │
└─────────────────────────────┘
```

| Layer | Language | Responsibility |
| --- | --- | --- |
| Shell UI chrome | Kotlin / Swift / Capacitor (TS) | WebView, store packaging, permissions |
| App UI + domain | Python (Pyweber) | Routes, auth, templates, WS reactivity |
| Heavy native helpers (later) | Rust / Kotlin / Swift | Crypto, background tasks — via bridge |

## Phased delivery

### Phase 0 — Contract (docs + config)

- Document mobile viewport / safe-area / touch expectations for templates.
- `mobile.json` (or `[build.mobile]` in config) fields: `url`, `app_id`, `name`, `icon`, `allowed_hosts`.
- Align with desktop remote ownership (`/.well-known/pyweber-desktop.json` or a shared `pyweber-app.json`).

### Phase 1 — Preview shell

- Official **Pyweber Preview** Android app (internal / sideload): enter URL → WebView.
- Optional QR from `pyweber -r --mobile` (existing mobile QR) deep-links into the preview app.
- Cookie / storage: default **private**; opt-in persist mirroring desktop `persist_session`.

### Phase 2 — `pyweber build --mobile`

- Generate a **Capacitor** (or raw Android) project under `build/mobile/` with branding + start URL.
- Developer opens Android Studio / Xcode for signing and store upload (same “last mile” as Flet, but shell is tiny).

### Phase 3 — Bridges

- Typed JS bridge: `pyweberMobile.share`, `biometric`, `openExternal`.
- Map to desktop `desktop_bridge` patterns where useful (external docs, handoff).

## Size strategy (feeds mobile)

Desktop local builds (~64MB) are mostly **Python + freezer**. Mobile must not inherit that.

| Track | Action |
| --- | --- |
| Desktop 1.9.x | Slim remote shells, PyInstaller excludes, size report |
| Mobile | Shell only (MBs); logic stays on server |
| Optional later | On-device Python only as an advanced / experimental track |

## CLI sketch

```bash
pyweber build --mobile --url https://app.exemplo.com --project-name MinhaApp
pyweber mobile preview   # print QR / open preview instructions
```

## Risks

| Risk | Mitigation |
| --- | --- |
| iOS WebView cookie / ITP | Prefer short-lived server sessions; document `persist_session` limits |
| Mixed content / cleartext | Require https outside localhost |
| Store policy (WebView wrappers) | Real branding, deep links, native affordances — not a naked URL browser |
| Teams expecting “offline Python app” | Document remote-first; local Python-on-device is out of scope for v1 |

## Success metrics

- Preview APK installs and shows a staging Pyweber app without Android Studio for day-to-day QA.
- Generated project builds in Android Studio with only signing config left to the developer.
- Shell artifact size << desktop freeze (order of a few MB + OS WebView).

## Open questions

1. Capacitor vs raw Kotlin WebView template for Phase 2?
2. Single preview app on Play (internal testing) vs only generated projects?
3. Share `pyweber-app.json` well-known with desktop or keep desktop-specific proof?

## Decision log

- **2026-12-17** — Prefer thin WebView shell + remote Pyweber; reject PWA-first and on-device CPython for v1.
