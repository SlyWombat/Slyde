# Memento — notes for Claude sessions

Repo root is this folder; the web UI is in `frontend/` (React + Vite + TypeScript).

## Rules that always hold

- **A merge does not deploy.** Work is done when it is built, deployed, and verified on the
  running service and the real frame. Production details are in the house memory notes.
- **Every user-facing change bumps the `slyde-backend` version, in the same commit, in three
  places:** `packages/slyde-backend/pyproject.toml`,
  `packages/slyde-backend/src/slyde_backend/__init__.py`, and its stanza in `uv.lock`.
- **Never run two pytest sessions at once.** The tests bind the real frame ports on loopback,
  so a second run hangs.
- **Work on `main` only, and commit as the repo's existing `SlyWombat` identity** (see
  `git log`); no git identity is configured here.
- **Script file edits only with a Linux Python.** Windows Python rewrites files as CRLF/cp1252.
- **Be gentle with the real frame:** it serves a new connection only once per ~21 s tick, and
  production Slyde is talking to it too (`docs/protocol.md`).

## Node environment & where to run (machine setup, 2026-09-14)

- **Node 24 LTS** (no `engines` pin). WSL Debian: nvm, `nvm use 24` (default 24.21).
  Windows: `winget install OpenJS.NodeJS.LTS`.
- **Pick one side per checkout — WSL or Windows, never both.** `node_modules` holds
  OS-specific native binaries (esbuild/rollup) and `.bin` links.
- **Never `npm install` from WSL inside the OneDrive folder.** WSL creates Linux
  symlinks in `node_modules/.bin` that OneDrive can't sync (Reason 334) → endless upload
  retries and a OneDrive CPU loop (seen 2026-09-14 in sibling projects).
- **Recommended home:** WSL filesystem, e.g. `~/projects/Memento`. Back up via the git
  remote, not OneDrive.
- Restore deps: `cd frontend && npm ci` (uses `package-lock.json`; never commit
  `node_modules`).
