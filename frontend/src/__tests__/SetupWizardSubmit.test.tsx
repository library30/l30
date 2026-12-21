import { describe, it, expect, vi, beforeEach } from 'vitest'

import { presets } from '@/lib/setup-presets.json'

const calls: any[] = []
vi.mock('@/lib/api-client', () => ({
  fetchApi: vi.fn(async (path: string, opts?: any) => {
    calls.push({ path, opts })
    if (path === '/setup/features') return presets.small_library
    // /setup/admin returns the founding admin's access token
    return path === '/setup/admin' ? { access_token: 'founding-admin-token' } : {}
  }),
}))

import { buildSubmitSequence } from '@/pages/SetupWizardPage'

const config = {
  library_name: 'Schitt Creek PL', library_short_name: 'SCPL',
  contact_email: 'hi@scpl.test', phone: '555-0100',
  address_line1: '1 Rose St', address_line2: '',
  admin_first_name: 'Moira', admin_last_name: 'Rose',
  admin_email: 'moira@scpl.test', admin_password: 'roseapothecary',
  feature_preset: 'small_library' as const, feature_overrides: { events_enabled: true },
  primary_color: '#8B5E5E', accent_color: '#D49898',
  hero_title: '', hero_subtitle: 'You belong here.', tagline: 'A little town',
}
const aiPrefs = { model: 'qwen2.5:0.5b', temperature: 0.7, system_prompt: '', guardrails: {} }

describe('setup wizard submit sequence', () => {
  beforeEach(() => { calls.length = 0 })
  it('posts the /setup/* bootstrap sequence in order', async () => {
    const { fetchApi } = await import('@/lib/api-client')
    await buildSubmitSequence(config, aiPrefs, fetchApi as any)
    expect(calls.map(c => `${c.opts?.method ?? 'GET'} ${c.path}`)).toEqual([
      'POST /setup/admin',
      'POST /setup/library-info',
      'POST /setup/branding',
      'POST /setup/features',
      'POST /setup/ai',
      'POST /setup/complete',
    ])
    const admin = JSON.parse(calls[0].opts.body)
    expect(admin).toEqual(expect.objectContaining({ first_name: 'Moira', last_name: 'Rose', email: 'moira@scpl.test' }))
    // Every post-admin step carries the founding admin's token (the
    // endpoints are admin-gated once an admin account exists)
    for (const c of calls.slice(1)) {
      expect(c.opts.token, `${c.path} must send the founding admin token`).toBe('founding-admin-token')
    }
    const feats = JSON.parse(calls[3].opts.body)
    expect(feats).toEqual({ preset: 'small_library', overrides: { events_enabled: true } })
    const ai = JSON.parse(calls[4].opts.body)
    expect(ai).toEqual(expect.objectContaining({ model: 'qwen2.5:0.5b' }))
  })
})

it('keeps the public details and returns the token for staff sign-in', async () => {
  const { fetchApi } = await import('@/lib/api-client')
  calls.length = 0
  const token = await buildSubmitSequence({ ...config, address_line2: 'West Wing' }, aiPrefs, fetchApi)
  expect(JSON.parse(calls[1].opts.body).address_line2).toBe('West Wing')
  expect(JSON.parse(calls[2].opts.body).hero_subtitle).toBe('You belong here.')
  expect(token).toBe('founding-admin-token')
})

it('resumes without creating another administrator', async () => {
  const { fetchApi } = await import('@/lib/api-client')
  calls.length = 0
  await buildSubmitSequence(config, aiPrefs, fetchApi, 'existing-session')
  expect(calls[0].path).toBe('/setup/library-info')
  expect(calls.every(c => c.opts.token === 'existing-session')).toBe(true)
})

it.each([undefined, {}, { ...presets.small_library, events_enabled: false }, { ...presets.small_library, events_enabled: 'true' }])(
  'stops on unconfirmed Events (case %#) and retries with one founder', async response => {
    const { fetchApi } = await import('@/lib/api-client')
    calls.length = 0
    const remember = vi.fn()
    vi.mocked(fetchApi).mockResolvedValueOnce({ access_token: 'founder' })
      .mockResolvedValueOnce({}).mockResolvedValueOnce({}).mockResolvedValueOnce(response)
    await expect(buildSubmitSequence(config, aiPrefs, fetchApi, undefined, remember)).rejects.toThrow(/saved.*Events/i)
    expect(calls).toHaveLength(0)
    expect(remember).toHaveBeenCalledWith('founder')
    await buildSubmitSequence(config, aiPrefs, fetchApi, remember.mock.calls[0]?.[0], remember)
    expect(remember).toHaveBeenCalledTimes(1)
    expect(calls.every(c => c.opts.token === 'founder')).toBe(true)
    expect(calls[calls.length - 1].path).toBe('/setup/complete')
  },
)

it('names a saved room mismatch when all other switches match', async () => {
  const { fetchApi } = await import('@/lib/api-client')
  const choice = { ...config, feature_overrides: { meeting_rooms_enabled: true } }
  await expect(buildSubmitSequence(choice, aiPrefs, fetchApi, 'founder')).rejects.toThrow(
    /Meeting Rooms \(reviewed on, saved value off\)/,
  )
})
