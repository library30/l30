/**
 * SPDX-FileCopyrightText: 2026 Luminary Nerds
 * SPDX-License-Identifier: AGPL-3.0-or-later
 */
// Strategic planning API: goal templates, plans, goals, milestones.
import { fetchApi, isApiError } from '@/lib/api-client'
import { getAccessToken } from '../../../utils/tokenStore'
import type { GoalStatus, GoalTemplate, MilestoneCreateData, MilestoneUpdateData, PaginatedGoalResponse, PaginatedMilestoneResponse, PaginatedPlanSummary, PlanCreateData, PlanStatus, PlanUpdateData, ProgressUpdateData, ReorderGoalsData, SeedTemplatesResult, StrategicGoal, StrategicMilestone, StrategicPlan, TemplateCreateData, TemplateUpdateData } from './strategic-types'

// ==================== Template API ====================

export async function listTemplates(category?: string): Promise<GoalTemplate[]> {
  const token = getAccessToken()
  const params = new URLSearchParams()
  if (category) params.set('category', category)
  const query = params.toString() ? `?${params}` : ''
  try {
    return await fetchApi<GoalTemplate[]>(`/strategic/templates${query}`, {
      ...(token ? { token } : {}),
    })
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to fetch templates')
    }
    throw error
  }
}

export async function getTemplate(templateId: number): Promise<GoalTemplate> {
  const token = getAccessToken()
  try {
    return await fetchApi<GoalTemplate>(`/strategic/templates/${templateId}`, {
      ...(token ? { token } : {}),
    })
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to fetch template')
    }
    throw error
  }
}

export async function createTemplate(data: TemplateCreateData): Promise<GoalTemplate> {
  const token = getAccessToken()
  try {
    return await fetchApi<GoalTemplate>('/strategic/templates', {
      method: 'POST',
      ...(token ? { token } : {}),
      body: data,
    })
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to create template')
    }
    throw error
  }
}

export async function updateTemplate(
  templateId: number,
  data: TemplateUpdateData
): Promise<GoalTemplate> {
  const token = getAccessToken()
  try {
    return await fetchApi<GoalTemplate>(`/strategic/templates/${templateId}`, {
      method: 'PUT',
      ...(token ? { token } : {}),
      body: data,
    })
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to update template')
    }
    throw error
  }
}

export async function deleteTemplate(templateId: number): Promise<void> {
  const token = getAccessToken()
  try {
    await fetchApi<void>(`/strategic/templates/${templateId}`, {
      method: 'DELETE',
      ...(token ? { token } : {}),
      skipJsonParse: true,
    })
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to delete template')
    }
    throw error
  }
}

export async function seedDefaultTemplates(): Promise<SeedTemplatesResult> {
  const token = getAccessToken()
  try {
    return await fetchApi<SeedTemplatesResult>('/strategic/templates/seed', {
      method: 'POST',
      ...(token ? { token } : {}),
    })
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to seed templates')
    }
    throw error
  }
}

// ==================== Plan API ====================

export async function getActivePlan(): Promise<StrategicPlan | null> {
  const token = getAccessToken()
  try {
    return await fetchApi<StrategicPlan>('/strategic/plans/active', {
      ...(token ? { token } : {}),
    })
  } catch (error: unknown) {
    if (isApiError(error) && error.status === 404) {
      return null
    }
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to fetch active plan')
    }
    throw error
  }
}

export async function listPlans(params?: {
  plan_status?: PlanStatus
  page?: number
  per_page?: number
}): Promise<PaginatedPlanSummary> {
  const token = getAccessToken()
  const searchParams = new URLSearchParams()
  if (params?.plan_status) searchParams.set('plan_status', params.plan_status)
  if (params?.page) searchParams.set('page', String(params.page))
  if (params?.per_page) searchParams.set('per_page', String(params.per_page))
  const query = searchParams.toString() ? `?${searchParams}` : ''
  try {
    return await fetchApi<PaginatedPlanSummary>(`/strategic/plans${query}`, {
      ...(token ? { token } : {}),
    })
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to fetch plans')
    }
    throw error
  }
}

export async function getPlan(planId: number): Promise<StrategicPlan> {
  const token = getAccessToken()
  try {
    return await fetchApi<StrategicPlan>(`/strategic/plans/${planId}`, {
      ...(token ? { token } : {}),
    })
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to fetch plan')
    }
    throw error
  }
}

export async function createPlan(data: PlanCreateData): Promise<StrategicPlan> {
  const token = getAccessToken()
  try {
    return await fetchApi<StrategicPlan>('/strategic/plans', {
      method: 'POST',
      ...(token ? { token } : {}),
      body: data,
    })
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to create plan')
    }
    throw error
  }
}

