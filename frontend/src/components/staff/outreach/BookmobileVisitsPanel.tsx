/**
 * SPDX-FileCopyrightText: 2026 Luminary Nerds
 * SPDX-License-Identifier: AGPL-3.0-or-later
 */
import { useState } from 'react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import toast from 'react-hot-toast'
import {
  listBookmobileStopVisits, addBookmobileVisit, repeatBookmobileVisits, clearFutureBookmobileVisits,
  moveBookmobileVisit, deleteBookmobileVisit, cancelBookmobileVisit, restoreBookmobileVisit,
  type StaffStop, type StaffVisit,
} from '@/api/bookmobile-api'
import ConfirmDialog from '@/components/ConfirmDialog'
import { useLanguage, useTranslation } from '@/i18n'
import { formatVisitDate, formatVisitTime } from '@/utils/bookmobile-dates'
import { apiErrorText } from './bookmobile-errors'
import { parseDate } from '@/utils/format-utils'
import { FIELD_CLASS } from './outreach-types'

const MAX_RANGE_DAYS = 366
const MS_PER_DAY = 86_400_000

function todayIso(): string {
  const d = new Date()
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
}

type Dialog =
  | { kind: 'cancel'; visit: StaffVisit }
  | { kind: 'delete'; visit: StaffVisit }
  | { kind: 'clear' }
  | null

type Mode = 'add' | 'repeat' | { move: StaffVisit } | null

