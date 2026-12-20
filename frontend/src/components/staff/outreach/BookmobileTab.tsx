/**
 * SPDX-FileCopyrightText: 2026 Luminary Nerds
 * SPDX-License-Identifier: AGPL-3.0-or-later
 */
import { useState } from 'react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import toast from 'react-hot-toast'
import {
  listBookmobileStops, getBookmobiles, createBookmobileStop, updateBookmobileStop, deleteBookmobileStop,
  type StaffStop,
} from '@/api/bookmobile-api'
import ConfirmDialog from '@/components/ConfirmDialog'
import { useLanguage, useTranslation } from '@/i18n'
import { formatVisitDate, formatVisitTime } from '@/utils/bookmobile-dates'
import { apiErrorText } from './bookmobile-errors'
import { BookmobileStopForm } from './BookmobileStopForm'
import { BookmobileVisitsPanel } from './BookmobileVisitsPanel'

const STOPS_KEY = ['bookmobile', 'staff', 'stops']

export function BookmobileTab(): React.ReactElement {
  const { t } = useTranslation()
  const { language } = useLanguage()
  const qc = useQueryClient()
  const [editing, setEditing] = useState<StaffStop | 'new' | null>(null)
  const [selectedId, setSelectedId] = useState<number | null>(null)
  const [deleting, setDeleting] = useState<StaffStop | null>(null)

  const stopsQuery = useQuery({ queryKey: STOPS_KEY, queryFn: listBookmobileStops })
  const bookmobilesQuery = useQuery({ queryKey: ['bookmobile', 'list'], queryFn: getBookmobiles })
  const stops = stopsQuery.data ?? []
  const bookmobiles = bookmobilesQuery.data ?? []
  const loadFailed = stopsQuery.isError || bookmobilesQuery.isError
  const retry = () => {
    if (stopsQuery.isError) void stopsQuery.refetch()
    if (bookmobilesQuery.isError) void bookmobilesQuery.refetch()
  }

  const failed = (err: unknown) =>
    toast.error(apiErrorText(err, t('staffOutreach.bookmobile.actionFailed', 'That did not work. Try again.')))
  const refresh = () => qc.invalidateQueries({ queryKey: STOPS_KEY })

  // A saved stop with no map point stays open so staff see the prompt and the map.
  const saved = (stop: StaffStop) => {
    refresh()
    const saveText = t('staffOutreach.bookmobile.stopSaved', 'Stop saved')
    if (stop.needs_map_point) {
      setEditing(stop)
      toast.success(`${saveText}. ${t('staffOutreach.bookmobile.needsPoint', "We couldn't find this address on the map. Enter the latitude and longitude, or click the map to set them.")}`)
    } else {
      setEditing(null)
      toast.success(saveText)
    }
  }

  const createMut = useMutation({
    mutationFn: createBookmobileStop,
    onSuccess: saved,
    onError: failed,
  })
  const updateMut = useMutation({
    mutationFn: (v: { id: number; data: Parameters<typeof updateBookmobileStop>[1] }) => updateBookmobileStop(v.id, v.data),
    onSuccess: saved,
    onError: failed,
  })
  const toggleMut = useMutation({
    mutationFn: (s: StaffStop) => updateBookmobileStop(s.id, { is_active: !s.is_active }),
    onSuccess: refresh,
    onError: failed,
  })
  const deleteMut = useMutation({
    mutationFn: (id: number) => deleteBookmobileStop(id),
    onSuccess: (_r, id) => {
      refresh()
      if (selectedId === id) setSelectedId(null)
      setDeleting(null)
      toast.success(t('staffOutreach.bookmobile.stopDeleted', 'Stop deleted'))
    },
    onError: failed,
  })

  const selected = stops.find((s) => s.id === selectedId) ?? null
  const btn = 'px-2 py-1 text-sm border border-lsc-border dark:border-earth-700 rounded-lg'

  return (
    <div className="space-y-6">
      <p className="text-sm text-lsc-dark/80 dark:text-lsc-cream/80">
        {t('staffOutreach.bookmobile.help', "Stops and visit times are shown to the public. School stops are public too. For visits to a patron's home, use Home Delivery.")}
      </p>

      <div className="flex items-center justify-between">
        <h2 className="text-lg font-semibold">{t('staffOutreach.bookmobile.stops', 'Stops')}</h2>
        <button
          type="button"
          className="px-4 py-2 bg-lsc-rose text-white rounded-lg disabled:opacity-50"
          disabled={bookmobiles.length === 0}
          onClick={() => setEditing('new')}
        >
          {t('staffOutreach.bookmobile.addStop', 'Add stop')}
        </button>
      </div>

      {editing !== null && (
        <BookmobileStopForm
          key={editing === 'new' ? 'new' : editing.id}
          stop={editing === 'new' ? null : editing}
          bookmobiles={bookmobiles}
          displayOrder={stops.length}
          saving={createMut.isPending || updateMut.isPending}
          onCreate={(data) => createMut.mutate(data)}
          onUpdate={(id, data) => updateMut.mutate({ id, data })}
          onCancel={() => setEditing(null)}
        />
      )}

      {loadFailed ? (
        <div role="alert" className="space-y-2">
          <p>{t('staffOutreach.bookmobile.loadError', 'We could not load the bookmobile stops. Try again.')}</p>
          <button type="button" className={btn} onClick={retry}>
            {t('staffOutreach.bookmobile.retry', 'Retry')}
          </button>
        </div>
      ) : stopsQuery.isLoading ? (
        <p>{t('staffOutreach.bookmobile.loading', 'Loading...')}</p>
      ) : stops.length === 0 ? (
        <p>{t('staffOutreach.bookmobile.noStops', 'No stops yet.')}</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <caption className="sr-only">{t('staffOutreach.bookmobile.stops', 'Stops')}</caption>
            <thead>
              <tr>
                <th scope="col" className="py-2 pr-4">{t('staffOutreach.bookmobile.name', 'Stop name')}</th>
                <th scope="col" className="py-2 pr-4">{t('staffOutreach.bookmobile.address', 'Address')}</th>
                <th scope="col" className="py-2 pr-4">{t('staffOutreach.bookmobile.nextVisit', 'Next visit')}</th>
                <th scope="col" className="py-2 pr-4">{t('staffOutreach.bookmobile.activeColumn', 'Active')}</th>
                <th scope="col" className="py-2">{t('staffOutreach.bookmobile.actions', 'Actions')}</th>
              </tr>
            </thead>
            <tbody>
              {stops.map((s) => (
                <tr key={s.id} className="border-t border-lsc-border dark:border-earth-700">
                  <th scope="row" className="py-2 pr-4 font-medium">{s.name}</th>
                  <td className="py-2 pr-4">{[s.address_line1, s.city].filter(Boolean).join(', ')}</td>
                  <td className="py-2 pr-4">
                    {s.next_visit
                      ? `${formatVisitDate(s.next_visit.visit_date, language)}, ${formatVisitTime(s.next_visit.start_time, language)}`
                      : t('staffOutreach.bookmobile.noNextVisit', 'None scheduled')}
                  </td>
                  <td className="py-2 pr-4">
                    <input
                      type="checkbox"
                      checked={s.is_active}
                      onChange={() => toggleMut.mutate(s)}
                      aria-label={t('staffOutreach.bookmobile.activeFor', { name: s.name })}
                    />
                  </td>
                  <td className="py-2">
                    <div className="flex flex-wrap gap-2">
                      <button type="button" className={btn} aria-pressed={selectedId === s.id} aria-label={t('staffOutreach.bookmobile.visitsButton', { name: s.name })} onClick={() => setSelectedId(s.id)}>
                        {t('staffOutreach.bookmobile.visits', 'Visits')}
                      </button>
                      <button type="button" className={btn} aria-label={t('staffOutreach.bookmobile.editButton', { name: s.name })} onClick={() => setEditing(s)}>
                        {t('staffOutreach.bookmobile.edit', 'Edit')}
                      </button>
                      <button type="button" className={btn} aria-label={t('staffOutreach.bookmobile.deleteButton', { name: s.name })} onClick={() => setDeleting(s)}>
                        {t('staffOutreach.bookmobile.delete', 'Delete')}
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {selected && <BookmobileVisitsPanel key={selected.id} stop={selected} />}

      <ConfirmDialog
        isOpen={deleting !== null}
        title={t('staffOutreach.bookmobile.deleteStopTitle', 'Delete this stop?')}
        message={t('staffOutreach.bookmobile.deleteStopBody', 'This also deletes all of its visits.')}
        confirmText={t('staffOutreach.bookmobile.delete', 'Delete')}
        confirmVariant="danger"
        onConfirm={() => { if (deleting) deleteMut.mutate(deleting.id) }}
        onCancel={() => setDeleting(null)}
      />
    </div>
  )
}
