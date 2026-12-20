/**
 * SPDX-FileCopyrightText: 2026 Luminary Nerds
 * SPDX-License-Identifier: AGPL-3.0-or-later
 */
// Request payload types for the legal resources API.

// ==================== Request Types ====================

export interface LegalTopicCreateRequest {
  name: string
  slug: string
  description?: string | null
  parent_id?: number | null
  display_order?: number
  icon?: string | null
  color?: string | null
  is_active?: boolean
  is_featured?: boolean
  keywords?: string[]
  meta_description?: string | null
  related_resources?: Record<string, unknown>[]
}

export interface LegalTopicUpdateRequest {
  name?: string
  slug?: string
  description?: string | null
  parent_id?: number | null
  display_order?: number
  icon?: string | null
  color?: string | null
  is_active?: boolean
  is_featured?: boolean
  keywords?: string[]
  meta_description?: string | null
  related_resources?: Record<string, unknown>[]
}

export interface LegalFormSearchRequest {
  query?: string
  topic_id?: number
  jurisdiction?: string
  court_type?: string
  difficulty_level?: 'simple' | 'moderate' | 'complex'
  language?: string
  has_fee_waiver?: boolean
  fillable_only?: boolean
}

export interface LegalFormCreateRequest {
  title: string
  form_number?: string | null
  topic_id?: number | null
  category?: string | null
  subcategory?: string | null
  jurisdiction: string
  jurisdiction_code?: string | null
  court_type?: string | null
  court_name?: string | null
  description?: string | null
  when_to_use?: string | null
  who_should_use?: string | null
  plain_language_title?: string | null
  form_url?: string | null
  instructions_url?: string | null
  example_url?: string | null
  page_count?: number | null
  filing_fee?: number | null
  fee_waiver_form_id?: number | null
  difficulty_level?: 'simple' | 'moderate' | 'complex'
  estimated_completion_time?: number | null
  notarization_required?: boolean
  signature_requirements?: string | null
  languages_available?: string[]
  screen_reader_friendly?: boolean
  large_print_available?: boolean
  fillable_pdf?: boolean
  version?: string | null
  effective_date?: string | null
  last_updated?: string | null
  change_notes?: string | null
  status?: string
  superseded_by_id?: number | null
  related_form_ids?: number[]
  common_mistakes?: Record<string, unknown>[]
  tips?: Record<string, unknown>[]
  field_help?: Record<string, unknown>
}

export interface LegalFormUpdateRequest {
  title?: string
  form_number?: string | null
  topic_id?: number | null
  category?: string | null
  subcategory?: string | null
  jurisdiction?: string
  jurisdiction_code?: string | null
  court_type?: string | null
  court_name?: string | null
  description?: string | null
  when_to_use?: string | null
  who_should_use?: string | null
  plain_language_title?: string | null
  form_url?: string | null
  instructions_url?: string | null
  example_url?: string | null
  page_count?: number | null
  filing_fee?: number | null
  fee_waiver_form_id?: number | null
  difficulty_level?: 'simple' | 'moderate' | 'complex'
  estimated_completion_time?: number | null
  notarization_required?: boolean
  signature_requirements?: string | null
  languages_available?: string[]
  screen_reader_friendly?: boolean
  large_print_available?: boolean
  fillable_pdf?: boolean
  version?: string | null
  effective_date?: string | null
  last_updated?: string | null
  change_notes?: string | null
  status?: string
  superseded_by_id?: number | null
  related_form_ids?: number[]
  common_mistakes?: Record<string, unknown>[]
  tips?: Record<string, unknown>[]
  field_help?: Record<string, unknown>
}

export interface LegalFormPacketItemCreate {
  form_id: number
  order?: number
  instructions?: string | null
  is_required?: boolean
  conditional_notes?: string | null
}

export interface LegalFormPacketCreateRequest {
  name: string
  slug: string
  topic_id?: number | null
  description?: string | null
  use_case?: string | null
  who_should_use?: string | null
  checklist?: Record<string, unknown>[]
  filing_sequence?: Record<string, unknown>[]
  total_filing_fee?: number | null
  estimated_total_time?: number | null
  timeline_description?: string | null
  cost_breakdown?: Record<string, unknown>[]
  instructions?: string | null
  related_guide_ids?: number[]
  jurisdiction?: string | null
  court_addresses?: Record<string, unknown>[]
  is_active?: boolean
  forms?: LegalFormPacketItemCreate[]
}

export interface LegalGuideCreateRequest {
  title: string
  slug: string
  topic_id?: number | null
  summary?: string | null
  content?: string | null
  reading_level?: string
  steps?: Record<string, unknown>[]
  related_form_ids?: number[]
  related_guide_ids?: number[]
  related_resource_urls?: Record<string, unknown>[]
  flowchart_data?: Record<string, unknown> | null
  flowchart_image_url?: string | null
  timeline_description?: string | null
  cost_breakdown?: Record<string, unknown>[]
  common_scenarios?: Record<string, unknown>[]
  when_need_lawyer?: string | null
  complexity_warning_signs?: string[]
  video_url?: string | null
  video_transcript?: string | null
  printable_checklist?: Record<string, unknown>[]
  languages_available?: string[]
  is_published?: boolean
  is_featured?: boolean
}

