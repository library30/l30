/**
 * SPDX-FileCopyrightText: 2026 Luminary Nerds
 * SPDX-License-Identifier: AGPL-3.0-or-later
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import userEvent from '@testing-library/user-event'
import { render, screen, waitFor, within } from '../../../../__tests__/utils/test-utils'
import { BookmobileTab } from '../BookmobileTab'
import { canManageBookmobile } from '../outreach-types'
import { apiErrorText } from '../bookmobile-errors'
import { ApiError } from '@/lib/api-client'
import * as api from '@/api/bookmobile-api'

vi.mock('@/api/bookmobile-api')
vi.mock('react-leaflet', () => ({
  MapContainer: ({ children }: { children: React.ReactNode }) => <div data-testid="point-map">{children}</div>,
  TileLayer: () => null,
  Marker: () => null,
  useMapEvents: () => null,
}))

const stop = (over: Partial<api.StaffStop> = {}): api.StaffStop => ({
  id: 7,
  name: 'Riverside Senior Center',
  address_line1: '120 River Rd',
  city: 'Zanesville',
  state: 'OH',
  zip_code: '43701',
  latitude: 39.94,
  longitude: -82.01,
  location_notes: null,
  next_visit: null,
  branch_id: 10,
  is_active: true,
  display_order: 0,
  needs_map_point: false,
  ...over,
})

const visit = (over: Partial<api.StaffVisit> = {}): api.StaffVisit => ({
  id: 100,
  stop_id: 7,
  visit_date: '2027-01-05',
  start_time: '10:00:00',
  end_time: '11:30:00',
  status: 'scheduled',
  cancellation_reason: null,
  closure_reason: null,
  ...over,
})

function setup(stops: api.StaffStop[], visits: api.StaffVisit[] = []) {
  vi.mocked(api.listBookmobileStops).mockResolvedValue(stops)
  vi.mocked(api.getBookmobiles).mockResolvedValue([
    { id: 10, name: 'Big Blue', phone: null, stops: [] } as unknown as api.PublicBookmobile,
  ])
  vi.mocked(api.listBookmobileStopVisits).mockResolvedValue(visits)
  vi.mocked(api.updateBookmobileStop).mockResolvedValue(stops[0] as api.StaffStop)
  vi.mocked(api.cancelBookmobileVisit).mockResolvedValue(visit({ status: 'cancelled' }))
  vi.mocked(api.repeatBookmobileVisits).mockResolvedValue({ created: 3, skipped: 0 } as api.VisitRepeatResult)
}

async function selectVisits(user: ReturnType<typeof userEvent.setup>) {
  await user.click(await screen.findByRole('button', { name: /^Visits for Riverside Senior Center$/ }))
}

describe('BookmobileTab', () => {
  beforeEach(() => {
    vi.resetAllMocks()
  })

  it('test help text mentions school stops', async () => {
    setup([stop()])
    render(<BookmobileTab />)
    expect(
      await screen.findByText(
        "Stops and visit times are shown to the public. School stops are public too. For visits to a patron's home, use Home Delivery."
      )
    ).toBeInTheDocument()
  })

  it('test repeat offers every 1 to 4 weeks only', async () => {
    const user = userEvent.setup()
    setup([stop()])
    render(<BookmobileTab />)
    await selectVisits(user)
    await user.click(await screen.findByRole('button', { name: 'Repeat' }))
    const select = screen.getByRole('combobox', { name: 'Every' })
    const values = within(select).getAllByRole('option').map((o) => (o as HTMLOptionElement).value)
    expect(values).toEqual(['1', '2', '3', '4'])
  })

  async function openRepeat(user: ReturnType<typeof userEvent.setup>) {
    setup([stop()])
    render(<BookmobileTab />)
    await selectVisits(user)
    await user.click(await screen.findByRole('button', { name: 'Repeat' }))
  }

  async function fillRepeat(
    user: ReturnType<typeof userEvent.setup>,
    first: string,
    last: string,
    start: string,
    end: string
  ) {
    const form = screen.getByRole('group', { name: 'Repeat visits' })
    await user.type(within(form).getByLabelText('First date'), first)
    await user.type(within(form).getByLabelText('Last date'), last)
    await user.type(within(form).getByLabelText('Start time'), start)
    await user.type(within(form).getByLabelText('End time'), end)
    await user.click(within(form).getByRole('button', { name: 'Add repeating visits' }))
  }

  it('test repeat blocks a range over a year', async () => {
    const user = userEvent.setup()
    await openRepeat(user)
    await fillRepeat(user, '2027-01-05', '2028-01-10', '10:00', '11:00')
    expect(await screen.findByText('Last date must be within a year of the first date.')).toBeInTheDocument()
    expect(api.repeatBookmobileVisits).not.toHaveBeenCalled()
  })

  it('test repeat blocks end before start', async () => {
    const user = userEvent.setup()
    await openRepeat(user)
    await fillRepeat(user, '2027-01-05', '2027-02-05', '11:00', '10:00')
    expect(await screen.findByText('End time must be after start time.')).toBeInTheDocument()
    expect(api.repeatBookmobileVisits).not.toHaveBeenCalled()
  })

  it('repeat sends a valid range', async () => {
    const user = userEvent.setup()
    await openRepeat(user)
    await fillRepeat(user, '2027-01-05', '2027-02-05', '10:00', '11:00')
    await waitFor(() =>
      expect(api.repeatBookmobileVisits).toHaveBeenCalledWith(7, {
        first_date: '2027-01-05',
        last_date: '2027-02-05',
        every_n_weeks: 1,
        start_time: '10:00',
        end_time: '11:00',
      })
    )
  })

  it('test cancel requires a reason', async () => {
    const user = userEvent.setup()
    setup([stop()], [visit()])
    render(<BookmobileTab />)
    await selectVisits(user)
    await user.click(await screen.findByRole('button', { name: /^Cancel visit on / }))
    const dialog = await screen.findByRole('dialog')
    const confirm = within(dialog).getByRole('button', { name: 'Cancel visit' })
    expect(confirm).toBeDisabled()
    expect(api.cancelBookmobileVisit).not.toHaveBeenCalled()
    await user.type(within(dialog).getByLabelText('Reason'), 'Bus in the shop')
    expect(confirm).toBeEnabled()
    await user.click(confirm)
    await waitFor(() => expect(api.cancelBookmobileVisit).toHaveBeenCalledWith(100, 'Bus in the shop'))
  })

  it('test stop needing point offers coordinate fields', async () => {
    const user = userEvent.setup()
    setup([stop({ latitude: null, longitude: null, needs_map_point: true })])
    render(<BookmobileTab />)
    await user.click(await screen.findByRole('button', { name: 'Edit Riverside Senior Center' }))
    expect(
      screen.getByText(
        "We couldn't find this address on the map. Enter the latitude and longitude, or click the map to set them."
      )
    ).toBeInTheDocument()
    await user.type(screen.getByLabelText('Latitude'), '40.1')
    await user.type(screen.getByLabelText('Longitude'), '-111.2')
    await user.click(screen.getByRole('button', { name: 'Save stop' }))
    await waitFor(() => expect(api.updateBookmobileStop).toHaveBeenCalledWith(7, { latitude: 40.1, longitude: -111.2 }))
  })

  const NEEDS_POINT =
    "We couldn't find this address on the map. Enter the latitude and longitude, or click the map to set them."

  it('keeps the form open on the saved stop when a created stop has no map point', async () => {
    const user = userEvent.setup()
    setup([])
    vi.mocked(api.createBookmobileStop).mockResolvedValue(
      stop({ id: 9, name: 'New Stop', latitude: null, longitude: null, needs_map_point: true })
    )
    render(<BookmobileTab />)
    await user.click(await screen.findByRole('button', { name: 'Add stop' }))
    await user.type(screen.getByLabelText('Stop name'), 'New Stop')
    await user.click(screen.getByRole('button', { name: 'Save stop' }))
    expect(await screen.findByText(NEEDS_POINT)).toBeInTheDocument()
    expect(screen.getByLabelText('Latitude')).toBeInTheDocument()
    expect(screen.getByLabelText('Longitude')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Edit stop' })).toBeInTheDocument()
  })

  it('keeps the form open on the saved stop when an updated stop has no map point', async () => {
    const user = userEvent.setup()
    setup([stop()])
    vi.mocked(api.updateBookmobileStop).mockResolvedValue(
      stop({ name: 'Moved', latitude: null, longitude: null, needs_map_point: true })
    )
    render(<BookmobileTab />)
    await user.click(await screen.findByRole('button', { name: 'Edit Riverside Senior Center' }))
    await user.type(screen.getByLabelText('Stop name'), ' 2')
    await user.click(screen.getByRole('button', { name: 'Save stop' }))
    expect(await screen.findByText(NEEDS_POINT)).toBeInTheDocument()
    expect(screen.getByLabelText('Latitude')).toBeInTheDocument()
  })

  it('closes the form after saving a stop that has a map point', async () => {
    const user = userEvent.setup()
    setup([stop()])
    render(<BookmobileTab />)
    await user.click(await screen.findByRole('button', { name: 'Edit Riverside Senior Center' }))
    await user.type(screen.getByLabelText('Stop name'), ' 2')
    await user.click(screen.getByRole('button', { name: 'Save stop' }))
    await waitFor(() => expect(screen.queryByRole('heading', { name: 'Edit stop' })).not.toBeInTheDocument())
  })

  it('shows an alert with Retry instead of "No stops yet" when the stops fail to load', async () => {
    const user = userEvent.setup()
    setup([])
    vi.mocked(api.listBookmobileStops).mockRejectedValueOnce(new Error('boom'))
    render(<BookmobileTab />)
    expect(await screen.findByRole('alert')).toHaveTextContent('We could not load the bookmobile stops. Try again.')
    expect(screen.queryByText('No stops yet.')).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Retry' }))
    expect(await screen.findByText('No stops yet.')).toBeInTheDocument()
  })

  it('shows an alert when the bookmobile list fails to load', async () => {
    setup([stop()])
    vi.mocked(api.getBookmobiles).mockRejectedValue(new Error('boom'))
    render(<BookmobileTab />)
    expect(await screen.findByRole('alert')).toHaveTextContent('We could not load the bookmobile stops. Try again.')
  })

  it('shows an alert when a stop visits list fails to load', async () => {
    const user = userEvent.setup()
    setup([stop()])
    vi.mocked(api.listBookmobileStopVisits).mockRejectedValue(new Error('boom'))
    render(<BookmobileTab />)
    await selectVisits(user)
    expect(await screen.findByRole('alert')).toHaveTextContent('We could not load the bookmobile stops. Try again.')
    expect(screen.queryByText('No upcoming visits for this stop.')).not.toBeInTheDocument()
  })

  it('blocks a state that is not two letters without calling the API', async () => {
    const user = userEvent.setup()
    setup([])
    render(<BookmobileTab />)
    await user.click(await screen.findByRole('button', { name: 'Add stop' }))
    await user.type(screen.getByLabelText('Stop name'), 'New Stop')
    await user.type(screen.getByLabelText('State'), 'Utah')
    await user.click(screen.getByRole('button', { name: 'Save stop' }))
    expect(await screen.findByText('Enter the state as a two-letter code, such as OH.')).toBeInTheDocument()
    expect(api.createBookmobileStop).not.toHaveBeenCalled()
  })

  it('names the map and explains the keyboard alternative', async () => {
    const user = userEvent.setup()
    setup([stop({ latitude: null, longitude: null, needs_map_point: true })])
    render(<BookmobileTab />)
    await user.click(await screen.findByRole('button', { name: 'Edit Riverside Senior Center' }))
    expect(screen.getByRole('region', { name: "Map for setting the stop's location" })).toBeInTheDocument()
    expect(screen.getByText(/type the latitude and longitude in the fields above/)).toBeInTheDocument()
  })

  it('rejects latitude without longitude', async () => {
    const user = userEvent.setup()
    setup([stop({ latitude: null, longitude: null, needs_map_point: true })])
    render(<BookmobileTab />)
    await user.click(await screen.findByRole('button', { name: 'Edit Riverside Senior Center' }))
    await user.type(screen.getByLabelText('Latitude'), '40.1')
    await user.click(screen.getByRole('button', { name: 'Save stop' }))
    expect(await screen.findByText('Enter both latitude and longitude, or leave both empty.')).toBeInTheDocument()
    expect(api.updateBookmobileStop).not.toHaveBeenCalled()
  })

  it('test closure-canceled visit shows reason without restore', async () => {
    const user = userEvent.setup()
    setup([stop()], [visit({ closure_reason: 'The library is closed' })])
    render(<BookmobileTab />)
    await selectVisits(user)
    expect(await screen.findByText('Closed: The library is closed')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Restore/ })).not.toBeInTheDocument()
  })

  it('shows both reasons and Restore when staff canceled a closed visit', async () => {
    const user = userEvent.setup()
    setup(
      [stop()],
      [visit({ status: 'cancelled', cancellation_reason: 'Bus in the shop', closure_reason: 'The library is closed' })]
    )
    render(<BookmobileTab />)
    await selectVisits(user)
    expect(await screen.findByText('Canceled: Bus in the shop')).toBeInTheDocument()
    expect(screen.getByText('Closed: The library is closed')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /^Restore visit on / })).toBeInTheDocument()
  })

  it('requires a date and both times before calling the API', async () => {
    const user = userEvent.setup()
    setup([stop()])
    render(<BookmobileTab />)
    await selectVisits(user)
    await user.click(await screen.findByRole('button', { name: 'Add visit' }))
    await user.type(screen.getByLabelText('Start time'), '10:00')
    await user.type(screen.getByLabelText('End time'), '11:00')
    await user.click(screen.getAllByRole('button', { name: 'Add visit' })[1]!)
    expect(await screen.findByText('Enter a date and both times.')).toBeInTheDocument()
    expect(api.addBookmobileVisit).not.toHaveBeenCalled()
  })

  it('requires dates and times for a repeat', async () => {
    const user = userEvent.setup()
    await openRepeat(user)
    const form = screen.getByRole('group', { name: 'Repeat visits' })
    await user.click(within(form).getByRole('button', { name: 'Add repeating visits' }))
    expect(await screen.findByText('Enter a date and both times.')).toBeInTheDocument()
    expect(api.repeatBookmobileVisits).not.toHaveBeenCalled()
  })

  it('shows restore only for a staff-canceled visit', async () => {
    const user = userEvent.setup()
    setup([stop()], [visit({ status: 'cancelled', cancellation_reason: 'Bus in the shop' })])
    render(<BookmobileTab />)
    await selectVisits(user)
    expect(await screen.findByRole('button', { name: /^Restore visit on / })).toBeInTheDocument()
    expect(screen.getByText('Canceled: Bus in the shop')).toBeInTheDocument()
  })

  it('formats visit dates without shifting the day', async () => {
    const user = userEvent.setup()
    setup([stop()], [visit()])
    render(<BookmobileTab />)
    await selectVisits(user)
    expect(await screen.findByText('Tuesday, January 5')).toBeInTheDocument()
  })
})

describe('canManageBookmobile', () => {
  it('test tab shown to staff, hidden from bookmobile role', () => {
    for (const role of ['staff', 'admin', 'super_admin', 'director', 'legal']) {
      expect(canManageBookmobile(role)).toBe(true)
    }
    for (const role of ['bookmobile', 'patron', 'teacher', 'child', 'homebond', 'library_admin', undefined]) {
      expect(canManageBookmobile(role)).toBe(false)
    }
  })
})

describe('apiErrorText', () => {
  it('appends field messages from a validation error body', () => {
    const err = new ApiError('Request validation failed', 422, 'Request validation failed', undefined, {
      error: {
        message: 'Request validation failed',
        details: [{ field: 'body.state', message: 'String should have at most 2 characters' }],
      },
    })
    expect(apiErrorText(err, 'fallback')).toBe(
      'Request validation failed: state: String should have at most 2 characters'
    )
  })

  it('falls back for a plain error without a message', () => {
    expect(apiErrorText(new Error(''), 'fallback')).toBe('fallback')
  })
})
