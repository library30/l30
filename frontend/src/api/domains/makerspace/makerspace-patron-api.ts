/**
 * SPDX-FileCopyrightText: 2026 Luminary Nerds
 * SPDX-License-Identifier: AGPL-3.0-or-later
 */
// Makerspace API: the patron-facing /makerspace calls (resources, certifications, reservations, jobs, cost, availability, waitlist, workshops).
import { fetchApi, isApiError } from '@/lib/api-client'
import type { AvailabilityResponse, Certification, CertificationStatus, CertificationType, CostEstimate, DynamicAvailabilityResponse, Job, JobCreate, JobStatus, MakerspaceResource, MyWorkshopRegistration, PaginatedResponse, QueueItem, Reservation, ReservationCreate, ReservationStatus, ResourceOperatingHours, ResourceStatus, ResourceSummary, ResourceType, WaitlistCreate, WaitlistEntry, WaitlistPosition, WaitlistStatus, Workshop, WorkshopLevel, WorkshopRegistration, WorkshopRegistrationCreate, WorkshopSummary } from './makerspace-types'

// ==================== Resource Functions ====================

export async function getResources(params?: {
  resource_type?: ResourceType
  status?: ResourceStatus
  page?: number
  per_page?: number
}): Promise<PaginatedResponse<ResourceSummary>> {
  const searchParams = new URLSearchParams()
  if (params?.resource_type) searchParams.set('resource_type', params.resource_type)
  if (params?.status) searchParams.set('status', params.status)
  if (params?.page) searchParams.set('page', String(params.page))
  if (params?.per_page) searchParams.set('per_page', String(params.per_page))

  const query = searchParams.toString()
  const raw = await fetchApi<{ data: ResourceSummary[]; pagination: { page: number; per_page: number; total: number } }>(
    `/makerspace/resources${query ? `?${query}` : ''}`
  )
  return {
    items: raw.data,
    total: raw.pagination.total,
    page: raw.pagination.page,
    per_page: raw.pagination.per_page,
  }
}

export async function getResource(resourceId: number): Promise<MakerspaceResource> {
  return await fetchApi<MakerspaceResource>(`/makerspace/resources/${resourceId}`)
}

export async function getResourceAvailability(
  resourceId: number,
  date: string,
  slotDurationMinutes = 60
): Promise<AvailabilityResponse> {
  return await fetchApi<AvailabilityResponse>(
    `/makerspace/resources/${resourceId}/availability?target_date=${date}&slot_duration_minutes=${slotDurationMinutes}`
  )
}

export async function getResourceTypes(): Promise<Array<{ value: string; label: string }>> {
  return await fetchApi<Array<{ value: string; label: string }>>('/makerspace/resource-types')
}

// ==================== Certification Functions ====================

export async function getCertificationTypes(): Promise<CertificationType[]> {
  return await fetchApi<CertificationType[]>('/makerspace/certifications/types')
}

export async function getCertificationType(typeId: number): Promise<CertificationType> {
  return await fetchApi<CertificationType>(`/makerspace/certifications/types/${typeId}`)
}

export async function getMyCertifications(
  token: string,
  status?: CertificationStatus
): Promise<Certification[]> {
  const params = status ? `?status=${status}` : ''
  return await fetchApi<Certification[]>(`/makerspace/my/certifications${params}`, { token })
}

export async function enrollInCertification(
  token: string,
  certificationTypeId: number
): Promise<Certification> {
  return await fetchApi<Certification>(`/makerspace/certifications/enroll/${certificationTypeId}`, {
    method: 'POST',
    token,
  })
}

export async function completeTraining(
  token: string,
  certificationId: number
): Promise<Certification> {
  return await fetchApi<Certification>(
    `/makerspace/certifications/${certificationId}/complete-training`,
    {
      method: 'POST',
      token,
    }
  )
}

export async function submitQuiz(
  token: string,
  certificationId: number,
  answers: Record<string, string | number>
): Promise<{ score: number; passed: boolean; passing_score: number; feedback?: Record<string, string> }> {
  return await fetchApi(`/makerspace/certifications/${certificationId}/submit-quiz`, {
    method: 'POST',
    token,
    body: { answers },
  })
}

// ==================== Reservation Functions ====================

