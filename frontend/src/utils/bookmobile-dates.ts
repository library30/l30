/**
 * SPDX-FileCopyrightText: 2026 Luminary Nerds
 * SPDX-License-Identifier: AGPL-3.0-or-later
 */
import { parseDate } from '@/utils/format-utils'

/** "2027-01-05" -> "Tuesday, January 5" (local calendar day, never shifted by time zone). */
export function formatVisitDate(d: string, locale: string): string {
  const date = parseDate(d)
  if (date === null) return d
  return date.toLocaleDateString(locale, { weekday: 'long', month: 'long', day: 'numeric' })
}

/** "13:00:00" -> "1:00 PM" (en) / "13:00" (es). */
export function formatVisitTime(t: string, locale: string): string {
  const [hours, minutes] = t.split(':').map(Number)
  if (hours === undefined || minutes === undefined || Number.isNaN(hours) || Number.isNaN(minutes)) {
    return t
  }
  return new Date(2000, 0, 1, hours, minutes).toLocaleTimeString(locale, {
    hour: 'numeric',
    minute: '2-digit',
  })
}
