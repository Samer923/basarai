import Link from 'next/link'
import { Notice } from '@/components/ui/notice'

interface ErrorMessageProps {
  code: string
  message: string
  brandId: string
}

const AI_STUDIO_BILLING = 'https://aistudio.google.com/usage'

const linkClass = 'font-medium underline underline-offset-2'

export function ErrorMessage({ code, message, brandId }: ErrorMessageProps) {
  return (
    <Notice variant="danger">
      {message}{' '}
      {code === 'INVALID_KEY' && (
        <Link href={`/${brandId}/keys`} className={linkClass}>
          Review your keys
        </Link>
      )}
      {(code === 'VIDEO_NOT_AVAILABLE' || code === 'RATE_LIMITED') && (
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
