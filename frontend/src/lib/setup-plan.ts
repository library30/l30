import { validateEmail } from '@/utils/authValidation'
import { presets } from './setup-presets.json'

export const PLAN_VERSION = 1

export interface PlanBranding {
  library_name: string; library_short_name: string; contact_email: string; phone: string
  address_line1: string; address_line2: string; primary_color: string; accent_color: string
  hero_title: string; hero_subtitle: string; tagline: string
}
export interface PlanFeatures { preset: 'barebones' | 'small_library' | 'full'; overrides: Record<string, boolean> }
export interface PlanAi { model: string; temperature: number; system_prompt: string; guardrails: Record<string, unknown> }
export interface PlanIls {
  source_system: 'sirsi' | 'koha' | 'csv'
  field_mapping: Record<string, string>
  options: { migrate_patrons: boolean; migrate_catalog: boolean; migrate_checkouts: boolean; migrate_fines: boolean }
}
export interface SetupPlan {
  plan_version: number; generated_at: string
  branding: PlanBranding; features: PlanFeatures; ai_prefs: PlanAi; ils: PlanIls
}

export function buildPlan(plan: SetupPlan): string {
  return JSON.stringify(plan, null, 2)
}

export type ParseResult =
  | { ok: true; plan: SetupPlan }
  | { ok: false; reason: string }

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function invalid(field: string): ParseResult {
  return { ok: false, reason: `Check the plan field ${field}. Its value is missing or invalid.` }
}

export function isSetupEmail(value: string): boolean {
  return value.length <= 254 && validateEmail(value).isValid
}

// Mirror LibraryInfoCreate and BrandingCreate before changing any form fields.
const limits: Partial<Record<keyof PlanBranding, number>> = {
  library_name: 255, library_short_name: 20, address_line1: 100,
  address_line2: 255, phone: 20, hero_title: 500, hero_subtitle: 500,
}

function checkBranding(branding: unknown): ParseResult | null {
  if (!isRecord(branding)) return invalid('branding')
  for (const field of ['library_name', 'library_short_name', 'contact_email', 'phone', 'address_line1',
    'address_line2', 'primary_color', 'accent_color', 'hero_title', 'hero_subtitle', 'tagline'] as const) {
    const value = branding[field]
    if (field === 'contact_email' && typeof value === 'string' && value && !isSetupEmail(value)) {
      return invalid('branding.contact_email')
    }
    const limit = limits[field]
    if (limit && typeof value === 'string' && Array.from(value).length > limit) {
      return { ok: false, reason: `Shorten branding.${field} to ${limit} characters or fewer.` }
    }
    if (typeof value !== 'string' || (field.endsWith('_color') && !/^#[0-9a-f]{6}$/i.test(value))) {
      return invalid(`branding.${field}`)
    }
  }
  return null
}

export function parsePlan(text: string): ParseResult {
  let raw: unknown
  try { raw = JSON.parse(text) } catch { return { ok: false, reason: 'This file is not valid JSON.' } }
  if (!isRecord(raw)) return { ok: false, reason: 'This file is not a plan.' }
  if (raw.plan_version !== PLAN_VERSION) {
    return { ok: false, reason: `Unsupported plan_version. Expected v${PLAN_VERSION}.` }
  }
  if (typeof raw.generated_at !== 'string') return invalid('generated_at')
  const { branding, features, ai_prefs: ai, ils } = raw
  const brandingError = checkBranding(branding)
  if (brandingError) return brandingError

  if (!isRecord(features)) return invalid('features')
  if (typeof features.preset !== 'string' || !Object.prototype.hasOwnProperty.call(presets, features.preset)) return invalid('features.preset')
  if (!isRecord(features.overrides)) return invalid('features.overrides')
  for (const [key, value] of Object.entries(features.overrides)) {
    if (!Object.prototype.hasOwnProperty.call(presets.full, key) || typeof value !== 'boolean') return invalid(`features.overrides.${key}`)
  }

  if (!isRecord(ai)) return invalid('ai_prefs')
  if (typeof ai.model !== 'string' || !ai.model.trim() || ai.model.length > 100) return invalid('ai_prefs.model')
  if (typeof ai.temperature !== 'number' || ai.temperature < 0 || ai.temperature > 2) return invalid('ai_prefs.temperature')
  if (typeof ai.system_prompt !== 'string' || ai.system_prompt.length > 8000) return invalid('ai_prefs.system_prompt')
  if (!isRecord(ai.guardrails)) return invalid('ai_prefs.guardrails')

  if (!isRecord(ils)) return invalid('ils')
  if (typeof ils.source_system !== 'string' || !['sirsi', 'koha', 'csv'].includes(ils.source_system)) return invalid('ils.source_system')
  if (!isRecord(ils.field_mapping)) return invalid('ils.field_mapping')
  for (const [key, target] of Object.entries(ils.field_mapping)) {
    if (typeof target !== 'string') return invalid(`ils.field_mapping.${key}`)
  }
  if (!isRecord(ils.options)) return invalid('ils.options')
  for (const key of ['migrate_patrons', 'migrate_catalog', 'migrate_checkouts', 'migrate_fines']) {
    if (typeof ils.options[key] !== 'boolean') return invalid(`ils.options.${key}`)
  }
  return { ok: true, plan: raw as unknown as SetupPlan }
}
