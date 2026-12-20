/**
 * SPDX-FileCopyrightText: 2026 Luminary Nerds
 * SPDX-License-Identifier: AGPL-3.0-or-later
 */
// Strategic planning API: dashboard, analytics, board report, Our Story, import/export, staff goals.
import { fetchApi, isApiError } from '@/lib/api-client'
import { getAccessToken } from '../../../utils/tokenStore'
import type { AnalyticsResponse, BoardReportResponse, DashboardResponse, ExportedPlan, ImportPlanData, ImportPlanResult, OurStoryResponse, StaffGoalsResponse } from './strategic-types'

// ==================== Dashboard & Analytics API ====================

export async function getStrategicDashboard(): Promise<DashboardResponse> {
  const token = getAccessToken()
  try {
    return await fetchApi<DashboardResponse>('/strategic/dashboard', {
      ...(token ? { token } : {}),
    })
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to fetch dashboard')
    }
    throw error
  }
}

export async function getAnalytics(): Promise<AnalyticsResponse> {
  const token = getAccessToken()
  try {
    return await fetchApi<AnalyticsResponse>('/strategic/analytics', {
      ...(token ? { token } : {}),
    })
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to fetch analytics')
    }
    throw error
  }
}

export async function getBoardReport(planId: number): Promise<BoardReportResponse> {
  const token = getAccessToken()
  try {
    return await fetchApi<BoardReportResponse>(
      `/strategic/plans/${planId}/board-report`,
      {
        ...(token ? { token } : {}),
      }
    )
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to fetch board report')
    }
    throw error
  }
}

// ==================== Public / Our Story API ====================

export async function getOurStory(): Promise<OurStoryResponse> {
  try {
    return await fetchApi<OurStoryResponse>('/strategic/our-story')
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to fetch our story')
    }
    throw error
  }
}

// ==================== Import/Export API ====================

export async function exportPlan(planId: number): Promise<ExportedPlan> {
  const token = getAccessToken()
  try {
    return await fetchApi<ExportedPlan>(`/strategic/plans/${planId}/export`, {
      ...(token ? { token } : {}),
    })
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to export plan')
    }
    throw error
  }
}

export async function importPlan(data: ImportPlanData): Promise<ImportPlanResult> {
  const token = getAccessToken()
  try {
    return await fetchApi<ImportPlanResult>('/strategic/import', {
      method: 'POST',
      ...(token ? { token } : {}),
      body: data,
    })
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to import plan')
    }
    throw error
  }
}

// ==================== Staff Goals API ====================

export async function getStaffGoals(): Promise<StaffGoalsResponse> {
  const token = getAccessToken()
  try {
    return await fetchApi<StaffGoalsResponse>('/strategic/staff/my-goals', {
      ...(token ? { token } : {}),
    })
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to fetch staff goals')
    }
    throw error
  }
}
