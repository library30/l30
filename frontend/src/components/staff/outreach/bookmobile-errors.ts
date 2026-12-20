/**
 * SPDX-FileCopyrightText: 2026 Luminary Nerds
 * SPDX-License-Identifier: AGPL-3.0-or-later
 */
import { ApiError } from '@/lib/api-client'

function fieldMessages(err: ApiError): string[] {
  // The validation handler nests the list under `error.details` in the body.
  const body = err.body as { error?: { details?: unknown } } | undefined
  const raw = Array.isArray(body?.error?.details) ? body.error.details : err.details
  if (!Array.isArray(raw)) return []
  return raw.flatMap((d) => {
    const { field, message } = (d ?? {}) as { field?: unknown; message?: unknown }
    if (typeof message !== 'string' || !message) return []
    const name = typeof field === 'string' ? field.replace(/^body\./, '') : ''
    return [name ? `${name}: ${message}` : message]
  })
}

/** Error text for staff: the message, plus any per-field validation messages. */
export function apiErrorText(err: unknown, fallback: string): string {
  if (!(err instanceof Error) || !err.message) return fallback
  const fields = err instanceof ApiError ? fieldMessages(err) : []
  return fields.length ? `${err.message}: ${fields.join('; ')}` : err.message
}
