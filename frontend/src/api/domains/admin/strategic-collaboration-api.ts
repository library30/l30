/**
 * SPDX-FileCopyrightText: 2026 Luminary Nerds
 * SPDX-License-Identifier: AGPL-3.0-or-later
 */
// Strategic planning API: goal comments, notifications, attachments.
import { fetchApi, isApiError } from '@/lib/api-client'
import { getAccessToken } from '../../../utils/tokenStore'
import { API_BASE } from '@/api/types'
import type { Attachment, Comment, CommentCreateData, CommentUpdateData, MarkAllReadResponse, Notification, UnreadCountResponse } from './strategic-types'

// ==================== Comment API ====================

export async function listComments(goalId: number): Promise<Comment[]> {
  const token = getAccessToken()
  try {
    return await fetchApi<Comment[]>(`/strategic/goals/${goalId}/comments`, {
      ...(token ? { token } : {}),
    })
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to fetch comments')
    }
    throw error
  }
}

export async function createComment(
  goalId: number,
  data: CommentCreateData
): Promise<Comment> {
  const token = getAccessToken()
  try {
    return await fetchApi<Comment>(`/strategic/goals/${goalId}/comments`, {
      method: 'POST',
      ...(token ? { token } : {}),
      body: data,
    })
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to create comment')
    }
    throw error
  }
}

export async function updateComment(
  commentId: number,
  data: CommentUpdateData
): Promise<Comment> {
  const token = getAccessToken()
  try {
    return await fetchApi<Comment>(`/strategic/comments/${commentId}`, {
      method: 'PUT',
      ...(token ? { token } : {}),
      body: data,
    })
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to update comment')
    }
    throw error
  }
}

export async function deleteComment(commentId: number): Promise<{ message: string }> {
  const token = getAccessToken()
  try {
    return await fetchApi<{ message: string }>(`/strategic/comments/${commentId}`, {
      method: 'DELETE',
      ...(token ? { token } : {}),
    })
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to delete comment')
    }
    throw error
  }
}

// ==================== Notification API ====================

export async function listNotifications(params?: {
  page?: number
  per_page?: number
  unread_only?: boolean
}): Promise<Notification[]> {
  const token = getAccessToken()
  const searchParams = new URLSearchParams()
  if (params?.page) searchParams.set('page', String(params.page))
  if (params?.per_page) searchParams.set('per_page', String(params.per_page))
  if (params?.unread_only) searchParams.set('unread_only', 'true')
  const query = searchParams.toString() ? `?${searchParams}` : ''
  try {
    return await fetchApi<Notification[]>(`/strategic/notifications${query}`, {
      ...(token ? { token } : {}),
    })
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to fetch notifications')
    }
    throw error
  }
}

export async function markNotificationRead(
  notificationId: number
): Promise<{ message: string }> {
  const token = getAccessToken()
  try {
    return await fetchApi<{ message: string }>(
      `/strategic/notifications/${notificationId}/read`,
      {
        method: 'PUT',
        ...(token ? { token } : {}),
      }
    )
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to mark notification as read')
    }
    throw error
  }
}

export async function markAllNotificationsRead(): Promise<MarkAllReadResponse> {
  const token = getAccessToken()
  try {
    return await fetchApi<MarkAllReadResponse>(
      '/strategic/notifications/mark-all-read',
      {
        method: 'POST',
        ...(token ? { token } : {}),
      }
    )
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to mark all notifications as read')
    }
    throw error
  }
}

export async function getUnreadNotificationCount(): Promise<UnreadCountResponse> {
  const token = getAccessToken()
  try {
    return await fetchApi<UnreadCountResponse>(
      '/strategic/notifications/unread-count',
      {
        ...(token ? { token } : {}),
      }
    )
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to fetch unread notification count')
    }
    throw error
  }
}

// ==================== Attachment API ====================

export async function listAttachments(goalId: number): Promise<Attachment[]> {
  const token = getAccessToken()
  try {
    return await fetchApi<Attachment[]>(
      `/strategic/goals/${goalId}/attachments`,
      {
        ...(token ? { token } : {}),
      }
    )
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to fetch attachments')
    }
    throw error
  }
}

export async function uploadAttachment(
  goalId: number,
  file: File
): Promise<Attachment> {
  const token = getAccessToken()
  const formData = new FormData()
  formData.append('file', file)

  try {
    const response = await fetch(
      `${import.meta.env.VITE_API_URL || ''}${API_BASE}/strategic/goals/${goalId}/attachments`,
      {
        method: 'POST',
        headers: {
          ...(token ? { Authorization: `Bearer ${token}` } : {}),
        },
        body: formData,
      }
    )

    if (!response.ok) {
      const errorData = await response.json().catch(() => ({}))
      throw new Error(errorData.detail || 'Failed to upload attachment')
    }

    return await response.json()
  } catch (error: unknown) {
    if (error instanceof Error) {
      throw error
    }
    throw new Error('Failed to upload attachment')
  }
}

export async function deleteAttachment(
  attachmentId: number
): Promise<{ message: string }> {
  const token = getAccessToken()
  try {
    return await fetchApi<{ message: string }>(
      `/strategic/attachments/${attachmentId}`,
      {
        method: 'DELETE',
        ...(token ? { token } : {}),
      }
    )
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to delete attachment')
    }
    throw error
  }
}
