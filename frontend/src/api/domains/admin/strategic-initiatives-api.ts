/**
 * SPDX-FileCopyrightText: 2026 Luminary Nerds
 * SPDX-License-Identifier: AGPL-3.0-or-later
 */
// Strategic initiatives: types and API.
import { fetchApi, isApiError } from '@/lib/api-client'
import { getAccessToken } from '../../../utils/tokenStore'

// ==================== Initiative Types ====================

export type InitiativeStatus =
  | 'planning'
  | 'approved'
  | 'in_progress'
  | 'on_hold'
  | 'completed'
  | 'cancelled'

export type BoardDecisionType = 'approval' | 'funding' | 'amendment' | 'closure'

export interface InitiativeMilestone {
  id: number
  initiative_id: number
  title: string
  description?: string
  target_date?: string
  completion_date?: string
  dependencies: number[]
  completed: boolean
  completion_notes?: string
  deliverables: string[]
}

export interface BoardDecisionLink {
  id: number
  initiative_id: number
  meeting_date: string
  meeting_reference?: string
  decision_type?: BoardDecisionType
  decision_summary?: string
  vote_result?: string
  minutes_url?: string
  resolution_number?: string
}

export interface StrategicInitiative {
  id: number
  plan_id: number
  title: string
  description?: string
  business_case?: string
  expected_outcomes: string[]
  status: InitiativeStatus
  start_date?: string
  target_completion_date?: string
  actual_completion_date?: string
  estimated_budget?: string
  actual_cost?: string
  assigned_leader_id?: number
  team_members: number[]
  priority?: number
  strategic_alignment_score?: number
  board_approved?: boolean
  board_approval_date?: string
  board_meeting_reference?: string
  completion_percentage?: number
  milestones: InitiativeMilestone[]
  board_decisions: BoardDecisionLink[]
}

export interface InitiativeCreateData {
  title: string
  description?: string
  business_case?: string
  expected_outcomes?: string[]
  status?: InitiativeStatus
  start_date?: string
  target_completion_date?: string
  estimated_budget?: string
  assigned_leader_id?: number
  team_members?: number[]
  priority?: number
  strategic_alignment_score?: number
}

export interface InitiativeUpdateData {
  title?: string
  description?: string
  business_case?: string
  expected_outcomes?: string[]
  status?: InitiativeStatus
  start_date?: string
  target_completion_date?: string
  actual_completion_date?: string
  estimated_budget?: string
  actual_cost?: string
  assigned_leader_id?: number
  team_members?: number[]
  priority?: number
  strategic_alignment_score?: number
  completion_percentage?: number
}

export interface InitiativeMilestoneCreateData {
  title: string
  description?: string
  target_date?: string
  dependencies?: number[]
  deliverables?: string[]
}

export interface BoardDecisionLinkCreateData {
  meeting_date: string
  decision_type: BoardDecisionType
  meeting_reference?: string
  decision_summary?: string
  vote_result?: string
  minutes_url?: string
  resolution_number?: string
}

// ==================== Initiative API ====================

export async function getInitiatives(
  planId: number,
  status?: InitiativeStatus
): Promise<StrategicInitiative[]> {
  const token = getAccessToken()
  const params = new URLSearchParams()
  if (status) params.set('status', status)
  const query = params.toString() ? `?${params}` : ''
  try {
    return await fetchApi<StrategicInitiative[]>(
      `/strategic/plans/${planId}/initiatives${query}`,
      { ...(token ? { token } : {}) }
    )
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to fetch initiatives')
    }
    throw error
  }
}

export async function createInitiative(
  planId: number,
  data: InitiativeCreateData
): Promise<StrategicInitiative> {
  const token = getAccessToken()
  try {
    return await fetchApi<StrategicInitiative>(
      `/strategic/plans/${planId}/initiatives`,
      { method: 'POST', ...(token ? { token } : {}), body: data }
    )
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to create initiative')
    }
    throw error
  }
}

export async function updateInitiative(
  id: number,
  data: InitiativeUpdateData
): Promise<StrategicInitiative> {
  const token = getAccessToken()
  try {
    return await fetchApi<StrategicInitiative>(
      `/strategic/initiatives/${id}`,
      { method: 'PATCH', ...(token ? { token } : {}), body: data }
    )
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to update initiative')
    }
    throw error
  }
}

export async function deleteInitiative(id: number): Promise<void> {
  const token = getAccessToken()
  try {
    await fetchApi<void>(`/strategic/initiatives/${id}`, {
      method: 'DELETE',
      ...(token ? { token } : {}),
      skipJsonParse: true,
    })
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to delete initiative')
    }
    throw error
  }
}

export async function createInitiativeMilestone(
  initiativeId: number,
  data: InitiativeMilestoneCreateData
): Promise<InitiativeMilestone> {
  const token = getAccessToken()
  try {
    return await fetchApi<InitiativeMilestone>(
      `/strategic/initiatives/${initiativeId}/milestones`,
      { method: 'POST', ...(token ? { token } : {}), body: data }
    )
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to create initiative milestone')
    }
    throw error
  }
}

export async function completeInitiativeMilestone(
  milestoneId: number,
  notes?: string
): Promise<InitiativeMilestone> {
  const token = getAccessToken()
  try {
    return await fetchApi<InitiativeMilestone>(
      `/strategic/milestones/${milestoneId}/complete`,
      { method: 'POST', ...(token ? { token } : {}), body: { completion_notes: notes ?? null } }
    )
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to complete milestone')
    }
    throw error
  }
}

export async function linkBoardDecision(
  initiativeId: number,
  data: BoardDecisionLinkCreateData
): Promise<BoardDecisionLink> {
  const token = getAccessToken()
  try {
    return await fetchApi<BoardDecisionLink>(
      `/strategic/initiatives/${initiativeId}/board-decisions`,
      { method: 'POST', ...(token ? { token } : {}), body: data }
    )
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to link board decision')
    }
    throw error
  }
}
