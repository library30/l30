/**
 * SPDX-FileCopyrightText: 2026 Luminary Nerds
 * SPDX-License-Identifier: AGPL-3.0-or-later
 */
// Response types for the legal resources API.
import type { LegalForm, LegalGuideSummary } from './legal-resource-types'

// ==================== Response Types ====================

export interface LegalClinicRegistration {
  id: number
  clinic_id: number
  patron_id: number | null
  name: string
  email: string | null
  phone: string | null
  preferred_contact: string
  status: string
  waitlist_position: number | null
  accessibility_needs: string | null
  language_preference: string
  interpreter_needed: boolean
  issue_description: string | null
  confirmation_sent: boolean
  reminder_sent: boolean
  checked_in_at: string | null
  created_at: string
  clinic_title: string | null
  clinic_date: string | null
}

export interface FormFinderQuestion {
  id: number
  slug: string
  question_text: string
  help_text: string | null
  question_type: string
  options: Record<string, unknown>[]
  required: boolean
  category: string | null
}

export interface FormFinderWizardResponse {
  session_token: string
  current_step: string | null
  status: string
  next_question: FormFinderQuestion | null
  progress_percentage: number
}

export interface FormFinderResultsResponse {
  session_token: string
  recommended_forms: LegalForm[]
  recommended_packets: LegalFormPacketSummary[]
  recommended_guides: LegalGuideSummary[]
  jurisdiction_state: string | null
  jurisdiction_county: string | null
  court_type_determined: string | null
  printable_checklist: Record<string, unknown>[]
}

export interface LegalFormPacketSummary {
  id: number
  name: string
  slug: string
  description: string | null
  jurisdiction: string | null
  total_filing_fee: number | null
  form_count: number
  is_active: boolean
  topic_name: string | null
}

export interface LegalFormPacket {
  id: number
  name: string
  slug: string
  topic_id: number | null
  description: string | null
  use_case: string | null
  who_should_use: string | null
  checklist: Record<string, unknown>[]
  filing_sequence: Record<string, unknown>[]
  total_filing_fee: number | null
  estimated_total_time: number | null
  timeline_description: string | null
  cost_breakdown: Record<string, unknown>[]
  instructions: string | null
  related_guide_ids: number[]
  jurisdiction: string | null
  court_addresses: Record<string, unknown>[]
  is_active: boolean
  download_count: number
  view_count: number
  created_at: string
  updated_at: string | null
  created_by_id: number | null
  forms: LegalFormPacketItem[]
  topic_name: string | null
}

export interface LegalFormPacketItem {
  id: number
  packet_id: number
  form_id: number
  order: number
  instructions: string | null
  is_required: boolean
  conditional_notes: string | null
  form_title: string | null
  form_number: string | null
}

export interface LegalGlossaryTerm {
  id: number
  term: string
  slug: string
  definition_simple: string | null
  definition_standard: string
  definition_legal: string | null
  pronunciation: string | null
  pronunciation_audio_url: string | null
  related_term_slugs: string[]
  see_also: string[]
  usage_example: string | null
  context_notes: string | null
  translations: Record<string, unknown>
  translated_definitions: Record<string, unknown>
  topic_ids: number[]
  is_active: boolean
  view_count: number
  created_at: string
  updated_at: string | null
}

export interface DeadlineCalculationResponse {
  id: number
  rule_name: string
  start_date: string
  deadline_date: string
  days_until_deadline: number
  warning_dates: string[]
  reminders_enabled: boolean
  user_notes: string | null
}

export interface FeeWaiverEligibilityResponse {
  is_eligible: boolean
  eligibility_reason: string
  automatic_eligibility: boolean
  partial_waiver_available: boolean
  payment_plan_available: boolean
  form_id: number | null
  form_title: string | null
  required_documentation: string[]
  next_steps: string[]
}

export interface ExpungementEligibilityResponse {
  is_eligible: boolean
  eligibility_notes: string
  waiting_period_met: boolean
  waiting_period_end_date: string | null
  requirements: string[]
  exclusions: string[]
  form_ids: number[]
  estimated_timeline: string | null
  estimated_cost: number | null
}

export interface WizardHelpResponse {
  status: string
  message: string
  next_steps: string[]
}

export interface CourtLocation {
  id: number
  name: string
  code: string | null
  court_type: string
  jurisdiction: string
  jurisdiction_code: string | null
  address_line1: string
  address_line2: string | null
  city: string
  state: string
  zip_code: string
  phone: string | null
  phone_clerk: string | null
  phone_self_help: string | null
  fax: string | null
  email: string | null
  website: string | null
  general_hours: Record<string, unknown>
  filing_hours: Record<string, unknown>
  self_help_hours: Record<string, unknown>
  holiday_closures: Record<string, unknown>[]
  has_self_help_center: boolean
  self_help_services: Record<string, unknown>[]
  self_help_appointment_required: boolean
  self_help_appointment_url: string | null
  e_filing_available: boolean
  e_filing_url: string | null
  e_filing_instructions: string | null
  what_to_bring: Record<string, unknown>[]
  dress_code: string | null
  prohibited_items: string[]
  parking_info: string | null
  parking_cost: number | null
  wheelchair_accessible: boolean
  accessibility_notes: string | null
  remote_hearings_available: boolean
  remote_hearing_platform: string | null
  remote_hearing_instructions: string | null
  latitude: number | null
  longitude: number | null
  directions_notes: string | null
  is_active: boolean
  created_at: string
  updated_at: string | null
  created_by_id: number | null
}
