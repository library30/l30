/**
 * SPDX-FileCopyrightText: 2026 Luminary Nerds
 * SPDX-License-Identifier: AGPL-3.0-or-later
 */
// Legal aid eligibility check and threshold admin API.
import { fetchApi } from '@/lib/api-client'

// ==================== Eligibility Check ====================

export interface EligibilityResult {
  provider_id: number
  provider_name: string
  phone: string | null
  virtual_services: boolean
  status: 'likely_eligible' | 'may_be_eligible' | 'over_limit'
  income_limit: number
  percentage_of_fpl: number
}

export interface EligibilityCheckResponse {
  results: EligibilityResult[]
  household_size: number
  income: number
}

export async function checkEligibility(
  params: { household_size: number; income: number }
): Promise<EligibilityCheckResponse> {
  const searchParams = new URLSearchParams({
    household_size: params.household_size.toString(),
    income: params.income.toString(),
  })
  return fetchApi(`/legal/eligibility/check?${searchParams}`)
}

// ==================== Eligibility Threshold Admin ====================

export interface EligibilityThreshold {
  id: number
  provider_id: number
  provider_name: string | null
  household_size: number
  income_limit: number
  percentage_of_fpl: number
  effective_date: string
  expires_date: string | null
  created_by_id: number | null
  updated_at: string | null
}

export interface EligibilityThresholdListResponse {
  thresholds: EligibilityThreshold[]
  total: number
}

export interface EligibilityThresholdCreateRequest {
  provider_id: number
  household_size: number
  income_limit: number
  percentage_of_fpl: number
  effective_date: string
  expires_date?: string | null
}

export interface EligibilityThresholdUpdateRequest {
  household_size?: number
  income_limit?: number
  percentage_of_fpl?: number
  effective_date?: string
  expires_date?: string | null
}

export interface EligibilityFPGImportRequest {
  provider_id: number
  percentage_of_fpl?: number
  effective_date: string
  expire_existing?: boolean
}

export interface EligibilityFPGImportResponse {
  created: EligibilityThreshold[]
  count: number
}

export async function listEligibilityThresholds(
  params?: { provider_id?: number; include_expired?: boolean }
): Promise<EligibilityThresholdListResponse> {
  const searchParams = new URLSearchParams()
  if (params?.provider_id !== undefined) {
    searchParams.set('provider_id', String(params.provider_id))
  }
  if (params?.include_expired) {
    searchParams.set('include_expired', 'true')
  }
  const query = searchParams.toString()
  return fetchApi<EligibilityThresholdListResponse>(
    `/legal/eligibility/thresholds${query ? `?${query}` : ''}`
  )
}

export async function createEligibilityThreshold(
  data: EligibilityThresholdCreateRequest
): Promise<EligibilityThreshold> {
  return fetchApi<EligibilityThreshold>('/legal/eligibility/thresholds', {
    method: 'POST',
    body: JSON.stringify(data),
  })
}

export async function updateEligibilityThreshold(
  thresholdId: number,
  data: EligibilityThresholdUpdateRequest
): Promise<EligibilityThreshold> {
  return fetchApi<EligibilityThreshold>(`/legal/eligibility/thresholds/${thresholdId}`, {
    method: 'PATCH',
    body: JSON.stringify(data),
  })
}

export async function deleteEligibilityThreshold(thresholdId: number): Promise<void> {
  return fetchApi<void>(`/legal/eligibility/thresholds/${thresholdId}`, {
    method: 'DELETE',
  })
}

export async function importFPG2026(
  data: EligibilityFPGImportRequest
): Promise<EligibilityFPGImportResponse> {
  return fetchApi<EligibilityFPGImportResponse>(
    '/legal/eligibility/thresholds/import-fpg-2026',
    {
      method: 'POST',
      body: JSON.stringify(data),
    }
  )
}
