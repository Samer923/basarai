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
- Runtime env (via `--env-file backend/.env`): `SUPABASE_URL`, `SUPABASE_SECRET_KEY`, `CLERK_SECRET_KEY`, `CLERK_ISSUER`, `CLERK_AUTHORIZED_PARTIES`, `MCP_RESOURCE_URL`, `MCP_VERIFY_AUDIENCE`, `CLERK_API_URL`
  - `CLERK_SECRET_KEY` is read by Next.js and by the backend (verifies opaque Agent access tokens on `/mcp`)
  - `MCP_RESOURCE_URL` must be the exact public HTTPS URL of `/mcp` (e.g. `https://<host>/mcp`), the same URL registered in Clerk (Agents → MCP servers). The default `http://localhost:3000/mcp` makes production refuse every Agent token and advertise localhost. Its host is also the only public `Host` header `/mcp` answers (DNS-rebinding protection; local hosts are allowed for the Next.js proxy)
  - `MCP_VERIFY_AUDIENCE` stays `true` outside local experiments (the backend logs a warning when it is off)
  - `CLERK_API_URL` defaults to `https://api.clerk.com`
- Clerk OAuth access token format must be **Opaque** (OAuth applications → Settings) so a revoked Agent Connection is refused on its next request; JWT access tokens stay valid until they expire (up to a day)

## Code Review

- CodeRabbit is configured for PR reviews — expect automated review comments on PRs
- Address CodeRabbit feedback in dedicated fix commits (e.g., `fix: address CodeRabbit review feedback`)

## User-visible changes

A change a user can see in Basar (a page, component, style, copy, flow, or a
backend change that alters what the UI shows) is done only when you have tried
it yourself. Tests and type checks prove the code; the recording proves the
change.

1. Open Basar through the `e2e` MCP server (see End-to-end tests), sign in as
   the test user, and use the change the way a user would.
2. Record that walk with `start_recording` / `stop_recording`. Start after
   sign-in and keep API keys off screen: videos are not masked. The file lands
   in `frontend/.e2e/videos/` (gitignored).
3. Put the video in the PR description. GitHub accepts videos only through its
   web editor, so `gh` cannot attach one: upload it in a browser signed in to
   GitHub. Without one, list the video's path under "What it cannot do yet" and
   tell the user the PR still needs it.

## End-to-end tests

[e2e](https://e2e.com) drives the real app in a browser. It lives in `frontend/`:
`e2e.config.ts` and `tests/*.e2e.ts`. Read `frontend/.agents/skills/e2e/SKILL.md`
before writing, running or debugging one.

- `make test-e2e`. Deliberately outside `make test` and `make check`: it needs a
  browser and a live Clerk user, so CI and the pre-commit hook would fail on a
  check they cannot fix.
- The runner starts `next dev` itself (no backend, so `/api` calls fail), or
  reuses one already on port 3000. For the whole app, run `make up` and set
  `E2E_APP_URL=http://localhost:3001`.
- Sign-in uses a Clerk user that exists only for tests. Put
  `E2E_USER_TESTUSER_USERNAME` and `E2E_USER_TESTUSER_PASSWORD` in
  `frontend/.env.local` — `e2e.config.ts` loads that file, because the runner
  reads no env file of its own.
- The test user's email must contain `+clerk_test` (`scripts/setup-e2e-test-user.sh`
  sets it up). Clerk asks every new browser for an emailed code after the
  password; for a `+clerk_test` address it sends none and accepts `424242`,
  which the login test types.
- `agent.act` and `agent.assert` call a model and need `AI_GATEWAY_API_KEY`.
  Locator tests and the `e2e mcp` server (which drives the app live for an
  agent) need none.
- On a fresh machine: `npx @e2e-dev/web install chromium`.
- `npx e2e telemetry disable` turns off the CLI's anonymous usage pings.
