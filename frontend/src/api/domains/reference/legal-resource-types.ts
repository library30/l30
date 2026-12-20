/**
 * SPDX-FileCopyrightText: 2026 Luminary Nerds
 * SPDX-License-Identifier: AGPL-3.0-or-later
 */
// Legal resources types: topics, guides, forms, providers, clinics, courts.

// ==================== Legal Resources Types ====================

export interface LegalTopic {
  id: number
  name: string
  slug: string
  description: string | null
  parent_id: number | null
  display_order: number
  icon: string | null
  color: string | null
  is_active: boolean
  is_featured: boolean
  keywords: string[]
  meta_description: string | null
  related_resources: Record<string, unknown>[]
  view_count: number
  created_at: string
  updated_at: string | null
}

export interface LegalTopicListResponse {
  topics: LegalTopic[]
  total: number
  limit: number
  offset: number
}

export interface LegalGuide {
  id: number
  title: string
  slug: string
  topic_id: number | null
  summary: string | null
  content: string | null
  reading_level: string
  steps: Record<string, unknown>[]
  related_form_ids: number[]
  related_guide_ids: number[]
  flowchart_image_url: string | null
  timeline_description: string | null
  cost_breakdown: Record<string, unknown>[]
  common_scenarios: Record<string, unknown>[]
  when_need_lawyer: string | null
  video_url: string | null
  printable_checklist: Record<string, unknown>[]
  languages_available: string[]
  is_published: boolean
  is_featured: boolean
  view_count: number
  helpful_count: number
  not_helpful_count: number
  topic_name: string | null
  created_at: string
}

export interface LegalGuideSummary {
  id: number
  title: string
  slug: string
  summary: string | null
  reading_level: string
  is_published: boolean
  is_featured: boolean
  topic_id: number | null
  topic_name: string | null
  helpful_count?: number
  not_helpful_count?: number
  last_reviewed_at?: string | null
}

export interface LegalGuideListResponse {
  guides: LegalGuideSummary[]
  total: number
  limit: number
  offset: number
}

export interface LegalForm {
  id: number
  title: string
  form_number: string | null
  plain_language_title: string | null
  jurisdiction: string
  difficulty_level: 'simple' | 'moderate' | 'complex'
  filing_fee: number | null
  languages_available: string[]
  status: string
  topic_id: number | null
  topic_name: string | null
  description: string | null
  when_to_use: string | null
  form_url: string | null
  instructions_url: string | null
  last_reviewed_at?: string | null
}

export interface LegalFormListResponse {
  forms: LegalForm[]
  total: number
  limit: number
  offset: number
}

export interface LegalClinic {
  id: number
  title: string
  topic_id: number | null
  description: string | null
  date: string
  start_time: string
  end_time: string
  is_virtual: boolean
  virtual_link: string | null
  location_name: string | null
  location_address: string | null
  capacity: number
  current_registrations: number
  spots_available: number
  status: string
  eligibility_notes: string | null
  what_to_bring: Record<string, unknown>[]
  languages_available: string[]
  topic_name: string | null
  provider_name: string | null
  latitude: number | null
  longitude: number | null
}

export interface LegalClinicSummary {
  id: number
  title: string
  date: string
  start_time: string
  end_time: string
  is_virtual: boolean
  location_name: string | null
  status: string
  current_registrations: number
  capacity: number
  spots_available: number
  topic_name: string | null
  latitude: number | null
  longitude: number | null
}

export interface LegalClinicListResponse {
  clinics: LegalClinicSummary[]
  total: number
  limit: number
  offset: number
}

export interface LegalProvider {
  id: number
  name: string
  slug: string
  provider_type: string
  description: string | null
  services: Record<string, unknown>[]
  phone: string | null
  email: string | null
  website: string | null
  address_line1: string | null
  city: string | null
  state: string | null
  zip_code: string | null
  hours: Record<string, unknown>
  languages_spoken: string[]
  accepts_walkins: boolean
  virtual_services: boolean
  is_active: boolean
}

export interface LegalProviderSummary {
  id: number
  name: string
  slug: string
  provider_type: string
  city: string | null
  state: string | null
  phone: string | null
  languages_spoken: string[]
  accepts_walkins: boolean
  virtual_services: boolean
  is_active: boolean
}

export interface LegalProviderListResponse {
  providers: LegalProviderSummary[]
  total: number
  limit: number
  offset: number
}

export interface LegalDisclaimer {
  disclaimer_text: string
  emergency_contacts: { name: string; phone: string; description?: string; is_24_7?: boolean }[]
  quick_exit_enabled: boolean
}
