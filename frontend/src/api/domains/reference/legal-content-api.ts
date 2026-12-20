/**
 * SPDX-FileCopyrightText: 2026 Luminary Nerds
 * SPDX-License-Identifier: AGPL-3.0-or-later
 */
// Legal content admin API: glossary, courts, provider and clinic updates, deadline rules, packets, review cycles.
import { fetchApi } from '@/lib/api-client'
import type { CourtLocationCreateRequest, LegalClinicCreateRequest, LegalGlossaryTermCreateRequest, LegalServiceProviderCreateRequest } from './legal-request-types'
import type { LegalClinic, LegalProvider } from './legal-resource-types'
import type { CourtLocation, LegalFormPacket, LegalFormPacketSummary, LegalGlossaryTerm } from './legal-response-types'

// ==================== Glossary API Functions ====================

export interface LegalGlossaryListResponse {
  terms: LegalGlossaryTerm[]
  total: number
  limit: number
  offset: number
}

export async function getLegalGlossaryTerms(params?: {
  query?: string
  letter?: string
  offset?: number
  limit?: number
}): Promise<LegalGlossaryListResponse> {
  const searchParams = new URLSearchParams()
  if (params?.query) searchParams.set('query', params.query)
  if (params?.letter) searchParams.set('letter', params.letter)
  if (params?.offset !== undefined) searchParams.set('offset', String(params.offset))
  if (params?.limit !== undefined) searchParams.set('limit', String(params.limit))
  const query = searchParams.toString()
  return fetchApi<LegalGlossaryListResponse>(`/legal/glossary${query ? `?${query}` : ''}`)
}

export async function getLegalGlossaryTerm(slug: string): Promise<LegalGlossaryTerm> {
  return fetchApi<LegalGlossaryTerm>(`/legal/glossary/${slug}`)
}

export async function updateGlossaryTerm(slug: string, data: Partial<LegalGlossaryTermCreateRequest>): Promise<LegalGlossaryTerm> {
  return fetchApi<LegalGlossaryTerm>(`/legal/glossary/${slug}`, {
    method: 'PATCH',
    body: JSON.stringify(data),
  })
}

// ==================== Courts API Functions ====================

export interface CourtLocationListResponse {
  courts: CourtLocation[]
  total: number
  limit: number
  offset: number
}

export async function getLegalCourts(params?: {
  court_type?: string
  jurisdiction?: string
  city?: string
  state?: string
  has_self_help?: boolean
  e_filing?: boolean
  offset?: number
  limit?: number
}): Promise<CourtLocationListResponse> {
  const searchParams = new URLSearchParams()
  if (params?.court_type) searchParams.set('court_type', params.court_type)
  if (params?.jurisdiction) searchParams.set('jurisdiction', params.jurisdiction)
  if (params?.city) searchParams.set('city', params.city)
  if (params?.state) searchParams.set('state', params.state)
  if (params?.has_self_help !== undefined) searchParams.set('has_self_help', String(params.has_self_help))
  if (params?.e_filing !== undefined) searchParams.set('e_filing', String(params.e_filing))
  if (params?.offset !== undefined) searchParams.set('offset', String(params.offset))
  if (params?.limit !== undefined) searchParams.set('limit', String(params.limit))
  const query = searchParams.toString()
  return fetchApi<CourtLocationListResponse>(`/legal/courts${query ? `?${query}` : ''}`)
}

export async function getLegalCourt(courtId: number): Promise<CourtLocation> {
  return fetchApi<CourtLocation>(`/legal/courts/${courtId}`)
}

export async function updateCourt(courtId: number, data: Partial<CourtLocationCreateRequest>): Promise<CourtLocation> {
  return fetchApi<CourtLocation>(`/legal/courts/${courtId}`, {
    method: 'PATCH',
    body: JSON.stringify(data),
  })
}

// ==================== Provider Update ====================

export async function updateLegalProvider(
  providerId: number,
  data: Partial<LegalServiceProviderCreateRequest>
): Promise<LegalProvider> {
  return fetchApi<LegalProvider>(`/legal/providers/${providerId}`, {
    method: 'PATCH',
    body: JSON.stringify(data),
  })
}

