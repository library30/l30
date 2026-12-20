/**
 * SPDX-FileCopyrightText: 2026 Luminary Nerds
 * SPDX-License-Identifier: AGPL-3.0-or-later
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen } from '@/__tests__/utils/test-utils'
import { BranchDetailModal } from '@/components/BranchDetailModal'
import * as branchApi from '@/api/branch-api'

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
  getBranchHours: vi.fn(),
}))

const branch = (over: Record<string, unknown>) =>
  ({
    code: 'X',
    status: 'active',
    address_line1: '1 Main St',
    city: 'Springfield',
    state: 'IL',
    zip_code: '62701',
    ...over,
  }) as unknown as branchApi.Branch

const hoursFor = [
  { id: 1, day_of_week: 'Monday', open_time: '09:00', close_time: '17:00', is_closed: false },
]

describe('BranchDetailModal bookmobile', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    flags.outreach = true
    vi.mocked(branchApi.getBranchHours).mockResolvedValue(hoursFor as never)
  })

  it('shows no hours and links to the schedule when the feature is on', async () => {
    render(
      <BranchDetailModal
        branch={branch({ id: 10, name: 'Bookmobile', branch_type: 'bookmobile' })}
        isOpen
        onClose={() => {}}
      />,
    )

    expect(await screen.findByRole('link', { name: 'See full schedule' })).toHaveAttribute('href', '/bookmobile')
    expect(screen.queryByText('Hours')).not.toBeInTheDocument()
    expect(screen.queryByRole('link', { name: /Get Directions/i })).not.toBeInTheDocument()
    expect(branchApi.getBranchHours).not.toHaveBeenCalled()
  })

  it('has no schedule link when the feature is off', async () => {
    flags.outreach = false
    render(
      <BranchDetailModal
        branch={branch({ id: 10, name: 'Bookmobile', branch_type: 'bookmobile' })}
        isOpen
        onClose={() => {}}
      />,
    )

    await screen.findAllByText('Bookmobile')
    expect(screen.queryByRole('link', { name: 'See full schedule' })).not.toBeInTheDocument()
    expect(screen.queryByText('Hours')).not.toBeInTheDocument()
    expect(branchApi.getBranchHours).not.toHaveBeenCalled()
  })

  it('still loads and shows hours for a regular branch', async () => {
    render(
      <BranchDetailModal
        branch={branch({ id: 1, name: 'Main Library', branch_type: 'main' })}
        isOpen
        onClose={() => {}}
      />,
    )

    expect(await screen.findByText('Hours')).toBeInTheDocument()
    expect(branchApi.getBranchHours).toHaveBeenCalledWith(1)
    expect(screen.getByRole('link', { name: /Get Directions/i })).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'See full schedule' })).not.toBeInTheDocument()
  })
})
