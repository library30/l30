/**
 * SPDX-FileCopyrightText: 2026 Luminary Nerds
 * SPDX-License-Identifier: AGPL-3.0-or-later
 */
// Staff patron types: patrons, statistics, family links, blocks and status, bulk operations.
import type { Checkout } from '../circulation-api'
import type { components } from '@/api/generated/schema';

// ==================== Patron Types ====================

// Patron lifecycle status type
export type PatronStatus = 'active' | 'suspended' | 'blocked' | 'deceased'

export interface Patron {
  id: number
  email: string | null
  /** Masked email (e.g. j***@example.com) populated by the PII filter when the caller is below SENSITIVE clearance. */
  email_masked?: string | null
  first_name: string
  last_name: string
  role: string
  is_active: boolean
  library_card: string | null
  library_card_number?: string | null
  phone: string | null
  address: string | null
  created_at: string
  fines_balance?: number
  total_checkouts: number
  current_checkouts: number
  current_holds: number
  photo_url?: string
  card_expires_at?: string
  blocked?: boolean
  // Lifecycle status fields
  patron_status?: PatronStatus
  suspension_reason?: string | null
  suspended_until?: string | null
  suspended_at?: string | null
  block_reason?: string | null
  blocked_at?: string | null
  date_of_death?: string | null
  estate_contact_name?: string | null
  estate_followup_required?: boolean
  last_login?: string | null
  card_type?: string | null
  date_of_birth?: string | null
  preferred_contact_method?: "email" | "phone" | "mail" | null
  language_preference?: string | null
  accessibility_needs?: string | null
  emergency_contact_name?: string | null
  emergency_contact_phone?: string | null
  // Onboarding fields
  onboarding_completed_at?: string | null
  onboarding_skipped?: boolean
  // Teacher card linkage (set via PATCH /staff/patrons/{id}/teacher-card)
  school_id?: number | null
}

export interface PatronSearchResult {
  patrons: Patron[]
  total: number
  page: number
  per_page: number
}

// Advanced filter types
export type PatronSortField = components['schemas']['PatronSortField'];
export type SortDirection = components['schemas']['SortDirection'];
export type OverdueFilter = components['schemas']['OverdueFilter'];
export type CardStatusFilter = 'any' | 'active' | 'expiring_30d' | 'expiring_90d' | 'expired'
export interface PatronAdvancedFilters {
  memberSinceFrom?: string  // ISO date string
  memberSinceTo?: string    // ISO date string
  finesMin?: number
  finesMax?: number
  checkoutCountMin?: number
  hasOverdue?: OverdueFilter
  cardStatus?: CardStatusFilter
  sortBy?: PatronSortField
  sortDirection?: SortDirection
}

export interface FilterPreset {
  id: string
  name: string
  filters: PatronAdvancedFilters & { statusFilter?: 'all' | 'active' | 'blocked' }
  createdAt: string
}

export interface PatronCheckout extends Checkout {
  patron_name?: string
  patron_email?: string
  barcode?: string
}

// ==================== Patron Statistics Types ====================

export interface AtRiskCounts {
  patrons_with_many_overdue: number
  patrons_with_high_fines: number
  inactive_patrons: number
}

export interface ExpiringCardsCounts {
  expiring_within_30d: number
  expiring_within_90d: number
  expired: number
}

export interface AtRiskPatron {
  id: number
  first_name: string
  last_name: string
  email: string
  library_card: string | null
  overdue_count: number
  fines_balance: number
  last_activity_date: string | null
}

export interface PatronStatistics {
  total_patrons: number
  active_patrons: number
  blocked_patrons: number
  new_this_week: number
  new_this_month: number
  total_fines_outstanding: number
  total_overdue_items: number
  at_risk_counts: AtRiskCounts
  expiring_cards_counts?: ExpiringCardsCounts
  patrons_with_many_overdue: AtRiskPatron[]
  patrons_with_high_fines: AtRiskPatron[]
  inactive_patrons: AtRiskPatron[]
}

// ==================== Family / Linked Accounts Types ====================

export interface LinkedAccountInfo {
  id: number
  first_name: string
  last_name: string
  email: string
  library_card: string | null
  is_active: boolean
}

export interface PatronFamilyResponse {
  patron_id: number
  parent_guardian: LinkedAccountInfo | null
  children: LinkedAccountInfo[]
}

// ==================== Block / Status Types ====================

export interface BlockPatronRequest {
  reason?: string
}

export interface BlockPatronResponse {
  patron: Patron
  message: string
}

export interface UpdatePatronStatusRequest {
  status: PatronStatus
  reason?: string
  suspended_until?: string
  date_of_death?: string
  estate_contact_name?: string
  estate_followup_required?: boolean
}

export interface UpdatePatronStatusResponse {
  patron: Patron
  message: string
  previous_status: PatronStatus
}

// ==================== Bulk Operations Types ====================

export interface BulkBlockRequest {
  patron_ids: number[]
  blocked: boolean
  reason?: string
}

export interface BulkBlockResponse {
  success: boolean
  processed_count: number
  failed_ids: number[]
  message: string
}

export interface BulkWaiveFinesRequest {
  patron_ids: number[]
  reason: string
}

export interface BulkWaiveFinesResponse {
  success: boolean
  patrons_processed: number
  fines_waived: number
  total_amount_waived: number
  failed_ids: number[]
  message: string
}

export interface BulkNotificationRequest {
  patron_ids: number[]
  subject: string
  message: string
  notification_type?: 'general' | 'reminder' | 'alert'
}

export interface BulkNotificationResponse {
  success: boolean
  sent_count: number
  failed_ids: number[]
  message: string
}

export interface PatronExportData {
  id: number
  first_name: string
  last_name: string
  email: string
  library_card: string | null
  phone: string | null
  address: string | null
  is_active: boolean
  created_at: string
  fines_balance: number
  current_checkouts: number
  current_holds: number
  total_checkouts: number
}

export interface PatronExportResponse {
  patrons: PatronExportData[]
  total_count: number
  exported_at: string
}
