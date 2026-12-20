/**
 * SPDX-FileCopyrightText: 2026 Luminary Nerds
 * SPDX-License-Identifier: AGPL-3.0-or-later
 */
import { useState } from 'react'
import { MapContainer, TileLayer, Marker, useMapEvents } from 'react-leaflet'
import { Icon } from 'leaflet'
import 'leaflet/dist/leaflet.css'
import type { PublicBookmobile, StaffStop, StopCreate, StopUpdate } from '@/api/bookmobile-api'
import { useTranslation } from '@/i18n'
import { FIELD_CLASS } from './outreach-types'

const MARKER_CDN = 'https://unpkg.com/leaflet@1.9.4/dist/images'
const markerIcon = new Icon({
  iconUrl: `${MARKER_CDN}/marker-icon.png`,
  iconRetinaUrl: `${MARKER_CDN}/marker-icon-2x.png`,
  shadowUrl: `${MARKER_CDN}/marker-shadow.png`,
  iconSize: [25, 41],
  iconAnchor: [12, 41],
})
const US_CENTER: [number, number] = [39.5, -98.35]

function ClickToSet({ onPick }: { onPick: (lat: number, lng: number) => void }): null {
  useMapEvents({ click: (e) => onPick(e.latlng.lat, e.latlng.lng) })
  return null
}

interface FormState {
  name: string
  address_line1: string
  city: string
  state: string
  zip_code: string
  location_notes: string
  is_active: boolean
  latitude: string
  longitude: string
  branch_id: number
}

function initialState(stop: StaffStop | null, branchId: number): FormState {
  return {
    name: stop?.name ?? '',
    address_line1: stop?.address_line1 ?? '',
    city: stop?.city ?? '',
    state: stop?.state ?? '',
    zip_code: stop?.zip_code ?? '',
    location_notes: stop?.location_notes ?? '',
    is_active: stop?.is_active ?? true,
    latitude: stop?.latitude != null ? String(stop.latitude) : '',
    longitude: stop?.longitude != null ? String(stop.longitude) : '',
    branch_id: stop?.branch_id ?? branchId,
  }
}

const TEXT_FIELDS = ['name', 'address_line1', 'city', 'state', 'zip_code', 'location_notes'] as const

// Mirrors backend/app/schemas/bookmobile.py. State has no maxLength: the field would
// silently cut "Utah" to "Ut"; submit checks it and says what is wrong.
const MAX_LENGTH: Partial<Record<(typeof TEXT_FIELDS)[number], number>> = {
  name: 200, address_line1: 255, city: 100, zip_code: 10, location_notes: 255,
}

interface Props {
  stop: StaffStop | null
  bookmobiles: PublicBookmobile[]
  displayOrder: number
  saving: boolean
  onCreate: (data: StopCreate) => void
  onUpdate: (id: number, data: StopUpdate) => void
  onCancel: () => void
}