export async function getMyReservations(
  token: string,
  params?: {
    status?: ReservationStatus
    start_date?: string
    end_date?: string
    page?: number
    per_page?: number
  }
): Promise<PaginatedResponse<Reservation>> {
  const searchParams = new URLSearchParams()
  if (params?.status) searchParams.set('status', params.status)
  if (params?.start_date) searchParams.set('start_date', params.start_date)
  if (params?.end_date) searchParams.set('end_date', params.end_date)
  if (params?.page) searchParams.set('page', String(params.page))
  if (params?.per_page) searchParams.set('per_page', String(params.per_page))

  const query = searchParams.toString()
  return await fetchApi<PaginatedResponse<Reservation>>(
    `/makerspace/my/reservations${query ? `?${query}` : ''}`,
    { token }
  )
}

export async function createReservation(
  token: string,
  data: ReservationCreate
): Promise<Reservation> {
  try {
    return await fetchApi<Reservation>('/makerspace/reservations', {
      method: 'POST',
      token,
      body: data,
    })
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to create reservation')
    }
    throw error
  }
}

export async function getReservation(token: string, reservationId: number): Promise<Reservation> {
  return await fetchApi<Reservation>(`/makerspace/reservations/${reservationId}`, { token })
}

export async function cancelReservation(
  token: string,
  reservationId: number,
  reason?: string
): Promise<void> {
  const params = reason ? `?reason=${encodeURIComponent(reason)}` : ''
  await fetchApi(`/makerspace/reservations/${reservationId}${params}`, {
    method: 'DELETE',
    token,
    skipJsonParse: true,
  })
}

// ==================== Job Queue Functions ====================

export async function getMyJobs(
  token: string,
  params?: {
    status?: JobStatus
    page?: number
    per_page?: number
  }
): Promise<PaginatedResponse<Job>> {
  const searchParams = new URLSearchParams()
  if (params?.status) searchParams.set('status', params.status)
  if (params?.page) searchParams.set('page', String(params.page))
  if (params?.per_page) searchParams.set('per_page', String(params.per_page))

  const query = searchParams.toString()
  return await fetchApi<PaginatedResponse<Job>>(
    `/makerspace/my/jobs${query ? `?${query}` : ''}`,
    { token }
  )
}

export async function submitJob(token: string, data: JobCreate): Promise<Job> {
  try {
    return await fetchApi<Job>('/makerspace/jobs', {
      method: 'POST',
      token,
      body: data,
    })
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to submit job')
    }
    throw error
  }
}

export async function uploadJobFile(
  token: string,
  jobId: number,
  file: File
): Promise<{ message: string; file_name: string; file_size: number }> {
  const formData = new FormData()
  formData.append('file', file)

  const response = await fetch(
    `${import.meta.env.VITE_API_URL || '/api/v1'}/makerspace/jobs/upload?job_id=${jobId}`,
    {
      method: 'POST',
      headers: {
        Authorization: `Bearer ${token}`,
      },
      body: formData,
    }
  )

  if (!response.ok) {
    const error = await response.json()
    throw new Error(error.detail || 'Failed to upload file')
  }

  return response.json()
}

export async function getJob(token: string, jobId: number): Promise<Job> {
  return await fetchApi<Job>(`/makerspace/jobs/${jobId}`, { token })
}

export async function getJobByNumber(token: string, jobNumber: string): Promise<Job> {
  return await fetchApi<Job>(`/makerspace/jobs/number/${jobNumber}`, { token })
}

export async function cancelJob(token: string, jobId: number, reason?: string): Promise<void> {
  const params = reason ? `?reason=${encodeURIComponent(reason)}` : ''
  await fetchApi(`/makerspace/jobs/${jobId}${params}`, {
    method: 'DELETE',
    token,
    skipJsonParse: true,
  })
}

export async function getQueueStatus(resourceId?: number): Promise<{ queue: QueueItem[]; total_jobs: number }> {
  const params = resourceId ? `?resource_id=${resourceId}` : ''
  return await fetchApi(`/makerspace/queue${params}`)
}

// ==================== Cost Calculation ====================

export async function calculateCost(
  resourceId: number,
  durationHours: number,
  consumables?: Array<{ consumable_id: number; quantity_used: number }>
): Promise<CostEstimate> {
  return await fetchApi<CostEstimate>('/makerspace/calculate-cost', {
    method: 'POST',
    body: {
      resource_id: resourceId,
      duration_hours: durationHours,
      consumables,
    },
  })
}

