import { existsSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import type { E2EConfig } from 'e2e'
import { web } from '@e2e-dev/web'
import { gateway } from 'ai'

// e2e reads CI the same way: unset, '', '0', and 'false' mean a local run.
const ci = !['', '0', 'false'].includes(process.env.CI?.trim().toLowerCase() ?? '')

// The runner loads no env file of its own, so the test user's credentials would
// be invisible to it. They live in .env.local beside the Clerk keys, so the
// frontend keeps one gitignored secrets file. See .env.local.example.
const envFile = fileURLToPath(new URL('.env.local', import.meta.url))
if (existsSync(envFile)) process.loadEnvFile(envFile)

// E2E_APP_URL points the tests at an app that is already running, such as the
// Docker container from `make up` (http://localhost:3001), which also serves the
// backend. Without it the runner starts `next dev` alone, so /api has no backend.
const appUrl = process.env.E2E_APP_URL

export default {
  // Only agent.* steps call a model; the suite's locator tests need none.
  // Set AI_GATEWAY_API_KEY to use them.
  agents: {
    default: {
      model: gateway('openai/gpt-6-luna-fast'),
      system: 'You are a thorough QA agent. Verify every outcome.',
    },
  },
  targets: [
    {
      engine: web(),
      app: appUrl
        ? { url: appUrl }
        : {
            url: 'http://localhost:3000',
            // Next.js: the dev server here, or one you already started on that port.
            // CI serves the production build: run `npm run build` before `e2e run`.
            command: ci
              ? { executable: 'npm', args: ['run', 'start'], log: '.e2e/logs/app.log' }
              : {
                  executable: 'npm',
                  args: ['run', 'dev'],
                  reuseExisting: true,
                  log: '.e2e/logs/app.log',
                },
          },
    },
  ],
  credentials: {
    // A Clerk user that exists only to be signed in by tests. The password is a
    // function so that every e2e command still runs before it is filled in; a
    // string shorter than 6 characters fails the whole config at load.
    testUser: {
      username: process.env.E2E_USER_TESTUSER_USERNAME ?? '',
      password: () => process.env.E2E_USER_TESTUSER_PASSWORD ?? '',
    },
  },
} satisfies E2EConfig
