/**
 * SPDX-FileCopyrightText: 2026 Luminary Nerds
 * SPDX-License-Identifier: AGPL-3.0-or-later
 */
// Staff patron account types: account management, merge history, deceased/estate, activity timeline, photo, profile.
import type { Patron } from './patrons-types'

// ==================== Patron Account Management Types ====================

export interface PasswordResetRequest {
  send_email?: boolean
  generate_temp_code?: boolean
}

export interface PasswordResetResponse {
  message: string
  email_sent: boolean
  temp_code?: string
  last_password_change?: string
}

export interface PasswordInfo {
  patron_id: number
  last_password_change: string
  password_change_count: number
  has_pending_reset: boolean
}

export interface DuplicatePatron {
  id: number
  email: string
  first_name: string
  last_name: string
  phone?: string
  library_card?: string
  created_at: string
  is_active: boolean
  match_type: string
  match_score: number
  total_checkouts: number
  total_holds: number
  fines_balance: number
}

export interface DuplicateSearchResponse {
  patron_id: number
  duplicates: DuplicatePatron[]
  search_criteria: {
    email: string
    name: string
    phone?: string
  }
}

export interface MergeRequest {
  primary_patron_id: number
  secondary_patron_id: number
  merge_checkouts?: boolean
  merge_holds?: boolean
  merge_fines?: boolean
  merge_history?: boolean
}

export interface MergePreview {
  primary_patron: {
    id: number
    email: string
    name: string
    library_card?: string
    created_at: string
  }
  secondary_patron: {
    id: number
    email: string
    name: string
    library_card?: string
    created_at: string
  }
  checkouts_to_transfer: number
  holds_to_transfer: number
  fines_to_transfer: number
  history_records_to_transfer: number
}

export interface MergeResponse {
  message: string
  merged_patron_id: number
  deleted_patron_id: number
  checkouts_transferred: number
  holds_transferred: number
  fines_transferred: number
  history_transferred: number
}

export interface LibraryCardData {
  patron_id: number
  patron_name: string
  library_card_number: string
  barcode_value: string
  library_name: string
  library_logo_url?: string
  expiration_date?: string
  card_type: 'standard' | 'youth' | 'senior'
  issue_date: string
  patron_photo_url?: string
}

export interface CardPrintedRequest {
  card_type?: string
  is_replacement?: boolean
  reason?: string
}

export interface CardPrintHistory {
  id: number
  printed_at: string
  card_type: string
  is_replacement: boolean
  reason?: string
  printed_by_id: number
  printed_by_name: string
}

export interface CardPrintedResponse {
  message: string
  print_count: number
  print_history: CardPrintHistory[]
}

export interface AccountSettings {
  patron_id: number
  notification_email: boolean
  notification_sms: boolean
  notification_hold_ready: boolean
  notification_due_reminder: boolean
  notification_overdue: boolean
  checkout_limit: number
  hold_limit: number
  saved_searches_count: number
  reading_lists_count: number
  communication_preferences?: Record<string, unknown>
  display_preferences?: Record<string, unknown>
}

export interface AccountSettingsUpdate {
  notification_email?: boolean | undefined
  notification_sms?: boolean | undefined
  notification_hold_ready?: boolean | undefined
  notification_due_reminder?: boolean | undefined
  notification_overdue?: boolean | undefined
  checkout_limit?: number | undefined
  hold_limit?: number | undefined
  communication_preferences?: Record<string, unknown> | undefined
  display_preferences?: Record<string, unknown> | undefined
}

// ==================== Merge History Types ====================

export interface MergeAuditLog {
  id: number
  merged_at: string
  merged_by_id?: number
  merged_by_name?: string
  primary_patron_id?: number
  secondary_patron_id: number
  deleted_patron_email?: string
  deleted_patron_name?: string
  checkouts_transferred: number
  holds_transferred: number
  fines_transferred: number
  reading_lists_transferred: number
  favorites_transferred: number
  total_items_transferred: number
  has_archived_data: boolean
}

export interface MergeHistoryResponse {
  patron_id: number
  as_primary: MergeAuditLog[]
  as_secondary: MergeAuditLog[]
  total_merges: number
}

