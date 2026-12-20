/**
 * SPDX-FileCopyrightText: 2026 Luminary Nerds
 * SPDX-License-Identifier: AGPL-3.0-or-later
 */
// Legal resources API: read (GET) calls.
import { fetchApi } from '@/lib/api-client'
import type { LegalClinic, LegalClinicListResponse, LegalClinicSummary, LegalDisclaimer, LegalForm, LegalFormListResponse, LegalGuide, LegalGuideListResponse, LegalProvider, LegalProviderListResponse, LegalTopic, LegalTopicListResponse } from './legal-resource-types'

// ==================== API Functions ====================

export async function getLegalDisclaimer(): Promise<LegalDisclaimer> {
  return fetchApi<LegalDisclaimer>('/legal/disclaimer')
}

export async function getLegalTopics(params?: {
  parent_id?: number
  is_active?: boolean
  is_featured?: boolean
  offset?: number
  limit?: number
}, lang?: string): Promise<LegalTopicListResponse> {
  const searchParams = new URLSearchParams()
  if (params?.parent_id !== undefined) searchParams.set('parent_id', String(params.parent_id))
  if (params?.is_active !== undefined) searchParams.set('is_active', String(params.is_active))
  if (params?.is_featured !== undefined) searchParams.set('is_featured', String(params.is_featured))
  if (params?.offset !== undefined) searchParams.set('offset', String(params.offset))
  if (params?.limit !== undefined) searchParams.set('limit', String(params.limit))
  if (lang && lang !== 'en') searchParams.set('lang', lang)

  const query = searchParams.toString()
  return fetchApi<LegalTopicListResponse>(`/legal/topics${query ? `?${query}` : ''}`)
}

export async function getLegalTopic(topicId: number): Promise<LegalTopic> {
  return fetchApi<LegalTopic>(`/legal/topics/${topicId}`)
}

export async function getLegalGuides(params?: {
  topic_id?: number
  is_featured?: boolean
  reading_level?: string
  offset?: number
  limit?: number
}): Promise<LegalGuideListResponse> {
  const searchParams = new URLSearchParams()
  if (params?.topic_id !== undefined) searchParams.set('topic_id', String(params.topic_id))
  if (params?.is_featured !== undefined) searchParams.set('is_featured', String(params.is_featured))
  if (params?.reading_level) searchParams.set('reading_level', params.reading_level)
  if (params?.offset !== undefined) searchParams.set('offset', String(params.offset))
  if (params?.limit !== undefined) searchParams.set('limit', String(params.limit))

  const query = searchParams.toString()
  return fetchApi<LegalGuideListResponse>(`/legal/guides${query ? `?${query}` : ''}`)
}

export async function getLegalGuide(guideId: number): Promise<LegalGuide> {
  return fetchApi<LegalGuide>(`/legal/guides/${guideId}`)
}

export async function getLegalGuideBySlug(slug: string): Promise<LegalGuide> {
  return fetchApi<LegalGuide>(`/legal/guides/slug/${slug}`)
}

export async function getLegalForms(params?: {
  topic_id?: number
  jurisdiction?: string
  court_type?: string
  difficulty_level?: string
  language?: string
  query?: string
  offset?: number
  limit?: number
}): Promise<LegalFormListResponse> {
  const searchParams = new URLSearchParams()
  if (params?.topic_id !== undefined) searchParams.set('topic_id', String(params.topic_id))
  if (params?.jurisdiction) searchParams.set('jurisdiction', params.jurisdiction)
  if (params?.court_type) searchParams.set('court_type', params.court_type)
  if (params?.difficulty_level) searchParams.set('difficulty_level', params.difficulty_level)
  if (params?.language) searchParams.set('language', params.language)
  if (params?.query) searchParams.set('query', params.query)
  if (params?.offset !== undefined) searchParams.set('offset', String(params.offset))
  if (params?.limit !== undefined) searchParams.set('limit', String(params.limit))

  const query = searchParams.toString()
  return fetchApi<LegalFormListResponse>(`/legal/forms${query ? `?${query}` : ''}`)
}

export async function getLegalForm(formId: number): Promise<LegalForm> {
  return fetchApi<LegalForm>(`/legal/forms/${formId}`)
}

export async function getLegalClinics(params?: {
  topic_id?: number
  provider_id?: number
  from_date?: string
  to_date?: string
  is_virtual?: boolean
  offset?: number
  limit?: number
}): Promise<LegalClinicListResponse> {
  const searchParams = new URLSearchParams()
  if (params?.topic_id !== undefined) searchParams.set('topic_id', String(params.topic_id))
  if (params?.provider_id !== undefined) searchParams.set('provider_id', String(params.provider_id))
  if (params?.from_date) searchParams.set('from_date', params.from_date)
  if (params?.to_date) searchParams.set('to_date', params.to_date)
  if (params?.is_virtual !== undefined) searchParams.set('is_virtual', String(params.is_virtual))
  if (params?.offset !== undefined) searchParams.set('offset', String(params.offset))
  if (params?.limit !== undefined) searchParams.set('limit', String(params.limit))

  const query = searchParams.toString()
  return fetchApi<LegalClinicListResponse>(`/legal/clinics${query ? `?${query}` : ''}`)
}

export async function getUpcomingLegalClinics(params?: {
  days?: number
  limit?: number
}): Promise<LegalClinicSummary[]> {
  const searchParams = new URLSearchParams()
  if (params?.days !== undefined) searchParams.set('days', String(params.days))
  if (params?.limit !== undefined) searchParams.set('limit', String(params.limit))

  const query = searchParams.toString()
  return fetchApi<LegalClinicSummary[]>(`/legal/clinics/upcoming${query ? `?${query}` : ''}`)
}

export async function getLegalClinic(clinicId: number): Promise<LegalClinic> {
  return fetchApi<LegalClinic>(`/legal/clinics/${clinicId}`)
}

export interface GeocodePreviewResponse {
  latitude: number | null
  longitude: number | null
  status: 'success' | 'failed'
}

export async function geocodePreview(address: string): Promise<GeocodePreviewResponse> {
  return fetchApi(`/legal/clinics/geocode-preview?address=${encodeURIComponent(address)}`, {
    method: 'POST',
  })
}

export async function getLegalProviders(params?: {
  provider_type?: string
  topic_id?: number
  city?: string
  state?: string
  language?: string
  accepts_walkins?: boolean
  virtual_services?: boolean
  is_active?: boolean
  offset?: number
  limit?: number
}): Promise<LegalProviderListResponse> {
  const searchParams = new URLSearchParams()
  if (params?.provider_type) searchParams.set('provider_type', params.provider_type)
  if (params?.topic_id !== undefined) searchParams.set('topic_id', String(params.topic_id))
  if (params?.city) searchParams.set('city', params.city)
  if (params?.state) searchParams.set('state', params.state)
  if (params?.language) searchParams.set('language', params.language)
  if (params?.accepts_walkins !== undefined) searchParams.set('accepts_walkins', String(params.accepts_walkins))
  if (params?.virtual_services !== undefined) searchParams.set('virtual_services', String(params.virtual_services))
  if (params?.offset !== undefined) searchParams.set('offset', String(params.offset))
  if (params?.limit !== undefined) searchParams.set('limit', String(params.limit))

  const query = searchParams.toString()
  return fetchApi<LegalProviderListResponse>(`/legal/providers${query ? `?${query}` : ''}`)
}

export async function getLegalProvider(providerId: number): Promise<LegalProvider> {
  return fetchApi<LegalProvider>(`/legal/providers/${providerId}`)
}
