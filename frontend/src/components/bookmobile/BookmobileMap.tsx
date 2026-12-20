/**
 * SPDX-FileCopyrightText: 2026 Luminary Nerds
 * SPDX-License-Identifier: AGPL-3.0-or-later
 */
import { MapContainer, TileLayer, Marker, Popup } from 'react-leaflet'
import { Icon } from 'leaflet'
import 'leaflet/dist/leaflet.css'
import type { PublicStopWithNext } from '@/api/bookmobile-api'
import { useLanguage, useTranslation } from '@/i18n'
import { formatVisitDate, formatVisitTime } from '@/utils/bookmobile-dates'

const MARKER_CDN = 'https://unpkg.com/leaflet@1.9.4/dist/images'

const defaultIcon = new Icon({
  iconUrl: `${MARKER_CDN}/marker-icon.png`,
  iconRetinaUrl: `${MARKER_CDN}/marker-icon-2x.png`,
  shadowUrl: `${MARKER_CDN}/marker-shadow.png`,
  iconSize: [25, 41],
  iconAnchor: [12, 41],
  popupAnchor: [1, -34],
})

const DEFAULT_ZOOM = 11

interface BookmobileMapProps {
  stops: PublicStopWithNext[]
}

export default function BookmobileMap({ stops }: BookmobileMapProps): React.ReactElement | null {
  const { t } = useTranslation()
  const { language } = useLanguage()
  const mappable = stops.filter((s) => s.latitude != null && s.longitude != null)
  if (mappable.length === 0) return null

  const center: [number, number] = [
    mappable.reduce((sum, s) => sum + s.latitude!, 0) / mappable.length,
    mappable.reduce((sum, s) => sum + s.longitude!, 0) / mappable.length,
  ]

  return (
    <div
      role="region"
      aria-label={t('bookmobile.mapLabel')}
      className="rounded-xl overflow-hidden border border-lsc-border dark:border-earth-700"
    >
      <MapContainer
        center={center}
        zoom={DEFAULT_ZOOM}
        style={{ height: '400px', width: '100%' }}
        scrollWheelZoom={false}
      >
        <TileLayer
          attribution={'&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'}
          url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
        />
        {mappable.map((stop) => (
          <Marker key={stop.id} position={[stop.latitude!, stop.longitude!]} icon={defaultIcon}>
            <Popup>
              <div className="text-sm">
                <p className="font-semibold">{stop.name}</p>
                {stop.address_line1 && <p>{stop.address_line1}</p>}
                <p>
                  {t('bookmobile.nextVisit')}:{' '}
                  {stop.next_visit
                    ? `${formatVisitDate(stop.next_visit.visit_date, language)}, ${formatVisitTime(stop.next_visit.start_time, language)}`
                    : t('bookmobile.noUpcoming')}
                </p>
              </div>
            </Popup>
          </Marker>
        ))}
      </MapContainer>
    </div>
  )
}
