/**
 * SPDX-FileCopyrightText: 2026 Luminary Nerds
 * SPDX-License-Identifier: AGPL-3.0-or-later
 */
// Makerspace staff types: resource, reservation, job, consumable, incident, maintenance, payment payloads.
import type { components } from '@/api/generated/schema';
import type { PaymentStatus, ResourceStatus, ResourceType } from './makerspace-types'

// ==================== Staff Resource Types ====================

export interface MakerspaceResourceCreate {
  name: string
  description?: string
  resource_type: ResourceType
  location?: string
  asset_tag?: string
  status?: ResourceStatus
  requires_certification?: boolean
  certification_type_id?: number
  minimum_age?: number
  hourly_cost?: string
  setup_fee?: string
  max_reservation_hours?: number
  min_reservation_hours?: number
  available_from?: string
  available_until?: string
  available_days?: number[]
  build_volume_x?: number
  build_volume_y?: number
  build_volume_z?: number
  supported_materials?: string
  supported_file_formats?: string
  image_url?: string
}

export interface CertificationTypeCreate {
  name: string
  description?: string
  training_duration_hours?: string
  requires_safety_quiz?: boolean
  passing_score?: number
  validity_months?: number
  certification_fee?: string
  renewal_fee?: string
  training_materials_url?: string
  safety_video_url?: string
}

// ==================== Staff Reservation Types ====================

export interface ReservationCheckIn {
  notes?: string
}

export interface ReservationCheckOut {
  notes?: string
  consumable_usage?: ConsumableUsageCreate[]
}

export interface ConsumableUsageCreate {
  consumable_id: number
  quantity_used: number
}

// ==================== Staff Job Types ====================

export type JobPriority = components['schemas']['JobPriority'];
export interface JobReview {
  approved: boolean
  notes?: string
  rejection_reason?: string
  estimated_print_time_minutes?: number
  estimated_material_grams?: string
  estimated_cost?: string
  priority?: JobPriority
}

export interface JobComplete {
  actual_print_time_minutes: number
  actual_material_grams: string
  notes?: string
  consumable_usage?: ConsumableUsageCreate[]
}

export interface JobPickup {
  notes?: string
}

// ==================== Staff Consumable Types ====================

export type ConsumableUnit = components['schemas']['ConsumableUnit'];
export interface Consumable {
  id: number
  name: string
  description: string | null
  sku: string | null
  category: string | null
  material_type: string | null
  color: string | null
  diameter_mm: string | null
  unit: ConsumableUnit
  quantity_in_stock: string
  reorder_threshold: string
  reorder_quantity: string
  cost_per_unit: string
  price_per_unit: string
  supplier_name: string | null
  supplier_sku: string | null
  compatible_resources: string | null
  is_active: boolean
  last_order_date: string | null
  created_at: string
  updated_at: string | null
}

export interface ConsumableCreate {
  name: string
  description?: string
  sku?: string
  category?: string
  material_type?: string
  color?: string
  diameter_mm?: string
  unit?: ConsumableUnit
  quantity_in_stock?: string
  reorder_threshold?: string
  reorder_quantity?: string
  cost_per_unit?: string
  price_per_unit?: string
  supplier_name?: string
  supplier_sku?: string
  compatible_resources?: string
}

export interface ConsumableStockAdjustment {
  quantity: string
  reason: string
}

// ==================== Staff Incident Types ====================

export type IncidentSeverity = 'minor' | 'moderate' | 'serious' | 'critical';
export interface SafetyIncident {
  id: number
  incident_number: string
  resource_id: number | null
  reported_by_id: number | null
  involved_user_id: number | null
  incident_date: string
  severity: IncidentSeverity
  title: string
  description: string
  location: string | null
  injuries_reported: boolean
  injury_description: string | null
  equipment_damage: boolean
  damage_description: string | null
  immediate_action_taken: string | null
  first_aid_administered: boolean
  emergency_services_called: boolean
  investigated_by_id: number | null
  investigation_notes: string | null
  root_cause: string | null
  corrective_actions: string | null
  corrective_action_deadline: string | null
  corrective_action_completed_at: string | null
  follow_up_required: boolean
  follow_up_notes: string | null
  is_resolved: boolean
  resolved_at: string | null
  resolved_by_id: number | null
  created_at: string
  updated_at: string | null
  resource_name?: string
}

export interface SafetyIncidentCreate {
  resource_id?: number
  incident_date: string
  severity?: IncidentSeverity
  title: string
  description: string
  location?: string
  injuries_reported?: boolean
  injury_description?: string
  equipment_damage?: boolean
  damage_description?: string
  immediate_action_taken?: string
  first_aid_administered?: boolean
  emergency_services_called?: boolean
  involved_user_id?: number
}

export interface SafetyIncidentResolve {
  resolution_notes?: string
}

// ==================== Staff Maintenance Types ====================

export type MaintenanceType = 'preventive' | 'corrective' | 'emergency' | 'calibration' | 'cleaning'

export type MaintenanceStatus = 'scheduled' | 'in_progress' | 'completed' | 'cancelled' | 'overdue'

export interface Maintenance {
  id: number
  resource_id: number
  maintenance_type: MaintenanceType
  status: MaintenanceStatus
  scheduled_date: string
  scheduled_by_id: number | null
  title: string
  description: string | null
  checklist: string | null
  started_at: string | null
  completed_at: string | null
  performed_by_id: number | null
  findings: string | null
  parts_replaced: string | null
  parts_cost: string
  labor_hours: string
  next_maintenance_date: string | null
  notes: string | null
  created_at: string
  updated_at: string | null
  resource_name?: string
}

export interface MaintenanceCreate {
  resource_id: number
  maintenance_type?: MaintenanceType
  scheduled_date: string
  title: string
  description?: string
  checklist?: string
}

export interface MaintenanceComplete {
  findings?: string
  parts_replaced?: string
  parts_cost?: string
  labor_hours?: string
  notes?: string
  next_maintenance_date?: string
}

// ==================== Staff Payment Types ====================

export interface Payment {
  id: number
  user_id: number | null
  amount: string
  payment_method: string
  status: PaymentStatus
  payment_reference: string | null
  receipt_number: string | null
  machine_time_fee: string
  consumables_fee: string
  setup_fee: string
  refund_amount: string
  refunded_at: string | null
  refund_reason: string | null
  processed_by_id: number | null
  notes: string | null
  created_at: string
  updated_at: string | null
}

export interface PaymentCreate {
  user_id: number
  amount: string
  payment_method: string
  reservation_id?: number
  job_id?: number
  notes?: string
}

export interface PaymentRefund {
  amount: string
  reason: string
}
