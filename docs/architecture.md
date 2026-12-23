# Slyde — Architecture

A self-hosted, **generic** service to manage the photos shown on a Memento Smart Frame, sourcing
images from an **Immich** library, with a modern web UI. Containerized; runs on any Docker host.

> Status: DESIGN (for review). Implementation proceeds in reviewed increments. See `PLAN.md`
> for phase tracking and `protocol.md` for the reverse-engineered device protocol.

> **Design principle — reusable, nothing hardcoded.** This is built for *any* Memento frame
> owner and intended to be published openly. No environment-specific value (frame IP, Immich
> URL/key, hostnames, host paths, deployment topology) appears in shipped code — everything is
> configuration with sensible defaults (12-factor). Our own kdocker/Immich setup appears in this
> doc and in `deploy/` only as **one example deployment**, clearly labelled, never baked in.

## 1. Goals & non-goals
**Goals**
- Browse the Immich library and curate which photos appear on the frame, sourcing photos
  **one-way and read-only** from Immich (see *Read-only contract* below).
- Push/remove photos and organize them into folders on the frame; adjust the display settings the
  protocol exposes today (on/off, shuffle, slide duration, night mode, orientation/portrait,
  rename) using the recovered local protocol. (Per-image reorder and the panel-calibration
  settings — brightness, contrast, away schedule — are recognized by the protocol layer but not
  yet surfaced in the UI.)
- Reflect live frame state (current image, config, albums, thumbnails).
- **Support additional frames over time without ever regressing Memento** — each behind the
  `FrameBackend` abstraction, with its capabilities and image-processing needs made explicit
  (ADR-009), evolving toward one central "frame hub" between Immich and all frames (ADR-010).
- Run as a lightweight container on kdocker (ARM64, tight RAM), managed as a Dockge stack.
- Fully testable without the physical frame, via a faithful **frame emulator**.

**Non-goals (initially)**
- No cloud dependency (the original service is dead; we are LAN-only).
- No re-flashing/firmware mods of the frame. We speak its existing protocol.
- No multi-frame fleet management in v1 (design keeps it possible: frames are addressable by IP/GUID).
- **No writes to Immich, ever.** Slyde never creates, updates, or deletes anything in the
  Immich library — it is a read-only consumer.

**Read-only contract (Immich).** `ImmichClient` issues only HTTP GET, plus one
POST to `/api/search/metadata`: a read that Immich only offers as a POST, and the only way to list an
album's photos on Immich 3 (#84). There are deliberately no create/update/delete methods. Photos flow one direction only —
Immich → frame — and nothing on the frame can propagate back. This is enforced by
`tests/test_immich.py::test_immich_client_is_read_only`, which exercises every public method and
asserts nothing but GETs and that one search is ever issued. Operators are encouraged to use a **read-scoped Immich API
key**; the integration never needs write access.

## 2. Components (monorepo)
```
memento/
├── packages/
│   ├── memento-core/        # Python: protocol client lib (crypto, discovery, control, file)
│   ├── memento-emulator/    # Python: faithful frame server for tests & local dev
│   └── slyde-backend/     # Python/FastAPI: REST API, Immich integration, orchestration
├── frontend/                # React + TS + Vite + Tailwind SPA
├── deploy/                  # Dockerfiles, compose stack for kdocker (Dockge), CI
├── docs/                    # protocol.md, architecture.md, ADRs
└── tests/                   # cross-package integration tests (client <-> emulator)
```
- **memento-core** — pure library, no web deps. Owns the protocol (see `protocol.md`).
  Sync API now; an async variant can wrap it later if needed.
- **memento-emulator** — implements the frame's *server* side of the protocol so the backend
  and core are tested end-to-end (incl. uploads) with zero production risk. Also a dev "virtual
  frame" the real Windows app could even talk to.
- **slyde-backend** — FastAPI. Talks to Immich (REST) and to the frame through a pluggable
  **`FrameBackend`** (selected by `FRAME_BACKEND`: `memento-lan` LAN protocol, `sungale-cloud` cloud
  impersonation, …), so the app isn't tied to one device/transport — see `frame-backends.md`.
  Persists curation/sync state (SQLite). Serves the built SPA as static files (single container).
- **frontend** — SPA. Talks only to the backend REST API.

