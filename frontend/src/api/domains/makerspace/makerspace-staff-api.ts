/**
 * SPDX-FileCopyrightText: 2026 Luminary Nerds
 * SPDX-License-Identifier: AGPL-3.0-or-later
 */
// Makerspace API: the /staff/makerspace calls that were part of makerspace-api.ts (see also staff-makerspace-api.ts).
import { fetchApi } from '@/lib/api-client'
import type { CertificationTypeCreate, Consumable, ConsumableCreate, ConsumableStockAdjustment, JobComplete, JobPickup, JobReview, Maintenance, MaintenanceComplete, MaintenanceCreate, MakerspaceResourceCreate, Payment, PaymentCreate, PaymentRefund, ReservationCheckIn, ReservationCheckOut, SafetyIncident, SafetyIncidentCreate, SafetyIncidentResolve } from './makerspace-staff-types'
import type { Certification, CertificationStatus, CertificationType, Job, MakerspaceResource, Reservation } from './makerspace-types'

// ==================== Staff Certification Functions ====================

export interface StaffCertificationListItem extends Certification {
  certification_type_name?: string
  user_name?: string
}

export interface StaffCertificationListResponse {
  items: StaffCertificationListItem[]
  total: number
  page: number
  per_page: number
}

export async function getStaffCertifications(
  token: string,
  params?: {
    user_id?: number
    certification_type_id?: number
    status?: CertificationStatus
    page?: number
    per_page?: number
  }
): Promise<StaffCertificationListResponse> {
  const searchParams = new URLSearchParams()
  if (params?.user_id) searchParams.set('user_id', String(params.user_id))
  if (params?.certification_type_id) searchParams.set('certification_type_id', String(params.certification_type_id))
  if (params?.status) searchParams.set('status', params.status)
  if (params?.page) searchParams.set('page', String(params.page))
  if (params?.per_page) searchParams.set('per_page', String(params.per_page))

  const query = searchParams.toString()
  return await fetchApi<StaffCertificationListResponse>(
    `/staff/makerspace/certifications${query ? `?${query}` : ''}`,
    { token }
  )
}

export async function getExpiringCertifications(
  token: string,
  days = 30
): Promise<StaffCertificationListItem[]> {
  return await fetchApi<StaffCertificationListItem[]>(
    `/staff/makerspace/certifications/expiring?days=${days}`,
    { token }
  )
}

export async function certifyUser(
  token: string,
  userId: number,
  certificationTypeId: number,
  notes?: string
): Promise<Certification> {
  const params = new URLSearchParams()
  params.set('certification_type_id', String(certificationTypeId))
  if (notes) params.set('notes', notes)

  return await fetchApi<Certification>(
    `/staff/makerspace/certifications/${userId}/certify?${params.toString()}`,
    { method: 'POST', token }
  )
}

export async function suspendCertification(
  token: string,
  certificationId: number,
  reason: string
): Promise<{ message: string }> {
  return await fetchApi<{ message: string }>(
    `/staff/makerspace/certifications/${certificationId}/suspend?reason=${encodeURIComponent(reason)}`,
    { method: 'POST', token }
  )
}

export async function reinstateCertification(
  token: string,
  certificationId: number,
  notes?: string
): Promise<{ message: string }> {
  const params = notes ? `?notes=${encodeURIComponent(notes)}` : ''
  return await fetchApi<{ message: string }>(
    `/staff/makerspace/certifications/${certificationId}/reinstate${params}`,
    { method: 'POST', token }
  )
}

// ==================== Staff Resource Functions ====================

export async function createResource(
  token: string,
  data: MakerspaceResourceCreate
): Promise<MakerspaceResource> {
  return await fetchApi<MakerspaceResource>('/staff/makerspace/resources', {
    method: 'POST',
    token,
    body: data,
  })
}

// ==================== Staff Certification Type Functions ====================

export async function createCertificationType(
  token: string,
  data: CertificationTypeCreate
): Promise<CertificationType> {
  return await fetchApi<CertificationType>('/staff/makerspace/certification-types', {
    method: 'POST',
    token,
    body: data,
  })
}

// ==================== Staff Reservation Functions ====================

export async function approveReservation(
  token: string,
  reservationId: number,
  notes?: string
): Promise<Reservation> {
  const params = notes ? `?notes=${encodeURIComponent(notes)}` : ''
  return await fetchApi<Reservation>(
    `/staff/makerspace/reservations/${reservationId}/approve${params}`,
    { method: 'POST', token }
  )
}

export async function checkInReservation(
  token: string,
  reservationId: number,
  data?: ReservationCheckIn
): Promise<Reservation> {
  return await fetchApi<Reservation>(
    `/staff/makerspace/reservations/${reservationId}/check-in`,
    {
      method: 'POST',
      token,
      body: data || {},
    }
  )
}

export async function checkOutReservation(
  token: string,
  reservationId: number,
  data?: ReservationCheckOut
): Promise<Reservation> {
  return await fetchApi<Reservation>(
    `/staff/makerspace/reservations/${reservationId}/check-out`,
    {
      method: 'POST',
      token,
      body: data || {},
    }
  )
}

