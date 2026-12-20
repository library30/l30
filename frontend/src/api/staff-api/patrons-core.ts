/**
 * SPDX-FileCopyrightText: 2026 Luminary Nerds
 * SPDX-License-Identifier: AGPL-3.0-or-later
 */
// Staff patron API: statistics, search, lookup, blocks and status, checkouts, holds, family, and bulk actions.
import { fetchApi, isApiError } from '@/lib/api-client'
import { API_BASE } from '@/api/types'
import type { Hold } from '../circulation-api'
import type { BlockPatronResponse, BulkBlockRequest, BulkBlockResponse, BulkNotificationRequest, BulkNotificationResponse, BulkWaiveFinesRequest, BulkWaiveFinesResponse, Patron, PatronAdvancedFilters, PatronCheckout, PatronExportResponse, PatronFamilyResponse, PatronSearchResult, PatronStatistics, UpdatePatronStatusRequest, UpdatePatronStatusResponse } from './patrons-types'

// ==================== Patron Functions ====================

export async function getPatronStatistics(token: string): Promise<PatronStatistics> {
  try {
    return await fetchApi<PatronStatistics>('/staff/patrons/statistics', { token })
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to fetch patron statistics')
    }
    throw error
  }
}

export async function searchPatrons(
  token: string,
  query: string,
  page = 1,
  advancedFilters?: PatronAdvancedFilters,
  statusFilter?: 'all' | 'active' | 'blocked',
  perPage = 20
): Promise<PatronSearchResult> {
  const params = new URLSearchParams()
  if (query) params.set('search', query)

  // Pagination - backend uses limit/offset, convert from page
  params.set('limit', perPage.toString())
  params.set('offset', ((page - 1) * perPage).toString())

  // Status filter
  if (statusFilter && statusFilter !== 'all') {
    params.set('is_active', statusFilter === 'active' ? 'true' : 'false')
  }

  // Advanced filters
  if (advancedFilters) {
    if (advancedFilters.memberSinceFrom) {
      params.set('member_since_from', advancedFilters.memberSinceFrom)
    }
    if (advancedFilters.memberSinceTo) {
      params.set('member_since_to', advancedFilters.memberSinceTo)
    }
    if (advancedFilters.finesMin !== undefined) {
      params.set('fines_min', advancedFilters.finesMin.toString())
    }
    if (advancedFilters.finesMax !== undefined) {
      params.set('fines_max', advancedFilters.finesMax.toString())
    }
    if (advancedFilters.checkoutCountMin !== undefined) {
      params.set('checkout_count_min', advancedFilters.checkoutCountMin.toString())
    }
    if (advancedFilters.hasOverdue && advancedFilters.hasOverdue !== 'all') {
      params.set('has_overdue', advancedFilters.hasOverdue)
    }
    if (advancedFilters.cardStatus && advancedFilters.cardStatus !== 'any') {
      params.set('cardStatus', advancedFilters.cardStatus)
    }
    if (advancedFilters.sortBy) {
      params.set('sort_by', advancedFilters.sortBy)
    }
    if (advancedFilters.sortDirection) {
      params.set('sort_direction', advancedFilters.sortDirection)
    }
  }

  const response = await fetchApi<{ patrons: Patron[]; total_count: number }>(`/staff/patrons?${params}`, { token })

  return {
    patrons: response.patrons,
    total: response.total_count,
    page,
    per_page: perPage,
  }
}

// Quick search for autocomplete suggestions (limited results)
export async function searchPatronsSuggestions(
  token: string,
  query: string
): Promise<Patron[]> {
  try {
    if (!query || query.length < 2) return []

    const params = new URLSearchParams()
    params.set('search', query)
    params.set('limit', '5')
    params.set('offset', '0')

    const response = await fetchApi<{ patrons: Patron[]; total_count: number }>(`/staff/patrons?${params}`, { token })
    return response.patrons
  } catch {
    return []
  }
}

export async function getPatron(token: string, patronId: number): Promise<Patron> {
  try {
    return await fetchApi<Patron>(`/staff/patrons/${patronId}`, { token })
  } catch {
    throw new Error('Failed to fetch patron')
  }
}


export async function togglePatronBlock(token: string, patronId: number, blocked: boolean): Promise<Patron> {
  try {
    return await fetchApi<Patron>(`/staff/patrons/${patronId}/block`, {
      method: 'POST',
      token,
      body: { blocked },
    })
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Action failed')
    }
    throw error
  }
}

export async function blockPatron(
  token: string,
  patronId: number,
  reason?: string
): Promise<BlockPatronResponse> {
  try {
    return await fetchApi<BlockPatronResponse>(`/staff/patrons/${patronId}/block`, {
      method: 'POST',
      token,
      body: { blocked: true, reason },
    })
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to block patron')
    }
    throw error
  }
}

