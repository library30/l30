/**
 * SPDX-FileCopyrightText: 2026 Luminary Nerds
 * SPDX-License-Identifier: AGPL-3.0-or-later
 */
// Makerspace types: resources, certifications, reservations, jobs, operating hours, waitlist, workshops.
import type { components } from '@/api/generated/schema';

// ==================== Types ====================

export type ResourceType =
  | '3d_printer'
  | 'laser_cutter'
  | 'cnc_router'
  | 'vinyl_cutter'
  | 'embroidery_machine'
  | 'sewing_machine'
  | 'soldering_station'
  | 'electronics_workbench'
  | 'woodworking_station'
  | 'recording_studio'
  | 'video_editing_station'
  | 'vr_station'
  | 'other'

export type ResourceStatus = components['schemas']['ResourceStatus'];
export type ReservationStatus = 'pending' | 'confirmed' | 'checked_in' | 'completed' | 'cancelled' | 'no_show' | 'expired'

export type JobStatus =
  | 'submitted'
  | 'pending_review'
  | 'rejected'
  | 'approved'
  | 'queued'
  | 'in_progress'
  | 'paused'
  | 'failed'
  | 'completed'
  | 'ready_pickup'
  | 'picked_up'
  | 'cancelled'

export type CertificationStatus = components['schemas']['CertificationStatus'];
export type PaymentStatus = components['schemas']['PaymentStatus'];
export type WaitlistStatus = 'waiting' | 'notified' | 'expired' | 'cancelled' | 'fulfilled'

export type WorkshopStatus = components['schemas']['WorkshopStatus'];
export type WorkshopLevel = components['schemas']['WorkshopLevel'];
export type RegistrationStatus = 'registered' | 'waitlisted' | 'confirmed' | 'attended' | 'no_show' | 'cancelled'

export interface MakerspaceResource {
  id: number
  name: string
  description: string | null
  resource_type: ResourceType
  location: string | null
  asset_tag: string | null
  status: ResourceStatus
  requires_certification: boolean
  certification_type_id: number | null
  minimum_age: number
  hourly_cost: string
  setup_fee: string
  max_reservation_hours: number
  min_reservation_hours: number
  available_from: string
  available_until: string
  available_days: number[]
  build_volume_x: number | null
  build_volume_y: number | null
  build_volume_z: number | null
  supported_materials: string | null
  supported_file_formats: string | null
  image_url: string | null
  total_reservations: number
  total_hours_used: string
  total_revenue: string
  last_maintenance_date: string | null
  next_maintenance_date: string | null
  is_active: boolean
  created_at: string
}

export interface ResourceSummary {
  id: number
  name: string
  resource_type: ResourceType
  status: ResourceStatus
  location: string | null
  hourly_cost: string
  requires_certification: boolean
  certification_type_id: number | null
}

export interface TimeSlot {
  start_time: string
  end_time: string
  is_available: boolean
  reservation_id: number | null
}

export interface AvailabilityResponse {
  resource_id: number
  date: string
  slots: TimeSlot[]
}

export interface CertificationType {
  id: number
  name: string
  description: string | null
  training_duration_hours: string
  requires_safety_quiz: boolean
  passing_score: number
  validity_months: number
  certification_fee: string
  renewal_fee: string
  training_materials_url: string | null
  safety_video_url: string | null
  is_active: boolean
  created_at: string
}

export interface Certification {
  id: number
  user_id: number
  certification_type_id: number
  status: CertificationStatus
  training_completed_at: string | null
  quiz_score: number | null
  quiz_attempts: number
  certified_at: string | null
  expires_at: string | null
  certified_by_id: number | null
  suspended_at: string | null
  suspended_reason: string | null
  renewal_count: number
  notes: string | null
  created_at: string
  certification_type_name?: string
  user_name?: string
}

export interface Reservation {
  id: number
  user_id: number | null
  resource_id: number
  status: ReservationStatus
  start_time: string
  end_time: string
  checked_in_at: string | null
  checked_out_at: string | null
  project_name: string | null
  project_description: string | null
  estimated_cost: string
  actual_cost: string | null
  consumables_cost: string
  payment_status: PaymentStatus
  notes: string | null
  created_at: string
  user_name?: string
  user_email?: string
  resource_name?: string
  resource_type?: ResourceType
}

export interface ReservationCreate {
  resource_id: number
  start_time: string
  end_time: string
  project_name?: string
  project_description?: string
  notes?: string
}

export interface Job {
  id: number
  job_number: string
  user_id: number | null
  resource_id: number | null
  status: JobStatus
  priority: 'low' | 'normal' | 'high' | 'urgent'
  queue_position: number | null
  project_name: string
  project_description: string | null
  file_name: string | null
  file_size_bytes: number | null
  file_format: string | null
  material_type: string | null
  material_color: string | null
  infill_percentage: number | null
  layer_height: string | null
  supports_needed: boolean
  estimated_print_time_minutes: number | null
  estimated_material_grams: string | null
  actual_print_time_minutes: number | null
  actual_material_grams: string | null
  estimated_cost: string
  actual_cost: string | null
  material_cost: string
  machine_time_cost: string
  payment_status: PaymentStatus
  rejection_reason: string | null
  contact_email: string | null
  contact_phone: string | null
  notes: string | null
  created_at: string
  user_name?: string
  user_email?: string
  resource_name?: string
}

