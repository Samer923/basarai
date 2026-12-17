# basarai Development Guidelines

Basar is a multi-brand app for generating on-brand social images. Users bring their own OpenAI or Gemini keys.

## Stack

- **Backend**: Python 3.13, FastAPI, Pydantic 2, `supabase-py`, httpx, Pillow, `google-genai`
- **Frontend**: TypeScript 5, Next.js 15 (App Router), React 19, Clerk 7, Tailwind CSS, shadcn/ui conventions, zod
- **Data**: Supabase PostgreSQL, Storage (`brand-assets` bucket) and Vault (provider keys)
- **Auth**: Clerk (not Supabase Auth)

## Project Structure

```text
backend/    FastAPI app and tests
frontend/   Next.js app
supabase/   migrations and config
specs/      archived feature specs (read-only history, see specs/README.md)
```

## Commands

```bash
# Backend
cd backend && pytest && ruff check .

# Frontend
cd frontend && npm run dev
```

## Project Rules

These carry over from the original project constitution and still hold:

- **Brand isolation**: every resource (brand kit, provider key, generation) belongs to exactly one brand, and every brand to exactly one owner. Check brand ownership server-side on every read and write; never trust a brand id from the client.
- **Hard delete**: deleting a brand or generation removes both the database rows and the stored files. No soft delete.
- **Key secrecy**: provider keys live only in Supabase Vault and are referenced by opaque id. Never log them, never return them to the client.
- **Server-side providers**: only the backend calls OpenAI or Gemini, and only through their official endpoints.
- **PNG output**: generated images are stored as PNG.
- **Safe logs**: logs carry request ids and safe metadata only, no keys, tokens or PII.

A feature is done when it works for a brand with no brand kit and with a complete one, with both OpenAI and Gemini, and when any delete it adds removes both rows and stored files.

## Workflow

- Design a feature with `/grill-with-docs`. Domain terms go in `GLOSSARY.md`, and hard-to-reverse decisions go in `docs/adr/` (both created when first needed).
- Track work as GitHub issues (see **Agent skills** below), not as spec folders.
- Name branches by type and topic, for example `feat/agent-mcp-server` or `fix/kit-summary`.

## Agent skills

### Issue tracker

Issues live in GitHub Issues on the fork `Samer923/basarai` (always `gh -R Samer923/basarai`). See `docs/agents/issue-tracker.md`.

### Triage labels

Default vocabulary: `needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: one `GLOSSARY.md` and `docs/adr/` at the repo root. See `docs/agents/domain.md`.

## Supabase

- Remote Supabase only — no local Supabase. Connect via `supabase link --project-ref <ref>`, push migrations with `supabase db push`
- Migrations: `supabase/migrations/`; config: `supabase/config.toml`

### CRITICAL: API Key Migration (2026-03)

Supabase deprecated legacy key names. This project uses the NEW naming:
- **Backend**: `SUPABASE_SECRET_KEY` (was `SUPABASE_SERVICE_ROLE_KEY`) — the only backend key needed for DB, storage, and vault
- **Frontend**: `NEXT_PUBLIC_SUPABASE_URL` stays (next/image remotePatterns for Storage). Do NOT add `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY` — auth is Clerk, not Supabase Auth
- **Removed entirely**: `SUPABASE_ANON_KEY`, `SUPABASE_JWT_SECRET`, `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY` — dead code, do NOT re-add
- **JWT verification**: Clerk session JWTs, RS256 via `PyJWKClient`. Issuer is `CLERK_ISSUER`; JWKS is `{CLERK_ISSUER}/.well-known/jwks.json`. `azp` must be in `CLERK_AUTHORIZED_PARTIES`. Do not use HS256 or a shared secret
- Docs: https://supabase.com/docs/guides/api/api-keys | https://clerk.com/docs/backend-requests/handling/manual-jwt
- `get_user_client()` was deleted (dead code) — only `get_service_client()` exists

## Deployment

- Target platform: Bunny Magic (container hosting)
- Single-container strategy: both frontend (Next.js) and backend (FastAPI) in one image
- HTTPS termination handled by platform; container serves HTTP only
- Docker commands: `make up` (build+run), `make logs`, `make down`, `make health`
- Build args (baked into JS): `NEXT_PUBLIC_SUPABASE_URL`, `NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY`
- Runtime env (via `--env-file backend/.env`): `SUPABASE_URL`, `SUPABASE_SECRET_KEY`, `CLERK_SECRET_KEY`, `CLERK_ISSUER`, `CLERK_AUTHORIZED_PARTIES`

## Code Review

- CodeRabbit is configured for PR reviews — expect automated review comments on PRs
- Address CodeRabbit feedback in dedicated fix commits (e.g., `fix: address CodeRabbit review feedback`)