export async function markReservationNoShow(
  token: string,
  reservationId: number
): Promise<{ message: string }> {
  return await fetchApi<{ message: string }>(
    `/staff/makerspace/reservations/${reservationId}/no-show`,
    { method: 'POST', token }
  )
}

// ==================== Staff Job Functions ====================

export async function reviewJob(
  token: string,
  jobId: number,
  review: JobReview
): Promise<Job> {
  return await fetchApi<Job>(`/staff/makerspace/jobs/${jobId}/review`, {
    method: 'POST',
    token,
    body: review,
  })
}

export async function startJob(token: string, jobId: number): Promise<Job> {
  return await fetchApi<Job>(`/staff/makerspace/jobs/${jobId}/start`, {
    method: 'POST',
    token,
  })
}

export async function completeJob(
  token: string,
  jobId: number,
  completion: JobComplete
): Promise<Job> {
  return await fetchApi<Job>(`/staff/makerspace/jobs/${jobId}/complete`, {
    method: 'POST',
    token,
    body: completion,
  })
}

export async function markJobReadyForPickup(
  token: string,
  jobId: number
): Promise<Job> {
  return await fetchApi<Job>(`/staff/makerspace/jobs/${jobId}/ready-pickup`, {
    method: 'POST',
    token,
  })
}

export async function markJobPickedUp(
  token: string,
  jobId: number,
  data?: JobPickup
): Promise<Job> {
  return await fetchApi<Job>(`/staff/makerspace/jobs/${jobId}/pickup`, {
    method: 'POST',
    token,
    body: data || {},
  })
}

export async function failJob(
  token: string,
  jobId: number,
  reason: string
): Promise<{ message: string }> {
  return await fetchApi<{ message: string }>(
    `/staff/makerspace/jobs/${jobId}/fail?reason=${encodeURIComponent(reason)}`,
    { method: 'POST', token }
  )
}

export async function reorderJobQueue(
  token: string,
  jobIds: number[]
): Promise<Job[]> {
  return await fetchApi<Job[]>('/staff/makerspace/jobs/reorder', {
    method: 'POST',
    token,
    body: jobIds,
  })
}

// ==================== Staff Consumable Functions ====================

export async function createConsumable(
  token: string,
  data: ConsumableCreate
): Promise<Consumable> {
  return await fetchApi<Consumable>('/staff/makerspace/consumables', {
    method: 'POST',
    token,
    body: data,
  })
}

export async function adjustConsumableStock(
  token: string,
  consumableId: number,
  adjustment: ConsumableStockAdjustment
): Promise<Consumable> {
  return await fetchApi<Consumable>(
    `/staff/makerspace/consumables/${consumableId}/adjust-stock`,
    {
      method: 'POST',
      token,
      body: adjustment,
    }
  )
}

// ==================== Staff Incident Functions ====================

export async function createIncident(
  token: string,
  data: SafetyIncidentCreate
): Promise<SafetyIncident> {
  return await fetchApi<SafetyIncident>('/staff/makerspace/incidents', {
    method: 'POST',
    token,
    body: data,
  })
}

export async function resolveIncident(
  token: string,
  incidentId: number,
  data?: SafetyIncidentResolve
): Promise<{ message: string }> {
  return await fetchApi<{ message: string }>(
    `/staff/makerspace/incidents/${incidentId}/resolve`,
    {
      method: 'POST',
      token,
      body: data || {},
    }
  )
}

// ==================== Staff Maintenance Functions ====================

export async function scheduleMaintenance(
  token: string,
  data: MaintenanceCreate
): Promise<Maintenance> {
  return await fetchApi<Maintenance>('/staff/makerspace/maintenance', {
    method: 'POST',
    token,
    body: data,
  })
}

export async function startMaintenance(
  token: string,
  maintenanceId: number
): Promise<Maintenance> {
  return await fetchApi<Maintenance>(
    `/staff/makerspace/maintenance/${maintenanceId}/start`,
    { method: 'POST', token }
  )
}

export async function completeMaintenance(
  token: string,
  maintenanceId: number,
  completion: MaintenanceComplete
): Promise<Maintenance> {
  return await fetchApi<Maintenance>(
    `/staff/makerspace/maintenance/${maintenanceId}/complete`,
    {
      method: 'POST',
      token,
      body: completion,
    }
  )
}

// ==================== Staff Payment Functions ====================

export async function createPayment(
  token: string,
  data: PaymentCreate
): Promise<Payment> {
  return await fetchApi<Payment>('/staff/makerspace/payments', {
    method: 'POST',
    token,
    body: data,
  })
}

export async function refundPayment(
  token: string,
  paymentId: number,
  refundData: PaymentRefund
): Promise<Payment> {
  return await fetchApi<Payment>(
    `/staff/makerspace/payments/${paymentId}/refund`,
    {
      method: 'POST',
      token,
      body: refundData,
    }
  )
}
