/**
 * SPDX-FileCopyrightText: 2026 Luminary Nerds
 * SPDX-License-Identifier: AGPL-3.0-or-later
 */
// Legal collections: types and API.
import { fetchApi } from '@/lib/api-client'

// ==================== Legal Collections (Phase 1 Expansion) ====================

export interface LegalCollection {
  id: number
  title: string
  slug: string
  description: string
  situation: string
  guide_ids: number[]
  form_ids: number[]
  clinic_ids: number[]
  provider_ids: number[]
  glossary_term_ids: number[]
  estimated_time_minutes: number | null
  complexity_level: 'beginner' | 'intermediate' | 'advanced' | null
  success_outcomes: string[]
  reading_level: string
  step_by_step_summary: Record<string, unknown>[]
  icon: string | null
  color_code: string | null
  available_languages: string[]
  // Librarian recommendations - Priority 1
  estimated_cost_min: number
  estimated_cost_max: number | null
  cost_description: string | null
  fee_waiver_available: boolean
  resource_details: Record<string, unknown>[]
  last_reviewed_date: string | null
  view_count: number
  click_through_count: number
  completion_count: number
  helpful_count: number
  unhelpful_count: number
  is_published: boolean
  is_featured: boolean
  display_order: number
  created_at: string
  updated_at: string | null
  created_by_id: number | null
}

export interface LegalCollectionListResponse {
  collections: LegalCollection[]
  total: number
  limit: number
  offset: number
}

export async function getLegalCollections(params?: {
  situation?: string
  is_featured?: boolean
  limit?: number
  offset?: number
}): Promise<LegalCollectionListResponse> {
  const searchParams = new URLSearchParams()
  if (params?.situation) searchParams.append('situation', params.situation)
  if (params?.is_featured !== undefined) searchParams.append('is_featured', String(params.is_featured))
  if (params?.limit) searchParams.append('limit', String(params.limit))
  if (params?.offset) searchParams.append('offset', String(params.offset))

  const query = searchParams.toString()
  return fetchApi<LegalCollectionListResponse>(`/legal/collections${query ? `?${query}` : ''}`)
}

export async function getLegalCollection(collectionId: number): Promise<LegalCollection> {
  return fetchApi<LegalCollection>(`/legal/collections/${collectionId}`)
}

export async function getLegalCollectionBySlug(slug: string): Promise<LegalCollection> {
  return fetchApi<LegalCollection>(`/legal/collections/slug/${slug}`)
}

export async function recordCollectionFeedback(
  collectionId: number,
  wasHelpful: boolean
): Promise<{ status: string }> {
  return fetchApi<{ status: string }>(`/legal/collections/${collectionId}/helpful`, {
    method: 'POST',
    body: JSON.stringify({ was_helpful: wasHelpful }),
  })
}
