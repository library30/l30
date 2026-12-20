/**
 * SPDX-FileCopyrightText: 2026 Luminary Nerds
 * SPDX-License-Identifier: AGPL-3.0-or-later
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, waitFor, within } from '@/__tests__/utils/test-utils'
import { BranchFinder } from '@/components/BranchFinder'
import * as branchApi from '@/api/branch-api'
import * as bookmobileApi from '@/api/bookmobile-api'
import en from '@/i18n/translations/en.json'
import es from '@/i18n/translations/es.json'

const flags = vi.hoisted(() => ({ outreach: true }))

vi.mock('@/contexts/OrganizationFeaturesContext', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/contexts/OrganizationFeaturesContext')>()),
  useOrganizationFeatures: () => ({
    features: {},
    loading: false,
    isFeatureEnabled: (name: string) => (name === 'outreach_enabled' ? flags.outreach : false),
  }),
}))
vi.mock('@/api/branch-api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/branch-api')>()),
  listBranches: vi.fn(),
  getBranchHours: vi.fn(),
}))
vi.mock('@/api/bookmobile-api')
const captureException = vi.hoisted(() => vi.fn())
vi.mock('@/lib/sentry-lazy', () => ({ captureException }))

const branch = (over: Record<string, unknown>) =>
  ({
    code: 'X',
    status: 'active',
    phone: null,
    address_line1: '1 Main St',
    city: 'Springfield',
    state: 'IL',
    zip_code: '62701',
    latitude: null,
    longitude: null,
    ...over,
  }) as unknown as branchApi.Branch

const mainBranch = branch({ id: 1, name: 'Main Library', branch_type: 'main' })
const mobile = branch({ id: 10, name: 'Bookmobile', branch_type: 'bookmobile' })

const bookmobiles = [
  {
    id: 10,
    name: 'Bookmobile',
    phone: null,
    stops: [
      {
        id: 2,
        name: 'Later Stop',
        next_visit: { visit_date: '2027-01-12', start_time: '09:00:00', end_time: '10:00:00' },
      },
      {
        id: 1,
        name: 'Riverside Senior Center',
        next_visit: { visit_date: '2027-01-05', start_time: '10:00:00', end_time: '11:00:00' },
      },
      { id: 3, name: 'No Visits Stop', next_visit: null },
    ],
  },
] as unknown as bookmobileApi.PublicBookmobile[]

const hoursFor = [
  { id: 1, day_of_week: 'Monday', open_time: '09:00', close_time: '17:00', is_closed: false },
]

describe('BranchFinder bookmobile card', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    flags.outreach = true
    vi.mocked(branchApi.listBranches).mockResolvedValue([mainBranch, mobile])
    vi.mocked(branchApi.getBranchHours).mockResolvedValue(hoursFor as never)
    vi.mocked(bookmobileApi.getBookmobiles).mockResolvedValue(bookmobiles)
  })

  it('shows the next stop and a schedule link instead of hours and Directions', async () => {
    render(<BranchFinder />)

    expect(
      await screen.findByText('Next stop: Riverside Senior Center, Tuesday, January 5, 10:00 AM'),
    ).toBeInTheDocument()
    const link = screen.getByRole('link', { name: 'See full schedule' })
    expect(link).toHaveAttribute('href', '/bookmobile')
    expect(screen.queryByRole('link', { name: 'Directions to Bookmobile' })).not.toBeInTheDocument()
    const card = screen.getByRole('heading', { name: 'Bookmobile' }).closest('.p-4') as HTMLElement
    expect(within(card).queryByText(/Open now|Closed|Today/i)).not.toBeInTheDocument()
  })

  it('labels the bookmobile button See details and keeps the hours label on regular branches', async () => {
    render(<BranchFinder onSelectBranch={() => {}} />)

    expect(await screen.findByRole('button', { name: 'See details for Bookmobile' })).toHaveTextContent('See details')
    expect(screen.getByRole('button', { name: 'See hours and details for Main Library' })).toHaveTextContent(
      'See hours & details',
    )
  })

  it('reports a failed bookmobile request and still shows the schedule link', async () => {
    const err = new Error('network down')
    vi.mocked(bookmobileApi.getBookmobiles).mockRejectedValue(err)
    render(<BranchFinder />)

    expect(await screen.findByRole('link', { name: 'See full schedule' })).toBeInTheDocument()
    expect(captureException).toHaveBeenCalledWith(err)
  })

  it('keeps hours and Directions on regular branches', async () => {
    render(<BranchFinder />)

    expect(await screen.findByRole('link', { name: 'Directions to Main Library' })).toBeInTheDocument()
    await waitFor(() => expect(branchApi.getBranchHours).toHaveBeenCalledWith(1))
    expect(branchApi.getBranchHours).not.toHaveBeenCalledWith(10)
  })

  it('shows no schedule link and makes no bookmobile call when the feature is off', async () => {
    flags.outreach = false
    render(<BranchFinder />)

    await screen.findAllByText('Bookmobile')
    expect(screen.queryByRole('link', { name: 'See full schedule' })).not.toBeInTheDocument()
    expect(bookmobileApi.getBookmobiles).not.toHaveBeenCalled()
    expect(screen.queryByRole('link', { name: 'Directions to Bookmobile' })).not.toBeInTheDocument()
  })

  it('does not call the bookmobile API when the list has no bookmobile', async () => {
    vi.mocked(branchApi.listBranches).mockResolvedValue([mainBranch])
    render(<BranchFinder />)

    await screen.findAllByText('Main Library')
    expect(bookmobileApi.getBookmobiles).not.toHaveBeenCalled()
  })
})

describe('checkoutReturnsBlurb copy', () => {
  it('does not promise offline use in either language', () => {
    expect(en.branches.checkoutReturnsBlurb).not.toMatch(/offline/i)
    expect(es.branches.checkoutReturnsBlurb).not.toMatch(/sin conexi/i)
  })
})
