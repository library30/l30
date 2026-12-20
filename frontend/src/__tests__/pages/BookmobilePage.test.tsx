/**
 * SPDX-FileCopyrightText: 2026 Luminary Nerds
 * SPDX-License-Identifier: AGPL-3.0-or-later
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, within } from '../utils/test-utils'
import BookmobilePage from '@/pages/BookmobilePage'
import * as api from '@/api/bookmobile-api'

vi.mock('@/api/bookmobile-api')
vi.mock('@/components/bookmobile/BookmobileMap', () => ({ default: () => null }))

const stop = (id: number, name: string, address: string) => ({
  id,
  name,
  address_line1: address,
  city: 'Zanesville',
  state: 'OH',
  zip_code: '43701',
  latitude: 39.94,
  longitude: -82.01,
  location_notes: null,
})

const visit = (id: number, date: string, start: string, end: string, s: ReturnType<typeof stop>, extra = {}) => ({
  id,
  visit_date: date,
  start_time: start,
  end_time: end,
  status: 'scheduled' as const,
  cancellation_reason: null,
  stop: s,
  bookmobile_id: 1,
  bookmobile_name: 'Big Blue',
  ...extra,
})

const riverside = stop(1, 'Riverside Senior Center', '120 River Rd')
const grange = stop(2, 'Grange Hall', '9 Hill Rd')

function mockData(
  bookmobiles: api.PublicBookmobile[],
  visits: api.PublicVisit[] = []
) {
  vi.mocked(api.getBookmobiles).mockResolvedValue(bookmobiles)
  vi.mocked(api.getBookmobileSchedule).mockResolvedValue({
    start: '2027-01-04',
    end: '2027-01-31',
    visits,
  } as api.ScheduleResponse)
}

const oneBookmobile = (stops: api.PublicStopWithNext[], phone: string | null = null): api.PublicBookmobile => ({
  id: 1,
  name: 'Big Blue',
  phone,
  stops,
})

describe('BookmobilePage', () => {
  beforeEach(() => {
    vi.resetAllMocks()
  })

  it('renders visits grouped by date', async () => {
    mockData(
      [oneBookmobile([{ ...riverside, next_visit: null }, { ...grange, next_visit: null }])],
      [
        visit(2, '2027-01-05', '13:00:00', '14:30:00', grange),
        visit(1, '2027-01-05', '10:00:00', '11:30:00', riverside),
        visit(3, '2027-01-08', '10:00:00', '11:00:00', grange),
      ]
    )
    render(<BookmobilePage />)
    expect(await screen.findByRole('heading', { level: 3, name: 'Tuesday, January 5' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { level: 3, name: 'Friday, January 8' })).toBeInTheDocument()
    const jan5 = screen.getByRole('heading', { level: 3, name: 'Tuesday, January 5' }).parentElement!
    const items = within(jan5).getAllByRole('listitem')
    expect(items).toHaveLength(2)
    expect(items[0]).toHaveTextContent('Riverside Senior Center')
    expect(items[1]).toHaveTextContent('Grange Hall')
    expect(screen.getAllByRole('heading', { level: 1 })).toHaveLength(1)
  })

  it('shows canceled visit in words', async () => {
    mockData(
      [oneBookmobile([{ ...grange, next_visit: null }])],
      [
        visit(3, '2027-01-08', '10:00:00', '11:00:00', grange, {
          status: 'cancelled',
          cancellation_reason: 'Bookmobile in the shop',
        }),
      ]
    )
    render(<BookmobilePage />)
    expect(await screen.findByText('Canceled')).toBeInTheDocument()
    expect(screen.getByText('Bookmobile in the shop')).toBeInTheDocument()
    expect(screen.getByText(/10:00 AM – 11:00 AM/)).toBeInTheDocument()
  })

  it('all stops list shows next visit', async () => {
    mockData([
      oneBookmobile([
        { ...riverside, next_visit: { visit_date: '2027-01-05', start_time: '10:00:00', end_time: '11:30:00' } },
        { ...grange, next_visit: null },
      ]),
    ])
    render(<BookmobilePage />)
    expect(await screen.findByText(/Tuesday, January 5, 10:00/)).toBeInTheDocument()
    expect(screen.getAllByText('No visits scheduled').length).toBeGreaterThan(0)
    const allStops = screen.getByRole('heading', { level: 2, name: 'All stops' })
    expect(allStops).toBeInTheDocument()
  })

  it('empty state', async () => {
    mockData([oneBookmobile([], '555-0100')])
    render(<BookmobilePage />)
    expect(await screen.findByText("The bookmobile schedule hasn't been posted yet.")).toBeInTheDocument()
    expect(screen.getByText('Call 555-0100 for stop times.')).toBeInTheDocument()
  })

  it('shows bookmobile name when more than one', async () => {
    const second: api.PublicBookmobile = {
      id: 2,
      name: 'Little Red',
      phone: null,
      stops: [{ ...grange, next_visit: null }],
    }
    mockData(
      [oneBookmobile([{ ...riverside, next_visit: null }]), second],
      [visit(1, '2027-01-05', '10:00:00', '11:30:00', riverside)]
    )
    const { unmount } = render(<BookmobilePage />)
    expect((await screen.findAllByText(/Big Blue/)).length).toBeGreaterThan(0)
    expect(screen.getAllByText(/Little Red/).length).toBeGreaterThan(0)
    unmount()

    mockData(
      [oneBookmobile([{ ...riverside, next_visit: null }])],
      [visit(1, '2027-01-05', '10:00:00', '11:30:00', riverside)]
    )
    render(<BookmobilePage />)
    await screen.findByRole('heading', { level: 3, name: 'Tuesday, January 5' })
    expect(screen.queryByText(/Big Blue/)).not.toBeInTheDocument()
  })
})