export async function updatePlan(
  planId: number,
  data: PlanUpdateData
): Promise<StrategicPlan> {
  const token = getAccessToken()
  try {
    return await fetchApi<StrategicPlan>(`/strategic/plans/${planId}`, {
      method: 'PUT',
      ...(token ? { token } : {}),
      body: data,
    })
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to update plan')
    }
    throw error
  }
}

export async function activatePlan(planId: number): Promise<{ message: string }> {
  const token = getAccessToken()
  try {
    return await fetchApi<{ message: string }>(`/strategic/plans/${planId}/activate`, {
      method: 'POST',
      ...(token ? { token } : {}),
    })
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to activate plan')
    }
    throw error
  }
}

export async function deletePlan(planId: number): Promise<{ message: string }> {
  const token = getAccessToken()
  try {
    return await fetchApi<{ message: string }>(`/strategic/plans/${planId}`, {
      method: 'DELETE',
      ...(token ? { token } : {}),
    })
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to delete plan')
    }
    throw error
  }
}

// ==================== Goal API ====================

export async function listGoals(
  planId: number,
  params?: {
    page?: number
    per_page?: number
    goal_status?: GoalStatus
    category?: string
  }
): Promise<PaginatedGoalResponse> {
  const token = getAccessToken()
  const searchParams = new URLSearchParams()
  if (params?.page) searchParams.set('page', String(params.page))
  if (params?.per_page) searchParams.set('per_page', String(params.per_page))
  if (params?.goal_status) searchParams.set('goal_status', params.goal_status)
  if (params?.category) searchParams.set('category', params.category)
  const query = searchParams.toString() ? `?${searchParams}` : ''
  try {
    return await fetchApi<PaginatedGoalResponse>(
      `/strategic/plans/${planId}/goals${query}`,
      {
        ...(token ? { token } : {}),
      }
    )
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to fetch goals')
    }
    throw error
  }
}


export async function updateGoalProgress(
  goalId: number,
  data: ProgressUpdateData
): Promise<StrategicGoal> {
  const token = getAccessToken()
  try {
    return await fetchApi<StrategicGoal>(`/strategic/goals/${goalId}/progress`, {
      method: 'POST',
      ...(token ? { token } : {}),
      body: data,
    })
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to update goal progress')
    }
    throw error
  }
}

export async function deleteGoal(goalId: number): Promise<{ message: string }> {
  const token = getAccessToken()
  try {
    return await fetchApi<{ message: string }>(`/strategic/goals/${goalId}`, {
      method: 'DELETE',
      ...(token ? { token } : {}),
    })
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to delete goal')
    }
    throw error
  }
}

export async function reorderGoals(
  planId: number,
  data: ReorderGoalsData
): Promise<{ message: string }> {
  const token = getAccessToken()
  try {
    return await fetchApi<{ message: string }>(
      `/strategic/plans/${planId}/goals/reorder`,
      {
        method: 'PUT',
        ...(token ? { token } : {}),
        body: data,
      }
    )
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to reorder goals')
    }
    throw error
  }
}

// ==================== Milestone API ====================

export async function listMilestones(
  planId: number,
  params?: {
    page?: number
    per_page?: number
    include_private?: boolean
  }
): Promise<PaginatedMilestoneResponse> {
  const token = getAccessToken()
  const searchParams = new URLSearchParams()
  if (params?.page) searchParams.set('page', String(params.page))
  if (params?.per_page) searchParams.set('per_page', String(params.per_page))
  if (params?.include_private) searchParams.set('include_private', 'true')
  const query = searchParams.toString() ? `?${searchParams}` : ''
  try {
    return await fetchApi<PaginatedMilestoneResponse>(
      `/strategic/plans/${planId}/milestones${query}`,
      {
        ...(token ? { token } : {}),
      }
    )
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to fetch milestones')
    }
    throw error
  }
}

export async function createMilestone(
  planId: number,
  data: MilestoneCreateData
): Promise<StrategicMilestone> {
  const token = getAccessToken()
  try {
    return await fetchApi<StrategicMilestone>(
      `/strategic/plans/${planId}/milestones`,
      {
        method: 'POST',
        ...(token ? { token } : {}),
        body: data,
      }
    )
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to create milestone')
    }
    throw error
  }
}

export async function updateMilestone(
  milestoneId: number,
  data: MilestoneUpdateData
): Promise<StrategicMilestone> {
  const token = getAccessToken()
  try {
    return await fetchApi<StrategicMilestone>(
      `/strategic/milestones/${milestoneId}`,
      {
        method: 'PUT',
        ...(token ? { token } : {}),
        body: data,
      }
    )
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to update milestone')
    }
    throw error
  }
}

export async function deleteMilestone(milestoneId: number): Promise<{ message: string }> {
  const token = getAccessToken()
  try {
    return await fetchApi<{ message: string }>(`/strategic/milestones/${milestoneId}`, {
      method: 'DELETE',
      ...(token ? { token } : {}),
    })
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to delete milestone')
    }
    throw error
  }
}