// ==================== Operating Hours & Dynamic Availability Functions ====================

export async function getResourceOperatingHours(resourceId: number): Promise<ResourceOperatingHours> {
  return await fetchApi<ResourceOperatingHours>(`/makerspace/resources/${resourceId}/operating-hours`)
}

export async function getDynamicAvailability(
  resourceId: number,
  date: string,
  slotDurationMinutes = 60
): Promise<DynamicAvailabilityResponse> {
  return await fetchApi<DynamicAvailabilityResponse>(
    `/makerspace/resources/${resourceId}/dynamic-availability?target_date=${date}&slot_duration_minutes=${slotDurationMinutes}`
  )
}

// ==================== Waitlist Functions ====================

export async function getMyWaitlistEntries(
  token: string,
  status?: WaitlistStatus
): Promise<WaitlistEntry[]> {
  const params = status ? `?status=${status}` : ''
  return await fetchApi<WaitlistEntry[]>(`/makerspace/my/waitlist${params}`, { token })
}

export async function joinWaitlist(
  token: string,
  data: WaitlistCreate
): Promise<WaitlistEntry> {
  try {
    return await fetchApi<WaitlistEntry>('/makerspace/waitlist', {
      method: 'POST',
      token,
      body: data,
    })
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to join waitlist')
    }
    throw error
  }
}

export async function getMakerspaceWaitlistPosition(
  token: string,
  waitlistId: number
): Promise<WaitlistPosition> {
  return await fetchApi<WaitlistPosition>(`/makerspace/waitlist/${waitlistId}/position`, { token })
}

export async function leaveWaitlist(token: string, waitlistId: number): Promise<void> {
  await fetchApi(`/makerspace/waitlist/${waitlistId}`, {
    method: 'DELETE',
    token,
    skipJsonParse: true,
  })
}

// ==================== Workshop Functions ====================

export async function getWorkshops(params?: {
  skill_level?: WorkshopLevel
  is_certification_training?: boolean
  start_date?: string
  end_date?: string
  page?: number
  per_page?: number
}): Promise<PaginatedResponse<WorkshopSummary>> {
  const searchParams = new URLSearchParams()
  if (params?.skill_level) searchParams.set('skill_level', params.skill_level)
  if (params?.is_certification_training !== undefined) {
    searchParams.set('is_certification_training', String(params.is_certification_training))
  }
  if (params?.start_date) searchParams.set('start_date', params.start_date)
  if (params?.end_date) searchParams.set('end_date', params.end_date)
  if (params?.page) searchParams.set('page', String(params.page))
  if (params?.per_page) searchParams.set('per_page', String(params.per_page))

  const query = searchParams.toString()
  return await fetchApi<PaginatedResponse<WorkshopSummary>>(
    `/makerspace/workshops${query ? `?${query}` : ''}`
  )
}

export async function getWorkshop(workshopId: number): Promise<Workshop> {
  return await fetchApi<Workshop>(`/makerspace/workshops/${workshopId}`)
}

export async function registerForWorkshop(
  token: string,
  workshopId: number,
  data?: WorkshopRegistrationCreate
): Promise<WorkshopRegistration> {
  try {
    return await fetchApi<WorkshopRegistration>(`/makerspace/workshops/${workshopId}/register`, {
      method: 'POST',
      token,
      body: data || { workshop_id: workshopId },
    })
  } catch (error: unknown) {
    if (isApiError(error)) {
      throw new Error(error.detail || 'Failed to register for workshop')
    }
    throw error
  }
}

export async function getMyWorkshopRegistrations(
  token: string,
  includePast = false
): Promise<MyWorkshopRegistration[]> {
  const params = includePast ? '?include_past=true' : ''
  return await fetchApi<MyWorkshopRegistration[]>(`/makerspace/my/workshops${params}`, { token })
}

export async function cancelWorkshopRegistration(
  token: string,
  workshopId: number,
  reason?: string
): Promise<void> {
  const params = reason ? `?reason=${encodeURIComponent(reason)}` : ''
  await fetchApi(`/makerspace/workshops/${workshopId}/registration${params}`, {
    method: 'DELETE',
    token,
    skipJsonParse: true,
  })
}