// ==================== Clinic Update ====================

export async function updateLegalClinic(
  clinicId: number,
  data: Partial<LegalClinicCreateRequest>
): Promise<LegalClinic> {
  return fetchApi<LegalClinic>(`/legal/clinics/${clinicId}`, {
    method: 'PATCH',
    body: JSON.stringify(data),
  })
}

// ==================== Deadline Rules ====================

export interface DeadlineRule {
  id: number
  name: string
  slug: string
  description: string | null
  deadline_type: string
  days: number
  use_business_days: boolean
  exclude_holidays: boolean
  start_event: string | null
  legal_citation: string | null
  jurisdiction: string | null
  court_type: string | null
}

export async function getDeadlineRules(params?: {
  deadline_type?: string
  jurisdiction?: string
  topic_id?: number
}): Promise<DeadlineRule[]> {
  const searchParams = new URLSearchParams()
  if (params?.deadline_type) searchParams.set('deadline_type', params.deadline_type)
  if (params?.jurisdiction) searchParams.set('jurisdiction', params.jurisdiction)
  if (params?.topic_id !== undefined) searchParams.set('topic_id', String(params.topic_id))
  const query = searchParams.toString()
  return fetchApi<DeadlineRule[]>(`/legal/deadlines/rules${query ? `?${query}` : ''}`)
}

// ==================== Packets API Functions ====================

export interface LegalFormPacketListResponse {
  packets: LegalFormPacketSummary[]
  total: number
  limit: number
  offset: number
}

export async function getLegalFormPackets(params?: {
  topic_id?: number
  jurisdiction?: string
  is_active?: boolean
  offset?: number
  limit?: number
}): Promise<LegalFormPacketListResponse> {
  const searchParams = new URLSearchParams()
  if (params?.topic_id !== undefined) searchParams.set('topic_id', String(params.topic_id))
  if (params?.jurisdiction) searchParams.set('jurisdiction', params.jurisdiction)
  if (params?.is_active !== undefined) searchParams.set('is_active', String(params.is_active))
  if (params?.offset !== undefined) searchParams.set('offset', String(params.offset))
  if (params?.limit !== undefined) searchParams.set('limit', String(params.limit))
  const query = searchParams.toString()
  return fetchApi<LegalFormPacketListResponse>(`/legal/packets${query ? `?${query}` : ''}`)
}

export async function getLegalFormPacket(packetId: number): Promise<LegalFormPacket> {
  return fetchApi<LegalFormPacket>(`/legal/packets/${packetId}`)
}


export async function downloadPacketPdf(packetId: number): Promise<Blob> {
  const resp = await fetch(`/api/v1/legal/packets/${packetId}/pdf`)
  if (!resp.ok) throw new Error('Failed to download packet PDF')
  return resp.blob()
}

// ==================== Reviews / Audit ====================

export interface LegalReviewCycle {
  id: number
  document: { id: number; title: string; document_number?: string | null } | null
  status: string
  due_date: string | null
  scheduled_date: string | null
  assigned_to: { id: number; name: string } | null
  review_count: number
}

export interface LegalReviewCycleListResponse {
  review_cycles: LegalReviewCycle[]
  total: number
}

export async function getLegalReviewCycles(params?: {
  status?: string
  overdue?: boolean
  upcoming_days?: number
  limit?: number
  offset?: number
}): Promise<LegalReviewCycleListResponse> {
  const searchParams = new URLSearchParams()
  if (params?.status) searchParams.set('status', params.status)
  if (params?.overdue !== undefined) searchParams.set('overdue', String(params.overdue))
  if (params?.upcoming_days !== undefined) searchParams.set('upcoming_days', String(params.upcoming_days))
  if (params?.limit !== undefined) searchParams.set('limit', String(params.limit))
  if (params?.offset !== undefined) searchParams.set('offset', String(params.offset))
  const query = searchParams.toString()
  return fetchApi<LegalReviewCycleListResponse>(`/legal/reviews/cycles${query ? `?${query}` : ''}`)
}