## 3. Runtime topology (generic)
```
                 Any Docker host on the frame's LAN
  ┌──────────────────────────────────────────────────────┐
  │  slyde-backend container (FastAPI + static SPA)      │
  │     ├── Immich REST  ──► $IMMICH_BASE_URL (configured) │
  │     └── memento-core ──► (LAN) ──► frame (discovered    │
  │                                    or $FRAME_HOST)      │
  └──────────────────────────────────────────────────────┘
```
- The backend reaches the frame on the LAN by **discovery** (UDP broadcast) or an explicit
  `FRAME_HOST`/IP from config. Both supported; neither hardcoded.
- Immich is any reachable instance via `IMMICH_BASE_URL` + `IMMICH_API_KEY`.
- A single small container (API serves the SPA) suits low-memory hosts; nothing assumes a
  particular host, network, or path.

### Example deployment (ours — illustrative only, see `deploy/examples/kdocker/`)
Host **kdocker** (NanoPi M5, ARM64, Dockge stacks at `/data/stacks/<name>/compose.yaml`),
Immich already at `http://immich:2283`, frame on the same LAN. Memory is tight (~1 GB free), so
the single-container design matters here — but none of this is assumed by the code; it's one
filled-in instance of the generic config below.

## 4. Architecture Decision Records (ADRs)
- **ADR-001 Backend = Python/FastAPI.** Reuse the already-validated Python protocol library
  directly; one language for all device code; strong async + test story. (Rejected: Node/TS —
  would require re-implementing the protocol/crypto.)
- **ADR-002 Frontend = React + TS + Vite + Tailwind** (+ shadcn/ui, TanStack Query). Mainstream,
  rich ecosystem, fast modern UI.
- **ADR-003 Ship standard Docker images + a generic Compose file.** The `Dockerfile` and
  `Dockerfile.emulator` build on the host architecture (we build them directly on the ARM64
  kdocker target); a portable `compose.yaml` and an `.env.example` are provided. Automated
  multi-arch (amd64 + arm64) publishing via buildx is a planned addition, not yet wired in CI.
  Orchestrator-specific glue (e.g. our Dockge stack, or a k8s manifest) lives under
  `deploy/examples/` only — the image and compose file assume no particular orchestrator.
- **ADR-004 Single container** (API serves SPA) rather than separate nginx — minimizes the
  memory footprint on the 4 GB NanoPi. A reverse proxy is unnecessary on the LAN; external
  exposure (if ever) goes through the existing Cloudflare Tunnel like other services.
- **ADR-005 Persistence = SQLite** (file on a bind-mounted volume). Curation state, sync log,
  frame registry. No separate DB container (memory budget). Migratable to Postgres later.
- **ADR-006 Immich access = REST API + API key**, supplied entirely by config
  (`IMMICH_BASE_URL`, `IMMICH_API_KEY`). No instance/URL/key is embedded. (Our example sources
  the key from kdocker's `/data/slyclaw/immich_auto_album/.env`, but that's deployment glue, not code.)
- **ADR-007 Emulator is a first-class, supported artifact** (not a test fixture afterthought):
  it has its own package, CLI, and compose service, and is the default target in dev/CI.
- **ADR-008 12-factor configuration, nothing hardcoded.** All runtime values come from env
  (Pydantic `BaseSettings`) with documented defaults; config is validated at startup. Frame
  target, Immich, DB path, bind address/port, canvas size, sync interval — all configurable.
  Shipped code contains no environment-specific constants. An `.env.example` documents every key.
