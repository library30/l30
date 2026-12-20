/**
 * SPDX-FileCopyrightText: 2026 Luminary Nerds
 * SPDX-License-Identifier: AGPL-3.0-or-later
 */
// Legal resources API: create, update, delete, and feedback calls.
import { fetchApi } from '@/lib/api-client'
import type { CourtLocationCreateRequest, DeadlineCalculationRequest, ExpungementEligibilityCheckRequest, FeeWaiverEligibilityCheckRequest, FormFinderAnswerSubmitRequest, FormFinderWizardStartRequest, LegalClinicCreateRequest, LegalClinicRegistrationCreateRequest, LegalFormCreateRequest, LegalFormPacketCreateRequest, LegalFormSearchRequest, LegalFormUpdateRequest, LegalGlossaryTermCreateRequest, LegalGuideCreateRequest, LegalGuideUpdateRequest, LegalServiceProviderCreateRequest, LegalServiceProviderSearchRequest, LegalTopicCreateRequest, LegalTopicUpdateRequest } from './legal-request-types'
import type { LegalClinic, LegalForm, LegalFormListResponse, LegalGuide, LegalProvider, LegalProviderListResponse, LegalTopic } from './legal-resource-types'
import type { CourtLocation, DeadlineCalculationResponse, ExpungementEligibilityResponse, FeeWaiverEligibilityResponse, FormFinderResultsResponse, FormFinderWizardResponse, LegalClinicRegistration, LegalFormPacket, LegalGlossaryTerm, WizardHelpResponse } from './legal-response-types'

// ==================== Non-GET API Functions ====================

export async function createLegalTopic(data: LegalTopicCreateRequest): Promise<LegalTopic> {
  return fetchApi<LegalTopic>('/legal/topics', {
    method: 'POST',
    body: JSON.stringify(data),
  })
}

export async function updateLegalTopic(topicId: number, data: LegalTopicUpdateRequest): Promise<LegalTopic> {
  return fetchApi<LegalTopic>(`/legal/topics/${topicId}`, {
    method: 'PATCH',
    body: JSON.stringify(data),
  })
}

export async function searchLegalForms(
  searchRequest: LegalFormSearchRequest,
  params?: { offset?: number; limit?: number }
): Promise<LegalFormListResponse> {
  const searchParams = new URLSearchParams()
  if (params?.offset !== undefined) searchParams.set('offset', String(params.offset))
  if (params?.limit !== undefined) searchParams.set('limit', String(params.limit))

  const query = searchParams.toString()
  return fetchApi<LegalFormListResponse>(`/legal/forms/search${query ? `?${query}` : ''}`, {
    method: 'POST',
    body: JSON.stringify(searchRequest),
  })
}

export async function trackFormDownload(formId: number): Promise<{ status: string }> {
  return fetchApi<{ status: string }>(`/legal/forms/${formId}/download`, {
    method: 'POST',
  })
}

export async function createLegalForm(data: LegalFormCreateRequest): Promise<LegalForm> {
  return fetchApi<LegalForm>('/legal/forms', {
    method: 'POST',
    body: JSON.stringify(data),
  })
}

export async function updateLegalForm(formId: number, data: LegalFormUpdateRequest): Promise<LegalForm> {
  return fetchApi<LegalForm>(`/legal/forms/${formId}`, {
    method: 'PATCH',
    body: JSON.stringify(data),
  })
}

export async function createFormPacket(data: LegalFormPacketCreateRequest): Promise<LegalFormPacket> {
  return fetchApi<LegalFormPacket>('/legal/packets', {
    method: 'POST',
    body: JSON.stringify(data),
  })
}

export async function recordGuideHelpful(guideId: number, wasHelpful: boolean): Promise<{ status: string }> {
  return fetchApi<{ status: string }>(`/legal/guides/${guideId}/helpful?was_helpful=${wasHelpful}`, {
    method: 'POST',
  })
}

export async function createLegalGuide(data: LegalGuideCreateRequest): Promise<LegalGuide> {
  return fetchApi<LegalGuide>('/legal/guides', {
    method: 'POST',
    body: JSON.stringify(data),
  })
}

export async function updateLegalGuide(guideId: number, data: LegalGuideUpdateRequest): Promise<LegalGuide> {
  return fetchApi<LegalGuide>(`/legal/guides/${guideId}`, {
    method: 'PATCH',
    body: JSON.stringify(data),
  })
}

