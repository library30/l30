/**
 * SPDX-FileCopyrightText: 2026 Luminary Nerds
 * SPDX-License-Identifier: AGPL-3.0-or-later
 */
import { fetchApi } from '@/lib/api-client'
import type { components } from '@/api/generated/schema'

type Schemas = components['schemas']

export type PublicVisit = Schemas['PublicVisit']
export type PublicBookmobile = Schemas['PublicBookmobile']
export type PublicStopWithNext = Schemas['PublicStopWithNext']
export type ScheduleResponse = Schemas['ScheduleResponse']
export type StaffStop = Schemas['StaffStop']
export type StaffVisit = Schemas['StaffVisit']
export type StopCreate = Schemas['StopCreate']
export type StopUpdate = Schemas['StopUpdate']
export type VisitCreate = Schemas['VisitCreate']
export type VisitRepeatCreate = Schemas['VisitRepeatCreate']
export type VisitRepeatResult = Schemas['VisitRepeatResult']
export type VisitUpdate = Schemas['VisitUpdate']

// ==================== Public ====================

export async function getBookmobiles(): Promise<PublicBookmobile[]> {
  const res = await fetchApi<{ bookmobiles: PublicBookmobile[] }>('/bookmobile')
  return res.bookmobiles
}

export function getBookmobileSchedule(start?: string, end?: string): Promise<ScheduleResponse> {
  return fetchApi<ScheduleResponse>('/bookmobile/schedule', { params: { start, end } })
}

// ==================== Staff: stops ====================

export function listBookmobileStops(): Promise<StaffStop[]> {
  return fetchApi<StaffStop[]>('/bookmobile/stops')
}

export function createBookmobileStop(data: StopCreate): Promise<StaffStop> {
  return fetchApi<StaffStop>('/bookmobile/stops', { method: 'POST', body: data })
}

export function updateBookmobileStop(id: number, data: StopUpdate): Promise<StaffStop> {
  return fetchApi<StaffStop>(`/bookmobile/stops/${id}`, { method: 'PATCH', body: data })
}

export async function deleteBookmobileStop(id: number): Promise<void> {
  await fetchApi(`/bookmobile/stops/${id}`, { method: 'DELETE' })
}

// ==================== Staff: visits ====================

export function listBookmobileStopVisits(stopId: number, fromDate?: string): Promise<StaffVisit[]> {
  return fetchApi<StaffVisit[]>(`/bookmobile/stops/${stopId}/visits`, {
    params: { from_date: fromDate },
  })
}

export function addBookmobileVisit(stopId: number, data: VisitCreate): Promise<StaffVisit> {
  return fetchApi<StaffVisit>(`/bookmobile/stops/${stopId}/visits`, { method: 'POST', body: data })
}

export function repeatBookmobileVisits(
  stopId: number,
  data: VisitRepeatCreate,
): Promise<VisitRepeatResult> {
  return fetchApi<VisitRepeatResult>(`/bookmobile/stops/${stopId}/visits/repeat`, {
    method: 'POST',
    body: data,
  })
}

export function clearFutureBookmobileVisits(
  stopId: number,
  fromDate: string,
): Promise<{ deleted: number }> {
  return fetchApi<{ deleted: number }>(`/bookmobile/stops/${stopId}/visits`, {
    method: 'DELETE',
    params: { from_date: fromDate },
  })
}

export function moveBookmobileVisit(visitId: number, data: VisitUpdate): Promise<StaffVisit> {
  return fetchApi<StaffVisit>(`/bookmobile/visits/${visitId}`, { method: 'PATCH', body: data })
}

export async function deleteBookmobileVisit(visitId: number): Promise<void> {
  await fetchApi(`/bookmobile/visits/${visitId}`, { method: 'DELETE' })
}

export function cancelBookmobileVisit(visitId: number, reason: string): Promise<StaffVisit> {
  return fetchApi<StaffVisit>(`/bookmobile/visits/${visitId}/cancel`, {
    method: 'POST',
    body: { reason },
  })
}

export function restoreBookmobileVisit(visitId: number): Promise<StaffVisit> {
  return fetchApi<StaffVisit>(`/bookmobile/visits/${visitId}/restore`, { method: 'POST' })
}