export function BookmobileStopForm({
  stop, bookmobiles, displayOrder, saving, onCreate, onUpdate, onCancel,
}: Props): React.ReactElement {
  const { t } = useTranslation()
  const [form, setForm] = useState<FormState>(() => initialState(stop, bookmobiles[0]?.id ?? 0))
  const [error, setError] = useState('')
  const set = <K extends keyof FormState>(key: K, value: FormState[K]) =>
    setForm((f) => ({ ...f, [key]: value }))

  const labels: Record<(typeof TEXT_FIELDS)[number], string> = {
    name: t('staffOutreach.bookmobile.name', 'Stop name'),
    address_line1: t('staffOutreach.bookmobile.address', 'Address'),
    city: t('staffOutreach.bookmobile.city', 'City'),
    state: t('staffOutreach.bookmobile.state', 'State'),
    zip_code: t('staffOutreach.bookmobile.zip', 'ZIP code'),
    location_notes: t('staffOutreach.bookmobile.locationNotes', 'Location notes'),
  }

  const pickPoint = (lat: number, lng: number) => {
    set('latitude', lat.toFixed(6))
    set('longitude', lng.toFixed(6))
  }

  const submit = (e: React.FormEvent) => {
    e.preventDefault()
    const hasLat = form.latitude.trim() !== ''
    const hasLng = form.longitude.trim() !== ''
    const lat = hasLat ? Number(form.latitude) : null
    const lng = hasLng ? Number(form.longitude) : null
    if (hasLat !== hasLng) return setError(t('staffOutreach.bookmobile.pointBoth', 'Enter both latitude and longitude, or leave both empty.'))
    if ((lat !== null && (Number.isNaN(lat) || lat < -90 || lat > 90)) || (lng !== null && (Number.isNaN(lng) || lng < -180 || lng > 180))) {
      return setError(t('staffOutreach.bookmobile.pointRange', 'Latitude must be between -90 and 90, and longitude between -180 and 180.'))
    }
    if (!form.name.trim()) return setError(t('staffOutreach.bookmobile.nameRequired', 'Enter a stop name.'))
    if (form.state.trim() !== '' && form.state.trim().length !== 2) {
      return setError(t('staffOutreach.bookmobile.stateInvalid', 'Enter the state as a two-letter code, such as OH.'))
    }
    setError('')

    const text = (key: (typeof TEXT_FIELDS)[number]) => form[key].trim() || null
    if (stop === null) {
      onCreate({
        branch_id: form.branch_id,
        name: form.name.trim(),
        address_line1: text('address_line1'),
        city: text('city'),
        state: text('state'),
        zip_code: text('zip_code'),
        location_notes: text('location_notes'),
        is_active: form.is_active,
        display_order: displayOrder,
        latitude: lat,
        longitude: lng,
      })
      return
    }
    const changes: StopUpdate = {}
    if (form.name.trim() !== stop.name) changes.name = form.name.trim()
    for (const key of ['address_line1', 'city', 'state', 'zip_code', 'location_notes'] as const) {
      if (text(key) !== (stop[key] ?? null)) changes[key] = text(key)
    }
    if (form.is_active !== stop.is_active) changes.is_active = form.is_active
    if (lat !== (stop.latitude ?? null) || lng !== (stop.longitude ?? null)) {
      changes.latitude = lat
      changes.longitude = lng
    }
    onUpdate(stop.id, changes)
  }

  const lat = Number(form.latitude)
  const lng = Number(form.longitude)
  const marker: [number, number] | null =
    form.latitude !== '' && form.longitude !== '' && !Number.isNaN(lat) && !Number.isNaN(lng) ? [lat, lng] : null

  return (
    <form onSubmit={submit} className="bg-lsc-white dark:bg-earth-800 border border-lsc-border dark:border-earth-700 rounded-xl p-4 space-y-4" noValidate>
      <h2 className="text-lg font-semibold text-lsc-dark dark:text-lsc-cream">
        {stop
          ? t('staffOutreach.bookmobile.editStop', 'Edit stop')
          : t('staffOutreach.bookmobile.addStop', 'Add stop')}
      </h2>

      {stop === null && bookmobiles.length > 1 && (
        <div>
          <label htmlFor="bm-stop-bookmobile" className="block text-sm font-medium mb-1">
            {t('staffOutreach.bookmobile.bookmobile', 'Bookmobile')}
          </label>
          <select
            id="bm-stop-bookmobile"
            className={FIELD_CLASS}
            value={form.branch_id}
            onChange={(e) => set('branch_id', Number(e.target.value))}
          >
            {bookmobiles.map((b) => (
              <option key={b.id} value={b.id}>{b.name}</option>
            ))}
          </select>
        </div>
      )}

      <div className="grid gap-4 sm:grid-cols-2">
        {TEXT_FIELDS.map((key) => (
          <div key={key} className={key === 'name' || key === 'address_line1' || key === 'location_notes' ? 'sm:col-span-2' : ''}>
            <label htmlFor={`bm-stop-${key}`} className="block text-sm font-medium mb-1">{labels[key]}</label>
            <input
              id={`bm-stop-${key}`}
              type="text"
              className={FIELD_CLASS}
              value={form[key]}
              maxLength={MAX_LENGTH[key]}
              onChange={(e) => set(key, e.target.value)}
            />
          </div>
        ))}
      </div>

      <div className="flex items-center gap-2">
        <input
          id="bm-stop-active"
          type="checkbox"
          checked={form.is_active}
          onChange={(e) => set('is_active', e.target.checked)}
        />
        <label htmlFor="bm-stop-active" className="text-sm">{t('staffOutreach.bookmobile.active', 'Active (shown to the public)')}</label>
      </div>

      {stop?.needs_map_point && (
        <p className="text-sm text-status-warning-700 dark:text-status-warning-300">
          {t('staffOutreach.bookmobile.needsPoint', "We couldn't find this address on the map. Enter the latitude and longitude, or click the map to set them.")}
        </p>
      )}

      <div className="grid gap-4 sm:grid-cols-2">
        <div>
          <label htmlFor="bm-stop-lat" className="block text-sm font-medium mb-1">{t('staffOutreach.bookmobile.latitude', 'Latitude')}</label>
          <input id="bm-stop-lat" type="text" inputMode="decimal" className={FIELD_CLASS} value={form.latitude} onChange={(e) => set('latitude', e.target.value)} />
        </div>
        <div>
          <label htmlFor="bm-stop-lng" className="block text-sm font-medium mb-1">{t('staffOutreach.bookmobile.longitude', 'Longitude')}</label>
          <input id="bm-stop-lng" type="text" inputMode="decimal" className={FIELD_CLASS} value={form.longitude} onChange={(e) => set('longitude', e.target.value)} />
        </div>
      </div>

      {stop?.needs_map_point && (
        <p className="text-sm">
          {t('staffOutreach.bookmobile.mapHelp', 'To set the location without the map, type the latitude and longitude in the fields above. They work with the keyboard and with the map.')}
        </p>
      )}

      {stop?.needs_map_point && (
        <div role="region" aria-label={t('staffOutreach.bookmobile.mapLabel', "Map for setting the stop's location")} className="rounded-lg overflow-hidden border border-lsc-border dark:border-earth-700">
          <MapContainer
            center={marker ?? US_CENTER}
            zoom={marker ? 13 : 4}
            style={{ height: '240px', width: '100%' }}
            scrollWheelZoom={false}
          >
            <TileLayer
              attribution={'&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'}
              url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
            />
            <ClickToSet onPick={pickPoint} />
            {marker && <Marker position={marker} icon={markerIcon} />}
          </MapContainer>
        </div>
      )}

      {error && <p role="alert" className="text-sm text-status-danger-600 dark:text-status-danger-400">{error}</p>}

      <div className="flex gap-2">
        <button type="submit" disabled={saving} className="px-4 py-2 bg-lsc-rose text-white rounded-lg disabled:opacity-50">
          {t('staffOutreach.bookmobile.saveStop', 'Save stop')}
        </button>
        <button type="button" onClick={onCancel} className="px-4 py-2 border border-lsc-border dark:border-earth-700 rounded-lg">
          {t('staffOutreach.bookmobile.cancelEdit', 'Close')}
        </button>
      </div>
    </form>
  )
}
