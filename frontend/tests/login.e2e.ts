import { test } from '@e2e-dev/web'
import { credentials, expect } from 'e2e'

// Clerk's development instance asks a new browser for an emailed code after the
// password (Client Trust), and every test run is a new browser. For a +clerk_test
// address Clerk sends no email and accepts this fixed code instead.
const CLERK_TEST_CODE = '424242'

test.describe('login', { tags: ['auth'] }, () => {
  test('signs in with an email and password', async ({ app, browser, screen }) => {
    const testUser = credentials.user('testUser')
    await app.open('/login')

    await screen.getByLabel('Email').fill(testUser.username)
    await screen.getByLabel('Password').fill(testUser.password)
    await screen.getByRole('button', 'Log in').tap()
    await screen.getByLabel('Verification code').fill(CLERK_TEST_CODE)
    await screen.getByRole('button', 'Verify and log in').tap()

    // Longer than the 5s default: on a cold dev server the redirect waits for
    // Next.js to compile /brands.
    await expect(browser).toHaveURL('/brands', { timeout: 30_000 })
    await expect(screen.getByRole('heading', 'Brands')).toBeVisible()
  })
})
