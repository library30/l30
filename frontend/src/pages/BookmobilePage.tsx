/**
 * SPDX-FileCopyrightText: 2026 Luminary Nerds
 * SPDX-License-Identifier: AGPL-3.0-or-later
 */
import { Bus } from 'lucide-react'
import { useQuery } from '@tanstack/react-query'
import StandardPageLayout from '@/components/StandardPageLayout'
import BookmobileMap from '@/components/bookmobile/BookmobileMap'
import {
  getBookmobiles,
  getBookmobileSchedule,
  type PublicStopWithNext,
  type PublicVisit,
} from '@/api/bookmobile-api'
import { useLanguage, useTranslation } from '@/i18n'
import { usePageTitle } from '@/hooks/usePageTitle'
import { formatVisitDate, formatVisitTime } from '@/utils/bookmobile-dates'

function stopAddress(stop: {
  address_line1?: string | null
  city?: string | null
}): string {
  return [stop.address_line1, stop.city].filter(Boolean).join(', ')
}

function groupByDate(visits: PublicVisit[]): [string, PublicVisit[]][] {
  const sorted = [...visits].sort(
    (a, b) =>
      a.visit_date.localeCompare(b.visit_date) || a.start_time.localeCompare(b.start_time)
  )
  const groups = new Map<string, PublicVisit[]>()
  for (const v of sorted) {
    const list = groups.get(v.visit_date)
    if (list) list.push(v)
    else groups.set(v.visit_date, [v])
  }
  return [...groups.entries()]
}

export default function BookmobilePage(): React.ReactElement {
  const { t } = useTranslation()
  const { language } = useLanguage()
  usePageTitle(t('bookmobile.title'))

  const bookmobilesQuery = useQuery({ queryKey: ['bookmobile', 'list'], queryFn: getBookmobiles })
  const scheduleQuery = useQuery({
    queryKey: ['bookmobile', 'schedule'],
    queryFn: () => getBookmobileSchedule(),
  })

  const bookmobiles = bookmobilesQuery.data ?? []
  const showNames = bookmobiles.length > 1
  const stops: (PublicStopWithNext & { bookmobileName: string })[] = bookmobiles.flatMap((b) =>
    b.stops.map((s) => ({ ...s, bookmobileName: b.name }))
  )
  const phone = bookmobiles.find((b) => b.phone)?.phone ?? null
  const isLoading = bookmobilesQuery.isLoading
  const isEmpty = !isLoading && !bookmobilesQuery.isError && stops.length === 0
  const days = groupByDate(scheduleQuery.data?.visits ?? [])

  return (
    <StandardPageLayout title={t('bookmobile.title')} icon={Bus} isLoading={isLoading}>
      {bookmobilesQuery.isError ? (
        <p role="alert">{t('bookmobile.loadError')}</p>
      ) : isEmpty ? (
        <div>
          <p className="text-lg">{t('bookmobile.empty')}</p>
          {phone && <p className="mt-2">{t('bookmobile.emptyCall', { number: phone })}</p>}
        </div>
      ) : (
        <>
          <BookmobileMap stops={stops} />

          <section aria-labelledby="bookmobile-upcoming">
            <div className="flex flex-wrap items-baseline justify-between gap-2 mb-4">
              <h2 id="bookmobile-upcoming" className="font-serif text-2xl font-semibold">
                {t('bookmobile.upcoming')}
              </h2>
              <p className="text-sm text-lsc-dark/70 dark:text-lsc-cream/70">
                {t('bookmobile.nextFourWeeks')}
              </p>
            </div>
            {scheduleQuery.isError ? (
              <p role="alert">{t('bookmobile.loadError')}</p>
            ) : days.length === 0 ? (
              !scheduleQuery.isLoading && <p>{t('bookmobile.noUpcoming')}</p>
            ) : (
              <div className="space-y-6">
                {days.map(([date, visits]) => (
                  <div key={date}>
                    <h3 className="font-semibold text-lg mb-2">{formatVisitDate(date, language)}</h3>
                    <ul className="space-y-3">
                      {visits.map((v) => {
                        const cancelled = v.status === 'cancelled'
                        return (
                          <li
                            key={v.id}
                            className="rounded-lg border border-lsc-border dark:border-earth-700 p-3"
                          >
                            <p className="font-medium">
                              {cancelled && <span className="font-bold">{t('bookmobile.canceled')}</span>}
                              {cancelled && ' · '}
                              {`${formatVisitTime(v.start_time, language)} – ${formatVisitTime(v.end_time, language)}`}
                              {' · '}
                              {v.stop.name}
                            </p>
                            {stopAddress(v.stop) && <p>{stopAddress(v.stop)}</p>}
                            {v.stop.location_notes && <p>{v.stop.location_notes}</p>}
                            {cancelled && v.cancellation_reason && <p>{v.cancellation_reason}</p>}
                            {showNames && <p className="text-sm">{v.bookmobile_name}</p>}
                          </li>
                        )
                      })}
                    </ul>
                  </div>
                ))}
              </div>
            )}
          </section>

          <section aria-labelledby="bookmobile-all-stops">
            <h2 id="bookmobile-all-stops" className="font-serif text-2xl font-semibold mb-4">
              {t('bookmobile.allStops')}
            </h2>
            <ul className="space-y-3">
              {stops.map((s) => (
                <li
                  key={s.id}
                  className="rounded-lg border border-lsc-border dark:border-earth-700 p-3"
                >
                  <p className="font-medium">{s.name}</p>
                  {stopAddress(s) && <p>{stopAddress(s)}</p>}
                  {showNames && <p className="text-sm">{s.bookmobileName}</p>}
                  <p>
                    {t('bookmobile.nextVisit')}:{' '}
                    {s.next_visit
                      ? `${formatVisitDate(s.next_visit.visit_date, language)}, ${formatVisitTime(s.next_visit.start_time, language)}`
                      : t('bookmobile.noUpcoming')}
                  </p>
                </li>
              ))}
            </ul>
          </section>
        </>
      )}
    </StandardPageLayout>
  )
}
