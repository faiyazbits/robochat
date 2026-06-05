# Polyglot monorepo: pnpm workspace + uv

Robochat is a TypeScript frontend plus a Python backend that must share one
contract (the SSE event protocol) and stand up together locally. We keep both in
a single repo: a **pnpm workspace** governs the Angular app (`apps/web`) and the
shared TS contracts package (`packages/shared-types`), while the Python backend
(`apps/api`) and the embeddings service (`services/embeddings`) are managed by
**uv**. Each toolchain owns its own lockfile; the repo root only carries the pnpm
workspace and shared TS config. We chose this over splitting into separate repos
because the frontend and backend evolve the streaming contract in lockstep, and
over forcing one toolchain onto both languages because pnpm and uv are each the
best-in-class manager for their ecosystem.