- **ADR-009 Multi-frame by design; the Memento frame is always supported (RULE).** Memento
  Manager is a *frame-revival toolkit*, not a single-device app. Two standing rules:
  1. **The Memento LAN protocol is a first-class, permanently-supported target.** Adding support
     for other frames must never regress it. This is guarded by the emulator + integration suite
     and the `memento-lan` backend conformance test (`tests/test_backends.py`,
     `tests/test_integration.py`) — they run in CI on every change.
  2. **Every new frame is added behind the `FrameBackend` abstraction** (see `frame-backends.md`),
     never by special-casing the core. The architecture must let a contributor add a frame without
     touching the manager, UI, or sync engine.

  Each frame declares two kinds of frame-specific needs, made explicit (not implicit) so the
  pipeline can adapt and so we *understand what each frame requires*:
  - **Capabilities** — `FrameCapabilities` (transport, discovery, albums, thumbnails, upload,
    delete, ota): what the frame *can do*.
  - **Processing profile** — how images must be prepared for that panel. This grows out of the
    existing per-frame canvas + `FRAME_FIT` work: the Memento LCD needs resolution/aspect fitting;
    the **e-ink (Aluratek/Sungale Spectra-6) frame needs the same kind of reformatting plus palette
    mapping + dithering** to its limited color set. Processing is a property *of the frame*, looked
    up per target — never assumed global. (Tracked: the e-ink pipeline is issue #11.)
- **ADR-010 (direction) A central "frame hub" between Immich and the frames.** As we support more
  frames — especially cloud frames we impersonate (Sungale) and remote ones — the manager evolves
  toward a **single smart server that sits between Immich (read-only source) and every frame**,
  speaking each frame's backend on the far side and presenting one library/curation/scheduling/OTA
  plane on the near side. Goal: a world-class hub — per-frame rendering, scheduling, health/OTA,
  and a clean contributor path for new frames — so any frame, dead or alive, can be driven from one
  place. This is the north star the `FrameBackend` abstraction is building toward. (Tracked as an
  epic; the per-frame processing profile and the Sungale cloud backend are the first steps.) The
  framework design — including the **connected vs served** interaction split that cloud frames need
  — is in `framework-design.md`.

- **ADR-011 The interlude conductor: to insert anything between photos, Slyde must own the
  cursor.** A Memento frame runs its slideshow itself, on its own timer, and emits no "picture
  changed" event — so there is no hook to insert a recurring non-photo image (a clock, a weather
  board) into. The design (#70) is therefore: while an interlude is engaged, **park the frame's own
  slide timer** (`ChangePictureDuration` at the protocol's "never", 2419200s — the top rung of the
  official app's own picker) and drive every transition explicitly with `DisplayImage`. Two rules
  fall out and are load-bearing:
  1. **Resume by name, never by `next_image`.** The frame computes "next" by looking the *currently
     displayed* filename up in its current album; from a non-member file (an interlude buffer) that
     lookup misses and the rotation restarts at photo 0. Position is Slyde's state, so the frame's
     own shuffle is turned off while engaged (it would fight the cursor) and restored after.
  2. **No image means stand down, not pause.** Because parking makes Slyde responsible for the
     slideshow, any time there is nothing to show — the image was removed, the URL is down, the
     panel is off, no photos are delivered — the conductor restores the frame's slide time and
     shuffle, leaves a real photo on screen, and lets the frame run itself. Durable `engaged` +
     `saved_*` state in the store lets a restart restore a frame a crash left parked.
  3. **The park is finite, so the frame's own timer is the dead-man switch.** Measured live on
     fw 6.02: `DisplayImage` *re-arms* the frame's countdown, and the frame honours arbitrary
     second values (the app's 15-rung picker is only its UI) — see `protocol.md`. So the timer is
     parked a little beyond the conductor's own cadence rather than at "never": Slyde's transitions
     keep re-arming it, but if the process dies the frame resumes its own slideshow unaided. The
     durable restore state in rule 2 remains the belt to this braces (and `INTERLUDE_PARK_SECONDS`
     can pin the old "never" behaviour).

  The image comes from an `InterludeSource`; the shipped `file` source means **any separate process
  can drive the display by writing a file**, and `rm` of that file is the off switch. Reserved
  on-frame filenames (`naming.is_reserved_dest`) keep the buffers out of the Library, out of frame
  previews, and out of prune candidates. Gated by `FrameCapabilities.interludes`, never by a
  colour-model check in the engine (ADR-009 rule 2). See `docs/interlude.md`.

## 5. Image pipeline (Immich → frame)
The frame canvas is **3240×2160 landscape** (portrait variant exists). Immich originals must be
transformed before upload:
1. Fetch original/derivative from Immich (`/api/assets/{id}/original` or thumbnail).
2. Fit to 3240×2160 per `FRAME_FIT` — `contain` (solid bars), `cover` (crop), `blur` (blurred
   sides), or `smart` (crop near-aspect, blur-fill portraits, the default).
3. Apply EXIF orientation; output JPEG (frame stores `.jpg`).
4. Upload via `WriteFile` (control 2017 + raw bytes 2018), then frame generates its thumbnail.
Transformations use Pillow. Frame upload is idempotent by destination filename; we track a
content hash to avoid re-uploading unchanged assets.

## 6. Testing strategy
- **Unit** (pytest): crypto round-trips & known-answer tests; framing/parse; image pipeline.
- **Integration** (pytest): backend + memento-core against **memento-emulator** in-process —
  discover, connect, get config, **upload**, list albums, change settings. No real frame.
- **Contract**: emulator validated against captured real-frame responses (golden fixtures from
  the live 6.02 frame) so it stays faithful.
- **Frontend**: `tsc --noEmit` typecheck, ESLint, and a production `vite build` (also run during
  the Docker image build). Component/e2e suites (vitest/Playwright) are a planned addition.
- **CI** (GitHub Actions): ruff (lint + format) + mypy (strict) + pytest with coverage. Frontend
  build and image publishing are not yet in CI (built locally / in the Docker image stage).

## 7. Quality gates
- Python: `ruff` (lint+format), `mypy --strict` on core/backend, `pytest` w/ coverage.
- TS: ESLint, `tsc --noEmit`, `vite build`.
- `pre-commit` hooks; Conventional Commits; PR-based review.

## 8. Security notes
- The frame returns Wi-Fi SSID/password in cleartext over the LAN (firmware weakness). The
  backend must never log or surface these. Treat all frame config as sensitive.
- Secrets (Immich API key, frame GUIDs) via env/secret files, never committed. `.env` gitignored.
- Backend binds to the LAN; any external exposure is the operator's choice (reverse proxy /
  tunnel), out of scope for the app itself.

## 9. Configuration (the only place deployment values live)
All via env (Pydantic `BaseSettings`), documented in `.env.example`. Representative keys:

| Key | Default | Purpose |
|-----|---------|---------|
| `FRAME_HOST` | _(empty → discover)_ | Explicit frame IP/host; empty enables UDP discovery |
| `FRAME_HOSTS` | _(empty)_ | Comma-separated extra hosts to always list in the picker (e.g. an emulator) |
| `FRAME_DISCOVERY` | `true` | Enable UDP broadcast discovery when no host is set |
| `FRAME_CANVAS` | `3240x2160` | Fallback image size `WxH`; normally the frame's reported Width/Height is used |
| `FRAME_FIT` | `smart` | Off-aspect fit: `contain`\|`cover`\|`blur`\|`smart` (crop near, blur-fill far) |
| `FRAME_CROP_TOLERANCE` | `0.12` | Smart mode: crop if ≤ this fraction of the long edge is lost |
| `IMMICH_BASE_URL` | _(required)_ | Immich instance base URL |
| `IMMICH_API_KEY` | _(required, secret)_ | Immich API key |
| `IMMICH_ASSET_SIZE` | `preview` | Source fetched from Immich (`thumbnail`/`preview` or `original`) |
| `SYNC_INTERVAL_MINUTES` | `15` | How often kept-in-sync albums re-mirror (`0` disables the scheduler) |
| `FIRMWARE_REPO` | _(empty)_ | GitHub `owner/repo` whose releases hold soft-frame update bundles |
| `FIRMWARE_TRACK` | `memento-softframe` | Release-asset prefix / device track to update |
| `FIRMWARE_GITHUB_TOKEN` | _(empty)_ | Token for release checks; only needed if `FIRMWARE_REPO` is private |
| `MANAGER_BASE_URL` | _(derived)_ | Frame-reachable base URL of the manager (for update serve URLs) |
| `DATABASE_URL` | `sqlite:///./memento.db` | State store (`/data/memento.db` in the image) |
| `CACHE_DIR` | `./cache` | Prepared-image / preview / interlude cache (`/data/cache` in the image) |
| `BIND_HOST` / `BIND_PORT` | `0.0.0.0` / `8080` | API + SPA bind |
| `STATIC_DIR` | _(empty)_ | Built SPA directory to serve (set in the image) |
| `LOG_LEVEL` | `INFO` | Logging |
| `SLYDE_UID` / `SLYDE_GID` | `1000` / `1000` | Compose only: the uid:gid the container runs as (`user:`) |

The image runs under any uid: it writes only under `/data`, sets `HOME=/tmp`, and needs no
`/etc/passwd` entry — so the host can run it as a dedicated service account.

Secrets are never logged. Frame Wi-Fi credentials returned by the device are never persisted or
exposed by the API.

## 10. Open questions
- Curation model: mirror an Immich album → frame, or hand-pick a "frame playlist"? (Leaning:
  pick one or more Immich albums to sync, plus manual add/remove.)
- Do we manage multiple frames now or later? (Design allows later.)
- Sync trigger: on-demand from UI, scheduled, or Immich webhook? (Start: on-demand + scheduled.)