export async function updatePatronStatus(
  token: string,
  patronId: number,
  data: UpdatePatronStatusRequest
): Promise<UpdatePatronStatusResponse> {
  try {
    return await fetchApi<UpdatePatronStatusResponse>(`/staff/patrons/${patronId}/status`, {
      method: 'POST',
      token,
      body: data,
    })
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to update patron status')
    }
    throw error
  }
}

export async function getPatronCheckouts(token: string, patronId: number): Promise<PatronCheckout[]> {
  try {
    return await fetchApi<PatronCheckout[]>(`/staff/patrons/${patronId}/checkouts`, { token })
  } catch {
    throw new Error('Failed to fetch patron checkouts')
  }
}

export async function getPatronHolds(token: string, patronId: number): Promise<Hold[]> {
  try {
    return await fetchApi<Hold[]>(`/staff/patrons/${patronId}/holds`, { token })
  } catch {
    throw new Error('Failed to fetch patron holds')
  }
}

export async function getPatronFamily(token: string, patronId: number): Promise<PatronFamilyResponse> {
  try {
    return await fetchApi<PatronFamilyResponse>(`/staff/patrons/${patronId}/family`, { token })
  } catch {
    // Return empty family data if endpoint fails
    return {
      patron_id: patronId,
      parent_guardian: null,
      children: [],
    }
  }
}

// ==================== Bulk Operations Functions ====================

export async function bulkBlockPatrons(token: string, data: BulkBlockRequest): Promise<BulkBlockResponse> {
  try {
    return await fetchApi<BulkBlockResponse>('/staff/patrons/bulk-block', {
      method: 'POST',
      token,
      body: data,
    })
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Bulk block operation failed')
    }
    throw error
  }
}

export async function bulkWaiveFines(token: string, data: BulkWaiveFinesRequest): Promise<BulkWaiveFinesResponse> {
  try {
    return await fetchApi<BulkWaiveFinesResponse>('/staff/patrons/bulk-waive-fines', {
      method: 'POST',
      token,
      body: data,
    })
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Bulk waive fines operation failed')
    }
    throw error
  }
}

export async function bulkSendNotification(token: string, data: BulkNotificationRequest): Promise<BulkNotificationResponse> {
  try {
    return await fetchApi<BulkNotificationResponse>('/staff/patrons/bulk-notify', {
      method: 'POST',
      token,
      body: data,
    })
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Bulk notification operation failed')
    }
    throw error
  }
}

// ===== Bulk patron messaging (5th bulk action on StaffPatronsPage) =====

export type BulkMessageChannel = 'email' | 'in_app' | 'sms'

export interface BulkMessageRequest {
  patron_ids: number[]
  template_id?: number | null
  subject?: string | null
  body: string
  channels: BulkMessageChannel[]
}

export interface BulkMessageRecipientResult {
  patron_id: number
  status: 'sent' | 'capped' | 'failed' | 'skipped'
  channels_sent: string[]
  reason?: string | null
}

export interface BulkMessageResponse {
  sent: number
  failed: number
  capped: number
  skipped: number
  per_recipient: BulkMessageRecipientResult[]
}

export async function bulkMessagePatrons(
  token: string,
  data: BulkMessageRequest
): Promise<BulkMessageResponse> {
  try {
    return await fetchApi<BulkMessageResponse>('/staff/patrons/messages/bulk', {
      method: 'POST',
      token,
      body: data,
    })
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Bulk message send failed')
    }
    throw error
  }
}

export async function exportPatrons(
  token: string,
  options?: {
    patronIds?: number[]
    statusFilter?: 'active' | 'blocked' | 'all'
    format?: 'json' | 'csv'
  }
): Promise<PatronExportResponse | Blob> {
  const params = new URLSearchParams()
  if (options?.patronIds && options.patronIds.length > 0) {
    params.set('patron_ids', options.patronIds.join(','))
  }
  if (options?.statusFilter) {
    params.set('status_filter', options.statusFilter)
  }
  if (options?.format) {
    params.set('format', options.format)
  }

  const queryString = params.toString() ? `?${params.toString()}` : ''

  // For CSV format, handle as blob
  if (options?.format === 'csv') {
    const response = await fetch(`${API_BASE}/staff/patrons/export${queryString}`, {
      headers: { Authorization: `Bearer ${token}` },
    })
    if (!response.ok) {
      throw new Error('Export failed')
    }
    return response.blob()
  }

  try {
    return await fetchApi<PatronExportResponse>(`/staff/patrons/export${queryString}`, { token })
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Export failed')
    }
    throw error
  }
}