export function BookmobileVisitsPanel({ stop }: { stop: StaffStop }): React.ReactElement {
  const { t } = useTranslation()
  const { language } = useLanguage()
  const qc = useQueryClient()
  const [mode, setMode] = useState<Mode>(null)
  const [dialog, setDialog] = useState<Dialog>(null)
  const [reason, setReason] = useState('')
  const [date, setDate] = useState('')
  const [lastDate, setLastDate] = useState('')
  const [everyN, setEveryN] = useState(1)
  const [start, setStart] = useState('')
  const [end, setEnd] = useState('')
  const [error, setError] = useState('')

  const from = todayIso()
  const visitsKey = ['bookmobile', 'staff', 'visits', stop.id]
  const { data: visits = [], isLoading, isError, refetch } = useQuery({
    queryKey: visitsKey,
    queryFn: () => listBookmobileStopVisits(stop.id, from),
  })

  const refresh = () => {
    qc.invalidateQueries({ queryKey: visitsKey })
    qc.invalidateQueries({ queryKey: ['bookmobile', 'staff', 'stops'] })
  }
  const failed = (err: unknown) =>
    toast.error(apiErrorText(err, t('staffOutreach.bookmobile.actionFailed', 'That did not work. Try again.')))
  const useAction = <A,>(fn: (a: A) => Promise<unknown>, done: (r: unknown) => void) =>
    useMutation({ mutationFn: fn, onSuccess: (r) => { refresh(); done(r) }, onError: failed })

  const closeForm = () => { setMode(null); setError(''); setDate(''); setLastDate(''); setStart(''); setEnd('') }

  const addMut = useAction(
    (v: { visit_date: string; start_time: string; end_time: string }) => addBookmobileVisit(stop.id, v),
    () => { toast.success(t('staffOutreach.bookmobile.visitAdded', 'Visit added')); closeForm() },
  )
  const repeatMut = useAction(
    (v: Parameters<typeof repeatBookmobileVisits>[1]) => repeatBookmobileVisits(stop.id, v),
    (r) => {
      const { created, skipped } = r as { created: number; skipped: number }
      toast.success(t('staffOutreach.bookmobile.repeatDone', { created, skipped }))
      closeForm()
    },
  )
  const moveMut = useAction(
    (v: { id: number; visit_date: string; start_time: string; end_time: string }) =>
      moveBookmobileVisit(v.id, { visit_date: v.visit_date, start_time: v.start_time, end_time: v.end_time }),
    () => { toast.success(t('staffOutreach.bookmobile.visitMoved', 'Visit moved')); closeForm() },
  )
  const cancelMut = useAction(
    (v: { id: number; reason: string }) => cancelBookmobileVisit(v.id, v.reason),
    () => { toast.success(t('staffOutreach.bookmobile.visitCanceled', 'Visit canceled')); closeDialog() },
  )
  const restoreMut = useAction(
    (id: number) => restoreBookmobileVisit(id),
    () => toast.success(t('staffOutreach.bookmobile.visitRestored', 'Visit restored')),
  )
  const deleteMut = useAction(
    (id: number) => deleteBookmobileVisit(id),
    () => { toast.success(t('staffOutreach.bookmobile.visitDeleted', 'Visit deleted')); closeDialog() },
  )
  const clearMut = useAction(
    () => clearFutureBookmobileVisits(stop.id, from),
    (r) => {
      toast.success(t('staffOutreach.bookmobile.clearedCount', { count: (r as { deleted: number }).deleted }))
      closeDialog()
    },
  )

  function closeDialog() { setDialog(null); setReason('') }

  const openMove = (v: StaffVisit) => {
    setMode({ move: v }); setDate(v.visit_date); setStart(v.start_time.slice(0, 5)); setEnd(v.end_time.slice(0, 5)); setError('')
  }

  const timesError = (): string =>
    end <= start ? t('staffOutreach.bookmobile.endAfterStart', 'End time must be after start time.') : ''

  const requiredError = (dates: string[]): string =>
    dates.some((d) => !d) || !start || !end
      ? t('staffOutreach.bookmobile.required', 'Enter a date and both times.')
      : ''

  const submitSingle = (e: React.FormEvent) => {
    e.preventDefault()
    const msg = requiredError([date]) || timesError()
    setError(msg)
    if (msg) return
    if (typeof mode === 'object' && mode !== null) {
      moveMut.mutate({ id: mode.move.id, visit_date: date, start_time: start, end_time: end })
    } else {
      addMut.mutate({ visit_date: date, start_time: start, end_time: end })
    }
  }

  const submitRepeat = (e: React.FormEvent) => {
    e.preventDefault()
    const first = parseDate(date)
    const last = parseDate(lastDate)
    let msg = requiredError([date, lastDate])
    if (!msg && first && last) {
      const days = Math.round((last.getTime() - first.getTime()) / MS_PER_DAY)
      if (days < 0) msg = t('staffOutreach.bookmobile.lastBeforeFirst', 'Last date must be on or after the first date.')
      else if (days > MAX_RANGE_DAYS) msg = t('staffOutreach.bookmobile.rangeTooLong', 'Last date must be within a year of the first date.')
    }
    msg = msg || timesError()
    setError(msg)
    if (msg) return
    repeatMut.mutate({ first_date: date, last_date: lastDate, every_n_weeks: everyN, start_time: start, end_time: end })
  }

  const label = (v: StaffVisit) => formatVisitDate(v.visit_date, language)
  const range = (v: StaffVisit) => `${formatVisitTime(v.start_time, language)} - ${formatVisitTime(v.end_time, language)}`
  const btn = 'px-2 py-1 text-sm border border-lsc-border dark:border-earth-700 rounded-lg'

  const timeFields = (
    <>
      <div>
        <label htmlFor="bm-visit-start" className="block text-sm font-medium mb-1">{t('staffOutreach.bookmobile.startTime', 'Start time')}</label>
        <input id="bm-visit-start" type="time" className={FIELD_CLASS} value={start} onChange={(e) => setStart(e.target.value)} required />
      </div>
      <div>
        <label htmlFor="bm-visit-end" className="block text-sm font-medium mb-1">{t('staffOutreach.bookmobile.endTime', 'End time')}</label>
        <input id="bm-visit-end" type="time" className={FIELD_CLASS} value={end} onChange={(e) => setEnd(e.target.value)} required />
      </div>
    </>
  )
  const errorText = error && <p role="alert" className="text-sm text-status-danger-600 dark:text-status-danger-400 sm:col-span-2">{error}</p>
  const formButtons = (submitText: string) => (
    <div className="flex gap-2 sm:col-span-2">
      <button type="submit" className="px-4 py-2 bg-lsc-rose text-white rounded-lg">{submitText}</button>
      <button type="button" onClick={closeForm} className="px-4 py-2 border border-lsc-border dark:border-earth-700 rounded-lg">{t('staffOutreach.bookmobile.cancelEdit', 'Close')}</button>
    </div>
  )

  const dialogProps = (() => {
    if (dialog?.kind === 'cancel') {
      return {
        title: t('staffOutreach.bookmobile.cancelTitle', 'Cancel this visit?'),
        confirmText: t('staffOutreach.bookmobile.cancelVisit', 'Cancel visit'),
        confirmVariant: 'warning' as const,
        confirmDisabled: reason.trim() === '',
        message: (
          <div>
            <p className="mb-2">{t('staffOutreach.bookmobile.cancelHelp', 'The public schedule will show this visit as canceled, with your reason.')}</p>
            <label htmlFor="bm-cancel-reason" className="block text-sm font-medium mb-1">{t('staffOutreach.bookmobile.reason', 'Reason')}</label>
            <input id="bm-cancel-reason" type="text" className={FIELD_CLASS} value={reason} onChange={(e) => setReason(e.target.value)} />
          </div>
        ),
        onConfirm: () => cancelMut.mutate({ id: dialog.visit.id, reason: reason.trim() }),
      }
    }
    if (dialog?.kind === 'delete') {
      return {
        title: t('staffOutreach.bookmobile.deleteVisitTitle', 'Delete this visit?'),
        message: t('staffOutreach.bookmobile.deleteVisitBody', 'This removes the visit from the schedule.'),
        confirmText: t('staffOutreach.bookmobile.delete', 'Delete'),
        confirmVariant: 'danger' as const,
        onConfirm: () => deleteMut.mutate(dialog.visit.id),
      }
    }
    return {
      title: t('staffOutreach.bookmobile.clearTitle', 'Clear future visits?'),
      message: t('staffOutreach.bookmobile.clearBody', 'This deletes every visit for this stop from today on.'),
      confirmText: t('staffOutreach.bookmobile.clearConfirm', 'Clear visits'),
      confirmVariant: 'danger' as const,
      onConfirm: () => clearMut.mutate(undefined),
    }
  })()

  return (
    <section aria-labelledby="bm-visits-heading" className="bg-lsc-white dark:bg-earth-800 border border-lsc-border dark:border-earth-700 rounded-xl p-4 space-y-4">
      <h2 id="bm-visits-heading" className="text-lg font-semibold">
        {t('staffOutreach.bookmobile.visitsFor', { name: stop.name })}
      </h2>

      <div className="flex flex-wrap gap-2">
        <button type="button" className={btn} onClick={() => { closeForm(); setMode('add') }}>{t('staffOutreach.bookmobile.addVisit', 'Add visit')}</button>
        <button type="button" className={btn} onClick={() => { closeForm(); setMode('repeat') }}>{t('staffOutreach.bookmobile.repeat', 'Repeat')}</button>
        <button type="button" className={btn} onClick={() => setDialog({ kind: 'clear' })}>{t('staffOutreach.bookmobile.clearFuture', 'Clear future visits')}</button>
      </div>

      {mode === 'repeat' && (
        <form onSubmit={submitRepeat} noValidate className="grid gap-4 sm:grid-cols-2">
          <fieldset className="contents">
            <legend className="sr-only">{t('staffOutreach.bookmobile.repeatLegend', 'Repeat visits')}</legend>
            <div>
              <label htmlFor="bm-repeat-first" className="block text-sm font-medium mb-1">{t('staffOutreach.bookmobile.firstDate', 'First date')}</label>
              <input id="bm-repeat-first" type="date" className={FIELD_CLASS} value={date} onChange={(e) => setDate(e.target.value)} required />
            </div>
            <div>
              <label htmlFor="bm-repeat-last" className="block text-sm font-medium mb-1">{t('staffOutreach.bookmobile.lastDate', 'Last date')}</label>
              <input id="bm-repeat-last" type="date" className={FIELD_CLASS} value={lastDate} onChange={(e) => setLastDate(e.target.value)} required />
            </div>
            <div>
              <label htmlFor="bm-repeat-every" className="block text-sm font-medium mb-1">{t('staffOutreach.bookmobile.every', 'Every')}</label>
              <select id="bm-repeat-every" className={FIELD_CLASS} value={everyN} onChange={(e) => setEveryN(Number(e.target.value))}>
                {[1, 2, 3, 4].map((n) => (
                  <option key={n} value={n}>{t('staffOutreach.bookmobile.everyWeeks', { count: n })}</option>
                ))}
              </select>
            </div>
            <div className="hidden sm:block" />
            {timeFields}
            {errorText}
            {formButtons(t('staffOutreach.bookmobile.addRepeating', 'Add repeating visits'))}
          </fieldset>
        </form>
      )}

      {(mode === 'add' || (typeof mode === 'object' && mode !== null)) && (
        <form onSubmit={submitSingle} noValidate className="grid gap-4 sm:grid-cols-2">
          <div className="sm:col-span-2">
            <label htmlFor="bm-visit-date" className="block text-sm font-medium mb-1">{t('staffOutreach.bookmobile.date', 'Date')}</label>
            <input id="bm-visit-date" type="date" className={FIELD_CLASS} value={date} onChange={(e) => setDate(e.target.value)} required />
          </div>
          {timeFields}
          {errorText}
          {formButtons(mode === 'add' ? t('staffOutreach.bookmobile.saveVisit', 'Add visit') : t('staffOutreach.bookmobile.saveMove', 'Save new time'))}
        </form>
      )}

      {isError ? (
        <div role="alert" className="space-y-2">
          <p>{t('staffOutreach.bookmobile.loadError', 'We could not load the bookmobile stops. Try again.')}</p>
          <button type="button" className="px-2 py-1 text-sm border border-lsc-border dark:border-earth-700 rounded-lg" onClick={() => void refetch()}>
            {t('staffOutreach.bookmobile.retry', 'Retry')}
          </button>
        </div>
      ) : isLoading ? (
        <p>{t('staffOutreach.bookmobile.loading', 'Loading...')}</p>
      ) : visits.length === 0 ? (
        <p>{t('staffOutreach.bookmobile.noVisits', 'No upcoming visits for this stop.')}</p>
      ) : (
        <ul className="divide-y divide-lsc-border dark:divide-earth-700">
          {visits.map((v) => (
            <li key={v.id} className="py-3 flex flex-wrap items-center justify-between gap-2">
              <div>
                <p className="font-medium">{label(v)}</p>
                <p className="text-sm">{range(v)}</p>
                {v.status === 'cancelled' && (
                  <p className="text-sm">{t('staffOutreach.bookmobile.canceledReason', { reason: v.cancellation_reason ?? '' })}</p>
                )}
                {v.closure_reason && (
                  <p className="text-sm">{t('staffOutreach.bookmobile.closed', { reason: v.closure_reason })}</p>
                )}
              </div>
              <div className="flex flex-wrap gap-2">
                <button type="button" className={btn} onClick={() => openMove(v)} aria-label={t('staffOutreach.bookmobile.moveOn', { date: label(v) })}>
                  {t('staffOutreach.bookmobile.move', 'Move')}
                </button>
                {v.status === 'cancelled' ? (
                  <button type="button" className={btn} onClick={() => restoreMut.mutate(v.id)} aria-label={t('staffOutreach.bookmobile.restoreOn', { date: label(v) })}>
                    {t('staffOutreach.bookmobile.restore', 'Restore')}
                  </button>
                ) : (
                  <button type="button" className={btn} onClick={() => setDialog({ kind: 'cancel', visit: v })} aria-label={t('staffOutreach.bookmobile.cancelOn', { date: label(v) })}>
                    {t('staffOutreach.bookmobile.cancel', 'Cancel')}
                  </button>
                )}
                <button type="button" className={btn} onClick={() => setDialog({ kind: 'delete', visit: v })} aria-label={t('staffOutreach.bookmobile.deleteOn', { date: label(v) })}>
                  {t('staffOutreach.bookmobile.delete', 'Delete')}
                </button>
              </div>
            </li>
          ))}
        </ul>
      )}

      <ConfirmDialog isOpen={dialog !== null} onCancel={closeDialog} {...dialogProps} />
    </section>
  )
}