export interface JobCreate {
  resource_id?: number
  project_name: string
  project_description?: string
  material_type?: string
  material_color?: string
  infill_percentage?: number
  layer_height?: string
  supports_needed?: boolean
  contact_email?: string
  contact_phone?: string
  notes?: string
}

export interface CostEstimate {
  machine_time_hours: string
  machine_time_cost: string
  consumables_cost: string
  setup_fee: string
  total_cost: string
  breakdown: Array<{ item: string; cost: string }>
}

export interface QueueItem {
  position: number
  job_number: string
  status: string
  estimated_time_minutes: number | null
  resource_name: string | null
  submitted_at: string | null
}

export interface PaginatedResponse<T> {
  items: T[]
  total: number
  page: number
  per_page: number
}

// ==================== Operating Hours & Dynamic Availability ====================

export interface ResourceOperatingHours {
  resource_id: number
  resource_name: string
  available_from: string
  available_until: string
  available_days: number[]
  buffer_minutes: number
  min_reservation_hours: number
  max_reservation_hours: number
}

export interface DynamicTimeSlot {
  start_time: string
  end_time: string
  is_available: boolean
  is_past: boolean
  reservation_id: number | null
}

export interface DynamicAvailabilityResponse {
  resource_id: number
  resource_name: string
  date: string
  operating_hours: ResourceOperatingHours
  slots: DynamicTimeSlot[]
  waitlist_count: number
}

// ==================== Waitlist Types ====================

export interface WaitlistEntry {
  id: number
  user_id: number
  resource_id: number
  preferred_date: string
  preferred_start_time: string | null
  preferred_end_time: string | null
  flexible_dates: boolean
  status: WaitlistStatus
  position: number | null
  notified_at: string | null
  notification_expires_at: string | null
  notify_email: boolean
  notify_sms: boolean
  contact_phone: string | null
  notes: string | null
  created_at: string
  updated_at: string | null
  user_name?: string
  user_email?: string
  resource_name?: string
  resource_type?: string
}

export interface WaitlistCreate {
  resource_id: number
  preferred_date: string
  preferred_start_time?: string
  preferred_end_time?: string
  flexible_dates?: boolean
  notify_email?: boolean
  notify_sms?: boolean
  contact_phone?: string
  notes?: string
}

export interface WaitlistPosition {
  waitlist_id: number
  position: number
  total_waiting: number
  estimated_wait: string | null
}

// ==================== Workshop Types ====================

export interface Workshop {
  id: number
  title: string
  description: string | null
  short_description: string | null
  is_certification_training: boolean
  certification_type_id: number | null
  start_time: string
  end_time: string
  duration_minutes: number
  location: string | null
  room_id: number | null
  is_virtual: boolean
  virtual_meeting_url: string | null
  max_participants: number
  min_participants: number
  current_participants: number
  allow_waitlist: boolean
  waitlist_count: number
  instructor_id: number | null
  instructor_name: string | null
  instructor_bio: string | null
  skill_level: WorkshopLevel
  prerequisites: string | null
  age_requirement: number
  required_materials: string | null
  fee: string
  materials_fee: string
  materials_included: boolean
  registration_opens_at: string | null
  registration_closes_at: string | null
  registration_required: boolean
  cancellation_deadline_hours: number
  status: WorkshopStatus
  resources_used: string | null
  image_url: string | null
  syllabus_url: string | null
  materials_list_url: string | null
  tags: string[] | null
  created_by_id: number | null
  created_at: string
  updated_at: string | null
  certification_type_name?: string
  instructor_user_name?: string
  room_name?: string
  spots_remaining?: number
  is_full?: boolean
  is_registration_open?: boolean
}

export interface WorkshopSummary {
  id: number
  title: string
  short_description: string | null
  start_time: string
  end_time: string
  location: string | null
  is_virtual: boolean
  skill_level: WorkshopLevel
  fee: string
  max_participants: number
  current_participants: number
  spots_remaining: number
  is_full: boolean
  has_waitlist: boolean
  waitlist_count: number
  is_certification_training: boolean
  certification_type_id: number | null
  instructor_name: string | null
  image_url: string | null
  tags: string[] | null
  status: WorkshopStatus
}

export interface WorkshopRegistration {
  id: number
  workshop_id: number
  user_id: number
  status: RegistrationStatus
  waitlist_position: number | null
  contact_email: string | null
  contact_phone: string | null
  payment_status: PaymentStatus
  amount_paid: string
  checked_in_at: string | null
  certification_awarded_id: number | null
  cancelled_at: string | null
  cancellation_reason: string | null
  refund_issued: boolean
  confirmation_sent_at: string | null
  reminder_sent_at: string | null
  notes: string | null
  created_at: string
  updated_at: string | null
}

export interface WorkshopRegistrationCreate {
  workshop_id: number
  contact_email?: string
  contact_phone?: string
  notes?: string
}

export interface MyWorkshopRegistration {
  registration_id: number
  workshop_id: number
  workshop_title: string
  workshop_start_time: string
  workshop_end_time: string
  workshop_location: string | null
  is_virtual: boolean
  virtual_meeting_url: string | null
  status: RegistrationStatus
  waitlist_position: number | null
  is_waitlisted: boolean
  confirmation_sent: boolean
  reminder_sent: boolean
}
