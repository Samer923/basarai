import type { useRouter } from 'next/navigation'
import type { useSignIn } from '@clerk/nextjs/legacy'

type SetActive = NonNullable<ReturnType<typeof useSignIn>['setActive']>
type Router = ReturnType<typeof useRouter>

// Makes the new session active and lands the user on /brands.
//
// Navigate inside setActive, not after it. Once the session is set, Clerk
// refreshes the current route (/login, /signup), and a router.push made after
// setActive returns lost that race: the user stayed on the auth page, signed in.
// decorateUrl can return an absolute https URL (Safari ITP), which needs a full
// page load.
export async function enterApp(setActive: SetActive, router: Router, sessionId: string) {
  await setActive({
    session: sessionId,
    navigate: async ({ decorateUrl }) => {
      const url = decorateUrl('/brands')
      if (url.startsWith('https')) window.location.href = url
      else router.push(url)
    },
  })
}