export interface MergeAuditDetails {
  id: number
  merged_at: string
  merged_by?: {
    id: number
    name: string
    email: string
  }
  primary_patron?: {
    id: number
    name: string
    email: string
    library_card?: string
  }
  primary_patron_id?: number
  secondary_patron_id: number
  data_transferred: {
    checkouts: Array<{ id: number; item_id: number; status?: string }>
    holds: Array<{ id: number; item_id: number; status?: string }>
    fines: Array<{ id: number; amount: string; status?: string }>
    reading_lists: Array<{ id: number; name: string }>
    favorites: Array<{ id: number; catalog_item_id: number }>
  }
  data_archived: {
    user: {
      id: number
      email: string
      first_name: string
      last_name: string
      phone?: string
      address?: string
      library_card?: string
    }
    checkouts: Array<{ id: number; item_id: number; status?: string }>
    holds: Array<{ id: number; item_id: number; status?: string }>
    fines: Array<{ id: number; amount: string; status?: string }>
    reading_lists: Array<{ id: number; name: string }>
    favorites: Array<{ id: number; catalog_item_id: number }>
  }
  checkouts_transferred: number
  holds_transferred: number
  fines_transferred: number
  reading_lists_transferred: number
  favorites_transferred: number
  total_items_transferred: number
  notes?: string
  ip_address?: string
  created_at: string
}

// ==================== Deceased/Estate Management Types ====================

export interface MarkDeceasedRequest {
  date_of_death?: string
  estate_contact_name?: string
  estate_contact_email?: string
  estate_contact_phone?: string
  notes?: string
}

export interface DeceasedPatronResponse {
  message: string
  patron_id: number
  patron_name: string
  date_of_death?: string
  outstanding_checkouts: number
  outstanding_holds: number
  outstanding_fines_amount: number
  estate_followup_required: boolean
  estate_contact_name?: string
  estate_contact_email?: string
  notification_sent: boolean
}

export interface EstateOutstandingItem {
  checkout_id: number
  item_id: number
  title: string
  author?: string
  barcode?: string
  checked_out_at?: string
  due_date?: string
  status: string
}

export interface EstateFine {
  fine_id: number
  type: string
  amount: number
  amount_paid: number
  amount_due: number
  description?: string
  created_at?: string
}

export interface EstateOutstandingResponse {
  patron_id: number
  patron_name: string
  date_of_death?: string
  estate_contact_name?: string
  estate_contact_email?: string
  estate_contact_phone?: string
  checkouts: EstateOutstandingItem[]
  fines: EstateFine[]
  total_fines_amount: number
  notes?: string
}

export interface EstateContactUpdate {
  estate_contact_name?: string
  estate_contact_email?: string
  estate_contact_phone?: string
  notes?: string
}

export interface EstateResolvedResponse {
  message: string
  patron_id: number
  estate_followup_required: boolean
}

// ==================== Patron Activity Timeline Types ====================

export type PatronActivityType =
  | 'checkout'
  | 'return'
  | 'renewal'
  | 'fine_created'
  | 'fine_paid'
  | 'fine_waived'
  | 'hold_placed'
  | 'hold_fulfilled'
  | 'hold_cancelled'
  | 'hold_expired'
  | 'account_blocked'
  | 'account_unblocked'
  | 'account_created'
  | 'profile_updated'

export interface PatronActivity {
  id: number
  patron_id: number
  staff_id: number | null
  staff_name: string | null
  activity_type: PatronActivityType
  type?: PatronActivityType
  description: string
  item_id: number | null
  item_title: string | null
  item_author: string | null
  fine_id: number | null
  fine_amount: string | null
  checkout_id: number | null
  hold_id: number | null
  metadata: string | null
  created_at: string
}

export interface PatronActivityListResponse {
  activities: PatronActivity[]
  total: number
  page: number
  per_page: number
  has_more: boolean
}

// ==================== Patron Photo Types ====================

export interface PatronPhotoUpload {
  photo_data: string
  content_type: string
}

export interface PatronPhotoResponse {
  photo_url: string
  message: string
}

// ==================== Enhanced Patron Profile Types ====================

export interface EnhancedPatronProfile extends Patron {
  emergency_contact_name?: string
  emergency_contact_phone?: string
  preferred_contact_method?: 'email' | 'phone' | 'mail'
  language_preference?: string
  accessibility_needs?: string
  patron_type?: 'adult' | 'teen' | 'child'
  custom_fields?: string
  photo_url?: string
  date_of_birth?: string
}

export interface PatronProfileUpdate {
  first_name?: string
  last_name?: string
  phone?: string
  address?: string
  emergency_contact_name?: string
  emergency_contact_phone?: string
  preferred_contact_method?: 'email' | 'phone' | 'mail'
  language_preference?: string
  accessibility_needs?: string
  patron_type?: 'adult' | 'teen' | 'child'
  custom_fields?: string
  date_of_birth?: string
}
