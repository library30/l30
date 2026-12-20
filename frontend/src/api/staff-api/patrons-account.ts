/**
 * SPDX-FileCopyrightText: 2026 Luminary Nerds
 * SPDX-License-Identifier: AGPL-3.0-or-later
 */
// Staff patron API: passwords, duplicates and merges, library cards, account settings, deceased/estate, activity, photos, profile, registration.
import { fetchApi, isApiError } from '@/lib/api-client'
import type { AccountSettings, AccountSettingsUpdate, CardPrintedRequest, CardPrintedResponse, DeceasedPatronResponse, DuplicateSearchResponse, EnhancedPatronProfile, EstateContactUpdate, EstateOutstandingResponse, EstateResolvedResponse, LibraryCardData, MarkDeceasedRequest, MergeAuditDetails, MergeHistoryResponse, MergePreview, MergeRequest, MergeResponse, PasswordInfo, PasswordResetRequest, PasswordResetResponse, PatronActivityListResponse, PatronActivityType, PatronPhotoResponse, PatronProfileUpdate } from './patrons-account-types'

// ==================== Patron Account Management Functions ====================

// Password Reset
export async function resetPatronPassword(token: string, patronId: number, options: PasswordResetRequest = {}): Promise<PasswordResetResponse> {
  try {
    return await fetchApi<PasswordResetResponse>(`/staff/patrons/${patronId}/reset-password`, {
      method: 'POST',
      token,
      body: options,
    })
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to reset password')
    }
    throw error
  }
}

export async function getPatronPasswordInfo(token: string, patronId: number): Promise<PasswordInfo> {
  try {
    return await fetchApi<PasswordInfo>(`/staff/patrons/${patronId}/password-info`, { token })
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to get password info')
    }
    throw error
  }
}

// Duplicate Detection
export async function findDuplicatePatrons(token: string, patronId: number): Promise<DuplicateSearchResponse> {
  try {
    return await fetchApi<DuplicateSearchResponse>(`/staff/patrons/${patronId}/duplicates`, { token })
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to find duplicates')
    }
    throw error
  }
}

export async function previewPatronMerge(token: string, request: MergeRequest): Promise<MergePreview> {
  try {
    return await fetchApi<MergePreview>('/staff/patrons/merge/preview', {
      method: 'POST',
      token,
      body: request,
    })
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to preview merge')
    }
    throw error
  }
}

export async function mergePatronRecords(token: string, request: MergeRequest): Promise<MergeResponse> {
  try {
    return await fetchApi<MergeResponse>('/staff/patrons/merge', {
      method: 'POST',
      token,
      body: request,
    })
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to merge patrons')
    }
    throw error
  }
}

// Library Card
export async function getLibraryCardData(token: string, patronId: number, cardType: string = 'standard'): Promise<LibraryCardData> {
  try {
    return await fetchApi<LibraryCardData>(`/staff/patrons/${patronId}/card?card_type=${cardType}`, { token })
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to get card data')
    }
    throw error
  }
}

export async function logCardPrinted(token: string, patronId: number, request: CardPrintedRequest = {}): Promise<CardPrintedResponse> {
  try {
    return await fetchApi<CardPrintedResponse>(`/staff/patrons/${patronId}/card-printed`, {
      method: 'POST',
      token,
      body: request,
    })
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to log card print')
    }
    throw error
  }
}

// Account Settings
export async function getPatronAccountSettings(token: string, patronId: number): Promise<AccountSettings> {
  try {
    return await fetchApi<AccountSettings>(`/staff/patrons/${patronId}/settings`, { token })
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to get account settings')
    }
    throw error
  }
}

export async function updatePatronAccountSettings(token: string, patronId: number, settings: AccountSettingsUpdate): Promise<AccountSettings> {
  try {
    return await fetchApi<AccountSettings>(`/staff/patrons/${patronId}/settings`, {
      method: 'PUT',
      token,
      body: settings,
    })
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to update account settings')
    }
    throw error
  }
}

// ==================== Merge History Functions ====================

export async function getPatronMergeHistory(token: string, patronId: number): Promise<MergeHistoryResponse> {
  try {
    return await fetchApi<MergeHistoryResponse>(`/staff/patrons/${patronId}/merge-history`, { token })
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to fetch merge history')
    }
    throw error
  }
}

export async function getMergeAuditDetails(token: string, auditId: number): Promise<MergeAuditDetails> {
  try {
    return await fetchApi<MergeAuditDetails>(`/staff/patrons/merge-audit/${auditId}`, { token })
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to fetch merge audit details')
    }
    throw error
  }
}

// ==================== Deceased/Estate Management Functions ====================

