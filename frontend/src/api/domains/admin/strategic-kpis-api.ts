/**
 * SPDX-FileCopyrightText: 2026 Luminary Nerds
 * SPDX-License-Identifier: AGPL-3.0-or-later
 */
// Strategic KPIs: types and API.
import { fetchApi, isApiError } from '@/lib/api-client'
import { getAccessToken } from '../../../utils/tokenStore'

// ==================== KPI Types ====================

export interface KPIValue {
  id: number
  kpi_id: number
  value: string
  recorded_date?: string
  notes?: string
  recorded_by_id?: number
  is_estimated: boolean
  data_quality_score?: number
}

export interface KPIAlert {
  id: number
  kpi_id: number
  severity: string
  message: string
  triggered_at: string
  threshold_violated?: string
  actual_value?: string
  expected_value?: string
  acknowledged: boolean
  acknowledged_by_id?: number
  acknowledged_at?: string
  resolved: boolean
  resolution_notes?: string
}

export interface StrategicKPI {
  id: number
  plan_id: number
  name: string
  description?: string
  category?: string
  unit_of_measure?: string
  target_value?: string
  baseline_value?: string
  current_value?: string
  threshold_red?: string
  threshold_yellow?: string
  threshold_green?: string
  frequency?: string
  data_source?: string
  responsible_person_id?: number
  outcome_indicator_id?: number
  is_active: boolean
  last_updated?: string
  trend_direction?: string
  variance_percentage?: string
  values: KPIValue[]
  alerts: KPIAlert[]
}

export interface KPICreateData {
  name: string
  description?: string
  category?: string
  unit_of_measure?: string
  target_value?: string
  baseline_value?: string
  threshold_red?: string
  threshold_yellow?: string
  threshold_green?: string
  frequency?: string
  data_source?: string
  outcome_indicator_id?: number
}

export interface KPIUpdateData {
  name?: string
  description?: string
  category?: string
  unit_of_measure?: string
  target_value?: string
  baseline_value?: string
  threshold_red?: string
  threshold_yellow?: string
  threshold_green?: string
  frequency?: string
  data_source?: string
  outcome_indicator_id?: number
  is_active?: boolean
}

// ==================== KPI API ====================

export async function getKpis(
  planId: number,
  activeOnly?: boolean
): Promise<StrategicKPI[]> {
  const token = getAccessToken()
  const params = new URLSearchParams()
  if (activeOnly !== undefined) params.set('active_only', String(activeOnly))
  const query = params.toString() ? `?${params}` : ''
  try {
    return await fetchApi<StrategicKPI[]>(
      `/strategic/plans/${planId}/kpis${query}`,
      { ...(token ? { token } : {}) }
    )
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to fetch KPIs')
    }
    throw error
  }
}

export async function createKpi(
  planId: number,
  data: KPICreateData
): Promise<StrategicKPI> {
  const token = getAccessToken()
  try {
    return await fetchApi<StrategicKPI>(
      `/strategic/plans/${planId}/kpis`,
      { method: 'POST', ...(token ? { token } : {}), body: data }
    )
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to create KPI')
    }
    throw error
  }
}

export async function updateKpi(
  id: number,
  data: KPIUpdateData
): Promise<StrategicKPI> {
  const token = getAccessToken()
  try {
    return await fetchApi<StrategicKPI>(
      `/strategic/kpis/${id}`,
      { method: 'PATCH', ...(token ? { token } : {}), body: data }
    )
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to update KPI')
    }
    throw error
  }
}

export async function deleteKpi(id: number): Promise<void> {
  const token = getAccessToken()
  try {
    await fetchApi<void>(`/strategic/kpis/${id}`, {
      method: 'DELETE',
      ...(token ? { token } : {}),
      skipJsonParse: true,
    })
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to delete KPI')
    }
    throw error
  }
}

export async function recordKpiValue(
  kpiId: number,
  data: { value: string; notes?: string; is_estimated?: boolean }
): Promise<KPIValue> {
  const token = getAccessToken()
  try {
    return await fetchApi<KPIValue>(
      `/strategic/kpis/${kpiId}/values`,
      { method: 'POST', ...(token ? { token } : {}), body: data }
    )
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to record KPI value')
    }
    throw error
  }
}

export async function acknowledgeKpiAlert(alertId: number): Promise<KPIAlert> {
  const token = getAccessToken()
  try {
    return await fetchApi<KPIAlert>(
      `/strategic/kpi-alerts/${alertId}/acknowledge`,
      { method: 'POST', ...(token ? { token } : {}) }
    )
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to acknowledge alert')
    }
    throw error
  }
}

export async function resolveKpiAlert(
  alertId: number,
  resolutionNotes?: string
): Promise<KPIAlert> {
  const token = getAccessToken()
  try {
    return await fetchApi<KPIAlert>(
      `/strategic/kpi-alerts/${alertId}/resolve`,
      { method: 'POST', ...(token ? { token } : {}), body: { resolution_notes: resolutionNotes ?? null } }
    )
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to resolve alert')
    }
    throw error
  }
}