export interface LegalGuideUpdateRequest {
  title?: string
  slug?: string
  topic_id?: number | null
  summary?: string | null
  content?: string | null
  reading_level?: string
  steps?: Record<string, unknown>[]
  related_form_ids?: number[]
  related_guide_ids?: number[]
  related_resource_urls?: Record<string, unknown>[]
  flowchart_data?: Record<string, unknown> | null
  flowchart_image_url?: string | null
  timeline_description?: string | null
  cost_breakdown?: Record<string, unknown>[]
  common_scenarios?: Record<string, unknown>[]
  when_need_lawyer?: string | null
  complexity_warning_signs?: string[]
  video_url?: string | null
  video_transcript?: string | null
  printable_checklist?: Record<string, unknown>[]
  languages_available?: string[]
  is_published?: boolean
  is_featured?: boolean
}

export interface LegalServiceProviderSearchRequest {
  query?: string
  provider_type?: string
  topic_id?: number
  city?: string
  state?: string
  language?: string
  accepts_walkins?: boolean
  virtual_services?: boolean
  special_population?: string
}

export interface LegalServiceProviderCreateRequest {
  name: string
  slug: string
  provider_type: string
  description?: string | null
  services?: Record<string, unknown>[]
  topic_ids?: number[]
  eligibility_criteria?: string | null
  income_limits?: string | null
  income_limit_percentage?: number | null
  geographic_restrictions?: string | null
  other_requirements?: string | null
  phone?: string | null
  phone_toll_free?: string | null
  email?: string | null
  website?: string | null
  address_line1?: string | null
  address_line2?: string | null
  city?: string | null
  state?: string | null
  zip_code?: string | null
  hours?: Record<string, unknown>
  hours_notes?: string | null
  languages_spoken?: string[]
  accepts_walkins?: boolean
  appointment_required?: boolean
  wheelchair_accessible?: boolean
  virtual_services?: boolean
  specializations?: string[]
  special_populations?: string[]
  is_active?: boolean
}

export interface LegalClinicRegistrationCreateRequest {
  name: string
  email?: string | null
  phone?: string | null
  preferred_contact?: 'email' | 'phone' | 'text'
  accessibility_needs?: string | null
  language_preference?: string
  interpreter_needed?: boolean
  issue_description?: string | null
}

export interface LegalClinicCreateRequest {
  title: string
  topic_id?: number | null
  description?: string | null
  provider_id?: number | null
  date: string
  start_time: string
  end_time: string
  timezone?: string
  is_virtual?: boolean
  virtual_link?: string | null
  virtual_platform?: string | null
  location_name?: string | null
  location_address?: string | null
  location_room?: string | null
  capacity?: number
  waitlist_capacity?: number
  registration_required?: boolean
  registration_opens?: string | null
  registration_closes?: string | null
  eligibility_notes?: string | null
  what_to_bring?: Record<string, unknown>[]
  languages_available?: string[]
  interpreter_available?: boolean
  follow_up_resources?: Record<string, unknown>[]
  wheelchair_accessible?: boolean
  asl_interpreter?: boolean
  attorney_names?: string[]
  public_notes?: string | null
  internal_notes?: string | null
}

export interface CourtLocationCreateRequest {
  name: string
  code?: string | null
  court_type: string
  jurisdiction: string
  jurisdiction_code?: string | null
  address_line1: string
  address_line2?: string | null
  city: string
  state: string
  zip_code: string
  phone?: string | null
  phone_clerk?: string | null
  phone_self_help?: string | null
  fax?: string | null
  email?: string | null
  website?: string | null
  general_hours?: Record<string, unknown>
  filing_hours?: Record<string, unknown>
  self_help_hours?: Record<string, unknown>
  holiday_closures?: Record<string, unknown>[]
  has_self_help_center?: boolean
  self_help_services?: Record<string, unknown>[]
  self_help_appointment_required?: boolean
  self_help_appointment_url?: string | null
  e_filing_available?: boolean
  e_filing_url?: string | null
  e_filing_instructions?: string | null
  what_to_bring?: Record<string, unknown>[]
  dress_code?: string | null
  prohibited_items?: string[]
  parking_info?: string | null
  parking_cost?: number | null
  wheelchair_accessible?: boolean
  accessibility_notes?: string | null
  remote_hearings_available?: boolean
  remote_hearing_platform?: string | null
  remote_hearing_instructions?: string | null
  latitude?: number | null
  longitude?: number | null
  directions_notes?: string | null
  is_active?: boolean
}

export interface FormFinderWizardStartRequest {
  patron_id?: number | null
}

export interface FormFinderAnswerSubmitRequest {
  question_slug: string
  answer: string | string[]
}

export interface LegalGlossaryTermCreateRequest {
  term: string
  slug: string
  definition_simple?: string | null
  definition_standard: string
  definition_legal?: string | null
  pronunciation?: string | null
  pronunciation_audio_url?: string | null
  related_term_slugs?: string[]
  see_also?: string[]
  usage_example?: string | null
  context_notes?: string | null
  translations?: Record<string, unknown>
  translated_definitions?: Record<string, unknown>
  topic_ids?: number[]
  is_active?: boolean
}

export interface DeadlineCalculationRequest {
  rule_id?: number | null
  rule_slug?: string | null
  start_date: string
  reminder_email?: string | null
  reminder_phone?: string | null
  enable_reminders?: boolean
  user_notes?: string | null
}

export interface FeeWaiverEligibilityCheckRequest {
  jurisdiction: string
  household_size: number
  annual_income: number
  receives_public_benefits?: string[]
}

export interface ExpungementEligibilityCheckRequest {
  jurisdiction: string
  offense_category: string
  offense_type?: string | null
  conviction_date: string
  sentence_completed_date?: string | null
}
