/**
 * SPDX-FileCopyrightText: 2026 Luminary Nerds
 * SPDX-License-Identifier: AGPL-3.0-or-later
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'

const { fetchApi } = vi.hoisted(() => ({ fetchApi: vi.fn() }))

vi.mock('@/lib/api-client', () => ({ fetchApi }))

import {
  addBookmobileVisit,
  cancelBookmobileVisit,
  clearFutureBookmobileVisits,
  createBookmobileStop,
  deleteBookmobileStop,
  deleteBookmobileVisit,
  getBookmobileSchedule,
  getBookmobiles,
  listBookmobileStops,
  listBookmobileStopVisits,
  moveBookmobileVisit,
  repeatBookmobileVisits,
  restoreBookmobileVisit,
  updateBookmobileStop,
} from '../bookmobile-api'

describe('bookmobile-api', () => {
  beforeEach(() => {
    fetchApi.mockReset()
  })

  it('getBookmobiles unwraps the bookmobiles array', async () => {
    const list = [{ id: 1 }]
    fetchApi.mockResolvedValue({ bookmobiles: list })
    await expect(getBookmobiles()).resolves.toBe(list)
    expect(fetchApi).toHaveBeenCalledWith('/bookmobile')
  })

  it('getBookmobileSchedule passes start and end as params', async () => {
    fetchApi.mockResolvedValue({ visits: [] })
    await getBookmobileSchedule('2027-01-01', '2027-01-28')
    expect(fetchApi).toHaveBeenCalledWith('/bookmobile/schedule', {
      params: { start: '2027-01-01', end: '2027-01-28' },
    })
  })

  it('getBookmobileSchedule with no range sends undefined params', async () => {
    fetchApi.mockResolvedValue({ visits: [] })
    await getBookmobileSchedule()
    expect(fetchApi).toHaveBeenCalledWith('/bookmobile/schedule', {
      params: { start: undefined, end: undefined },
    })
  })

  it('listBookmobileStops', async () => {
    fetchApi.mockResolvedValue([])
    await listBookmobileStops()
    expect(fetchApi).toHaveBeenCalledWith('/bookmobile/stops')
  })

  it('createBookmobileStop POSTs the body', async () => {
    const data = { name: 'Main St' } as never
    await createBookmobileStop(data)
    expect(fetchApi).toHaveBeenCalledWith('/bookmobile/stops', { method: 'POST', body: data })
  })

  it('updateBookmobileStop PATCHes the stop', async () => {
    const data = { name: 'New' } as never
    await updateBookmobileStop(3, data)
    expect(fetchApi).toHaveBeenCalledWith('/bookmobile/stops/3', { method: 'PATCH', body: data })
  })

  it('deleteBookmobileStop DELETEs and resolves void on 204 null', async () => {
    fetchApi.mockResolvedValue(null)
    await expect(deleteBookmobileStop(3)).resolves.toBeUndefined()
    expect(fetchApi).toHaveBeenCalledWith('/bookmobile/stops/3', { method: 'DELETE' })
  })

  it('listBookmobileStopVisits sends from_date param', async () => {
    fetchApi.mockResolvedValue([])
    await listBookmobileStopVisits(3, '2027-02-01')
    expect(fetchApi).toHaveBeenCalledWith('/bookmobile/stops/3/visits', {
      params: { from_date: '2027-02-01' },
    })
  })

  it('addBookmobileVisit POSTs to the stop visits path', async () => {
    const data = { visit_date: '2027-02-01' } as never
    await addBookmobileVisit(3, data)
    expect(fetchApi).toHaveBeenCalledWith('/bookmobile/stops/3/visits', {
      method: 'POST',
      body: data,
    })
  })

  it('repeatBookmobileVisits POSTs to the repeat path', async () => {
    const data = { first_date: '2027-02-01' } as never
    await repeatBookmobileVisits(3, data)
    expect(fetchApi).toHaveBeenCalledWith('/bookmobile/stops/3/visits/repeat', {
      method: 'POST',
      body: data,
    })
  })

  it('clearFutureBookmobileVisits DELETEs with from_date', async () => {
    fetchApi.mockResolvedValue({ deleted: 4 })
    await expect(clearFutureBookmobileVisits(3, '2027-02-01')).resolves.toEqual({ deleted: 4 })
    expect(fetchApi).toHaveBeenCalledWith('/bookmobile/stops/3/visits', {
      method: 'DELETE',
      params: { from_date: '2027-02-01' },
    })
  })

  it('moveBookmobileVisit PATCHes the visit', async () => {
    const data = { visit_date: '2027-02-08' } as never
    await moveBookmobileVisit(7, data)
    expect(fetchApi).toHaveBeenCalledWith('/bookmobile/visits/7', { method: 'PATCH', body: data })
  })

  it('deleteBookmobileVisit DELETEs and resolves void', async () => {
    fetchApi.mockResolvedValue(null)
    await expect(deleteBookmobileVisit(7)).resolves.toBeUndefined()
    expect(fetchApi).toHaveBeenCalledWith('/bookmobile/visits/7', { method: 'DELETE' })
  })

  it('cancelBookmobileVisit POSTs the reason', async () => {
    await cancelBookmobileVisit(7, 'Flat tire')
    expect(fetchApi).toHaveBeenCalledWith('/bookmobile/visits/7/cancel', {
      method: 'POST',
      body: { reason: 'Flat tire' },
    })
  })

  it('restoreBookmobileVisit POSTs to restore', async () => {
    await restoreBookmobileVisit(7)
    expect(fetchApi).toHaveBeenCalledWith('/bookmobile/visits/7/restore', { method: 'POST' })
  })
})
