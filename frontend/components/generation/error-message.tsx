import Link from 'next/link'
import { Notice } from '@/components/ui/notice'
import { showsAiStudioLink } from '@/lib/video'
import type { GenerationKind } from '@/types'

interface ErrorMessageProps {
  code: string
  message: string
  brandId: string
  /** What failed: AI Studio is linked only for the Gemini video failures it can fix. */
  kind: GenerationKind
}

const AI_STUDIO_BILLING = 'https://aistudio.google.com/usage'

const linkClass = 'font-medium underline underline-offset-2'

export function ErrorMessage({ code, message, brandId, kind }: ErrorMessageProps) {
  return (
    <Notice variant="danger">
      {message}{' '}
      {code === 'INVALID_KEY' && (
        <Link href={`/${brandId}/keys`} className={linkClass}>
          Review your keys
        </Link>
      )}
      {showsAiStudioLink(code, kind) && (
        <a href={AI_STUDIO_BILLING} target="_blank" rel="noreferrer" className={linkClass}>
          Open AI Studio
        </a>
      )}
      {code === 'NO_ACTIVE_KEY' && (
        <Link href={`/${brandId}/keys`} className={linkClass}>
          Add a key
        </Link>
      )}
    </Notice>
  )
}