export async function publishLegalGuide(guideId: number): Promise<LegalGuide> {
  return fetchApi<LegalGuide>(`/legal/guides/${guideId}/publish`, {
    method: 'POST',
  })
}

export async function searchLegalProviders(
  searchRequest: LegalServiceProviderSearchRequest,
  params?: { offset?: number; limit?: number }
): Promise<LegalProviderListResponse> {
  const searchParams = new URLSearchParams()
  if (params?.offset !== undefined) searchParams.set('offset', String(params.offset))
  if (params?.limit !== undefined) searchParams.set('limit', String(params.limit))

  const query = searchParams.toString()
  return fetchApi<LegalProviderListResponse>(`/legal/providers/search${query ? `?${query}` : ''}`, {
    method: 'POST',
    body: JSON.stringify(searchRequest),
  })
}

export async function createLegalProvider(data: LegalServiceProviderCreateRequest): Promise<LegalProvider> {
  return fetchApi<LegalProvider>('/legal/providers', {
    method: 'POST',
    body: JSON.stringify(data),
  })
}

export async function registerForClinic(
  clinicId: number,
  data: LegalClinicRegistrationCreateRequest
): Promise<LegalClinicRegistration> {
  return fetchApi<LegalClinicRegistration>(`/legal/clinics/${clinicId}/register`, {
    method: 'POST',
    body: JSON.stringify(data),
  })
}

export async function cancelClinicRegistration(registrationId: number): Promise<void> {
  return fetchApi<void>(`/legal/clinics/registrations/${registrationId}`, {
    method: 'DELETE',
  })
}

export async function createLegalClinic(data: LegalClinicCreateRequest): Promise<LegalClinic> {
  return fetchApi<LegalClinic>('/legal/clinics', {
    method: 'POST',
    body: JSON.stringify(data),
  })
}

export async function createCourt(data: CourtLocationCreateRequest): Promise<CourtLocation> {
  return fetchApi<CourtLocation>('/legal/courts', {
    method: 'POST',
    body: JSON.stringify(data),
  })
}

export async function startFormFinderWizard(data?: FormFinderWizardStartRequest): Promise<FormFinderWizardResponse> {
  return fetchApi<FormFinderWizardResponse>('/legal/wizard/start', {
    method: 'POST',
    body: data ? JSON.stringify(data) : undefined,
  })
}

export async function submitWizardAnswer(
  sessionToken: string,
  data: FormFinderAnswerSubmitRequest
): Promise<FormFinderWizardResponse> {
  return fetchApi<FormFinderWizardResponse>(`/legal/wizard/${sessionToken}/answer`, {
    method: 'POST',
    body: JSON.stringify(data),
  })
}

export async function completeWizard(sessionToken: string): Promise<FormFinderResultsResponse> {
  return fetchApi<FormFinderResultsResponse>(`/legal/wizard/${sessionToken}/complete`, {
    method: 'POST',
  })
}

export async function requestWizardHelp(sessionToken: string, reason: string): Promise<WizardHelpResponse> {
  return fetchApi<WizardHelpResponse>(`/legal/wizard/${sessionToken}/help?reason=${encodeURIComponent(reason)}`, {
    method: 'POST',
  })
}

export async function createGlossaryTerm(data: LegalGlossaryTermCreateRequest): Promise<LegalGlossaryTerm> {
  return fetchApi<LegalGlossaryTerm>('/legal/glossary', {
    method: 'POST',
    body: JSON.stringify(data),
  })
}

export async function calculateDeadline(data: DeadlineCalculationRequest): Promise<DeadlineCalculationResponse> {
  return fetchApi<DeadlineCalculationResponse>('/legal/deadlines/calculate', {
    method: 'POST',
    body: JSON.stringify(data),
  })
}

export async function checkFeeWaiverEligibility(
  data: FeeWaiverEligibilityCheckRequest
): Promise<FeeWaiverEligibilityResponse> {
  return fetchApi<FeeWaiverEligibilityResponse>('/legal/fee-waiver/check', {
    method: 'POST',
    body: JSON.stringify(data),
  })
}

export async function checkExpungementEligibility(
  data: ExpungementEligibilityCheckRequest
): Promise<ExpungementEligibilityResponse> {
  return fetchApi<ExpungementEligibilityResponse>('/legal/expungement/check', {
    method: 'POST',
    body: JSON.stringify(data),
  })
}
