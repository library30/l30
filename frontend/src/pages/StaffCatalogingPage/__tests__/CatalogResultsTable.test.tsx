// SPDX-License-Identifier: AGPL-3.0-or-later
import { render, screen } from '@testing-library/react'
import { expect, it, vi } from 'vitest'
import type { CatalogSearchResult } from '../../../api/catalog-api'
import CatalogResultsTable from '../CatalogResultsTable'

it('shows the catalog item ID that Inventory needs to add a copy', () => {
  const results = { items: [{ id: 481, title: 'Field Notes', barcode: 'BK-13', status: 'available', item_type: 'book' }], pages: 1, total: 1 } as CatalogSearchResult
  render(<CatalogResultsTable searchResults={results} currentPage={1} isSearching={false}
    selectedCount={0} isSelected={() => false} toggleSelection={vi.fn()} setSelectedIds={vi.fn()}
    onEdit={vi.fn()} onDelete={vi.fn()} onPageChange={vi.fn()} />)
  expect(screen.getByText('Catalog item ID 481')).toBeVisible()
})