export async function markPatronDeceased(
  token: string,
  patronId: number,
  request: MarkDeceasedRequest
): Promise<DeceasedPatronResponse> {
  try {
    return await fetchApi<DeceasedPatronResponse>(`/staff/patrons/${patronId}/mark-deceased`, {
      method: 'POST',
      token,
      body: request,
    })
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to mark patron as deceased')
    }
    throw error
  }
}

export async function getEstateOutstanding(token: string, patronId: number): Promise<EstateOutstandingResponse> {
  try {
    return await fetchApi<EstateOutstandingResponse>(`/staff/patrons/${patronId}/estate-outstanding`, { token })
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to fetch estate outstanding items')
    }
    throw error
  }
}

export async function updateEstateContact(
  token: string,
  patronId: number,
  contact: EstateContactUpdate
): Promise<{ message: string; patron_id: number; estate_contact_name?: string; estate_contact_email?: string; estate_contact_phone?: string }> {
  try {
    const params = new URLSearchParams()
    if (contact.estate_contact_name) params.set('estate_contact_name', contact.estate_contact_name)
    if (contact.estate_contact_email) params.set('estate_contact_email', contact.estate_contact_email)
    if (contact.estate_contact_phone) params.set('estate_contact_phone', contact.estate_contact_phone)
    if (contact.notes) params.set('notes', contact.notes)

    return await fetchApi(`/staff/patrons/${patronId}/estate-contact?${params.toString()}`, {
      method: 'PUT',
      token,
    })
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to update estate contact')
    }
    throw error
  }
}

export async function markEstateResolved(
  token: string,
  patronId: number,
  resolutionNotes?: string
): Promise<EstateResolvedResponse> {
  try {
    const params = resolutionNotes ? `?resolution_notes=${encodeURIComponent(resolutionNotes)}` : ''
    return await fetchApi<EstateResolvedResponse>(`/staff/patrons/${patronId}/estate-resolved${params}`, {
      method: 'POST',
      token,
    })
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to mark estate as resolved')
    }
    throw error
  }
}

// ==================== Patron Activity Timeline Functions ====================

export async function getPatronActivity(
  token: string,
  patronId: number,
  options?: {
    activityType?: PatronActivityType
    page?: number
    perPage?: number
  }
): Promise<PatronActivityListResponse> {
  try {
    const params = new URLSearchParams()
    if (options?.activityType) params.set('activity_type', options.activityType)
    if (options?.page) params.set('page', options.page.toString())
    if (options?.perPage) params.set('per_page', options.perPage.toString())
    const queryString = params.toString() ? `?${params.toString()}` : ''
    return await fetchApi<PatronActivityListResponse>(`/staff/patrons/${patronId}/activity${queryString}`, { token })
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to fetch patron activity')
    }
    throw error
  }
}

// ==================== Patron Photo Functions ====================

export async function uploadPatronPhoto(
  token: string,
  patronId: number,
  photoData: string,
  contentType: string = 'image/jpeg'
): Promise<PatronPhotoResponse> {
  try {
    return await fetchApi<PatronPhotoResponse>(`/staff/patrons/${patronId}/photo`, {
      method: 'POST',
      token,
      body: { photo_data: photoData, content_type: contentType },
    })
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to upload photo')
    }
    throw error
  }
}

export async function deletePatronPhoto(token: string, patronId: number): Promise<void> {
  try {
    await fetchApi<void>(`/staff/patrons/${patronId}/photo`, {
      method: 'DELETE',
      token,
      skipJsonParse: true,
    })
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to delete photo')
    }
    throw error
  }
}

// ==================== Enhanced Patron Profile Functions ====================

export async function updatePatronProfile(
  token: string,
  patronId: number,
  data: PatronProfileUpdate
): Promise<EnhancedPatronProfile> {
  try {
    return await fetchApi<EnhancedPatronProfile>(`/staff/patrons/${patronId}`, {
      method: 'PUT',
      token,
      body: data,
    })
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to update profile')
    }
    throw error
  }
}

// ==================== Staff: Register New Patron ====================

export interface StaffCreatePatronData {
  first_name: string
  last_name: string
  email?: string
  phone?: string
  address?: string
}

export interface StaffCreatePatronResponse {
  id: number
  first_name: string
  last_name: string
  email: string
  library_card: string
  temporary_password: string
}

export async function staffCreatePatron(
  token: string,
  data: StaffCreatePatronData,
): Promise<StaffCreatePatronResponse> {
  try {
    return await fetchApi<StaffCreatePatronResponse>('/staff/patrons', {
      method: 'POST',
      token,
      body: data,
    })
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to create patron')
    }
    throw error
  }
}
