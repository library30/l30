/**
 * SPDX-FileCopyrightText: 2026 Luminary Nerds
 * SPDX-License-Identifier: AGPL-3.0-or-later
 */
import { it, expect, vi } from 'vitest'
import { render, screen } from './utils/test-utils'
import userEvent from '@testing-library/user-event'
import { StreamlinedCheckoutPage } from '../pages/StreamlinedCheckoutPage'
import { searchPatrons } from '../api/staff-api/patrons'

vi.mock('../components/shells/AdminShell', () => ({
  AdminShell: ({ children }: React.PropsWithChildren) => <main>{children}</main>,
}))
vi.mock('../contexts/AuthContext', () => ({ useAuth: () => ({ token: 'fictional' }) }))
vi.mock('../api/staff-api/patrons', () => ({
  searchPatrons: vi.fn(),
  getPatronCheckouts: async () => [],
}))
vi.mock('../api/staff-api/fines', () => ({ getPatronFineHistory: async () => { throw new Error('Financial reports disabled') } }))
vi.mock('../api/staff-api/circulation', () => ({
  staffCheckoutItem: async () => ({ id: 1, item_title: 'Paper Planes', due_date: '2027-01-15T12:00:00Z' }),
}))

it('waits for a search and distinguishes no matches from an unavailable search', async () => {
  const user = userEvent.setup()
  vi.mocked(searchPatrons).mockResolvedValueOnce({ patrons: [], page: 1, per_page: 20, total: 0 })
    .mockRejectedValueOnce(new Error('offline'))
  render(<StreamlinedCheckoutPage />)
  await user.click(screen.getByRole('button', { name: /search by name/i }))
  const field = screen.getByRole('textbox', { name: /patron name or email/i })
  await user.type(field, 'Kit')
  expect(screen.queryByText(/No patrons found/i)).toBeNull()
  await user.keyboard('{Enter}')
  expect(await screen.findByText(/No patrons found/i)).toHaveAttribute('role', 'status')
  expect(field).toHaveFocus()
  await user.keyboard('{Enter}')
  expect(await screen.findByText(/Search unavailable/i)).toBeVisible()
  expect(screen.queryByText(/No patrons found/i)).toBeNull()
})

it('keeps the scanner ready after a miss and announces checkout without audio', async () => {
  const user = userEvent.setup()
  vi.mocked(searchPatrons).mockResolvedValueOnce({ patrons: [], page: 1, per_page: 20, total: 0 })
  vi.mocked(searchPatrons).mockResolvedValueOnce({
    patrons: [{ id: 17, first_name: 'Kit', last_name: 'Lee', fines_balance: 2.75 } as import('../api/staff-api/patrons').Patron],
    page: 1, per_page: 20, total: 1,
  })
  render(<StreamlinedCheckoutPage />)
  const card = screen.getByRole('textbox')
  await user.type(card, 'MISS{Enter}')
  expect(await screen.findByRole('alert')).toBeVisible()
  expect(card).toHaveFocus()
  expect(card).toHaveValue('')
  await user.keyboard('CARD{Enter}')
  const sound = await screen.findByRole('button', { name: 'Scan sounds' })
  expect(screen.getAllByText('$2.75')[0]).toBeVisible()
  await user.click(sound)
  expect(sound).toHaveAttribute('aria-pressed', 'false')
  const item = screen.getByRole('textbox')
  expect(item).toHaveFocus()
  await user.keyboard('BOOK{Enter}')
  expect(await screen.findByText(/Paper Planes checked out/)).toHaveAttribute('role', 'status')
  expect(item).toHaveFocus()
  await user.click(screen.getByRole('button', { name: 'Finish checkout' }))
  expect(screen.getByRole('heading', { name: 'Checkout Complete' })).toHaveFocus()
  expect(screen.getByRole('button', { name: 'Print Receipt' })).toBeEnabled()
  await user.click(screen.getByRole('button', { name: 'Next Patron' }))
  expect(screen.getByRole('textbox')).toHaveFocus()
})
