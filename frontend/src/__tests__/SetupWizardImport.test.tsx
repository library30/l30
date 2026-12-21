import { describe, it, expect, vi } from 'vitest'
import SetupWizardPage, { applyPlanToConfig } from '@/pages/SetupWizardPage'
import { useState } from 'react'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import SetupStepFeatures from '@/components/setup/SetupStepFeatures'
import SetupStepReview from '@/components/setup/SetupStepReview'
import { PLAN_VERSION, parsePlan } from '@/lib/setup-plan'

const base = {
  library_name: '', library_short_name: '', contact_email: '', phone: '',
  address_line1: '', address_line2: '', admin_first_name: '', admin_last_name: '',
  admin_email: '', admin_password: '',
  feature_preset: 'small_library' as const, feature_overrides: {},
  primary_color: '#8B5E5E', accent_color: '#D49898',
  hero_title: '', hero_subtitle: 'You belong here.', tagline: '',
}

vi.mock('@/contexts/BrandingContext', () => ({ useBrandingContext: () => ({ branding: base }) }))
vi.mock('@/contexts/AuthContext', () => ({ useAuth: () => ({}) }))

const plan = {
  plan_version: PLAN_VERSION, generated_at: 'x',
  branding: { ...base, library_name: 'SCPL', admin_password: 'ignore', admin_email: 'ignore' },
  features: { preset: 'full' as const, overrides: { events_enabled: false, front_desk_enabled: false } },
  ai_prefs: { model: 'x', temperature: 0.5, system_prompt: '', guardrails: {} },
  ils: { source_system: 'koha' as const, field_mapping: {}, options: { migrate_patrons: true, migrate_catalog: true, migrate_checkouts: false, migrate_fines: false } },
}

it.each([
  ['features.overrides.typo', { features: { ...plan.features, overrides: { typo: true } } }],
  ['branding.contact_email', { branding: { ...plan.branding, contact_email: 'desk..team@cedar.example' } }],
  ['branding.contact_email', { branding: { ...plan.branding, contact_email: 'a'.repeat(300) + '@cedar.example' } }],
  ['branding.phone', { branding: { ...plan.branding, phone: '1'.repeat(21) } }],
  ['branding.address_line1', { branding: { ...plan.branding, address_line1: 'x'.repeat(101) } }],
] as const)('preserves the current form when %s is invalid', async (field, patch) => {
  render(<SetupWizardPage />)
  const name = screen.getByLabelText(/Library name/i)
  await userEvent.type(name, 'West')
  const file = new File([], 'plan.json', { type: 'application/json' })
  file.text = async () => JSON.stringify({ ...plan, ...patch })
  await userEvent.upload(screen.getByTestId('plan-import'), file)
  expect(await screen.findByRole('alert')).toHaveTextContent(field)
  expect(name).toHaveValue('West')
})

describe('applyPlanToConfig', () => {
  it('merges a plan into setup config without touching admin credentials', () => {
    const result = parsePlan(JSON.stringify(plan))
    if (!result.ok) throw new Error(result.reason)
    const next = applyPlanToConfig(base, result.plan)
    expect(next.feature_overrides).toEqual(plan.features.overrides)
    render(<SetupStepReview config={next} onBack={vi.fn()} onSubmit={vi.fn()} />)
    expect(screen.getByText('24 of 25 enabled')).toBeInTheDocument()
    expect(screen.getByText(/Front desk.*Off/)).toBeInTheDocument()
    expect(screen.getByText(/Events.*Off/)).toBeInTheDocument()
    expect(next.library_name).toBe('SCPL')
    expect(next.feature_preset).toBe('full')
    expect(next.admin_email).toBe('')
    expect(next.admin_password).toBe('')
  })
})

it('supports keyboard changes and warns before resetting custom choices', async () => {
  function Features() {
    const [config, setConfig] = useState<Parameters<typeof applyPlanToConfig>[0]>(base)
    return <SetupStepFeatures config={config} onChange={setConfig} onBack={vi.fn()} onNext={vi.fn()} />
  }
  const confirm = vi.fn().mockReturnValueOnce(false).mockReturnValueOnce(true)
  vi.stubGlobal('confirm', confirm)
  render(<Features />)
  await userEvent.click(screen.getByRole('button', { name: 'Customize' }))
  const rooms = screen.getByRole('switch', { name: 'Meeting Rooms' })
  const events = screen.getByRole('switch', { name: 'Events' })
  expect(rooms).not.toBeChecked()
  expect(events).toBeChecked()
  rooms.focus()
  await userEvent.keyboard(' ')
  expect(rooms).toBeChecked()
  await userEvent.click(events)
  expect(events).not.toBeChecked()
  const bare = screen.getByRole('button', { name: /Barebones/ })
  bare.focus()
  await userEvent.keyboard('{Enter}')
  expect(confirm).toHaveBeenCalled()
  expect(rooms).toBeChecked()
  expect(bare).toHaveFocus()
  await userEvent.keyboard('{Enter}')
  expect(rooms).not.toBeChecked()
  expect(events).not.toBeChecked()
  await userEvent.click(events)
  expect(events).toBeChecked()
  vi.unstubAllGlobals()
})
