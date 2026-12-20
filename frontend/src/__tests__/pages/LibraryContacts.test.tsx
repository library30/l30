// SPDX-License-Identifier: AGPL-3.0-or-later
import { render } from '@testing-library/react'
import { I18nProvider } from '@/i18n'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'
import AccessibilityPage from '@/pages/AccessibilityPage'
import SecurityPage from '@/pages/SecurityPage'
import YouthTeenMentorsPage from '@/pages/YouthTeenMentorsPage'

vi.mock('@/contexts/BrandingContext', () => ({
  useBranding: () => ({library_name: 'Cedar Library', contact_email: 'desk@cedar.example'}),
  useBrandingContext: () => ({ branding: {library_name: 'Cedar Library', address_line2: ''} }),
}))
vi.mock('@/pages/youth/YouthSubNav', () => ({default: () => null}))

describe('independent library contact routes', () => {
  for (const Page of [AccessibilityPage, SecurityPage, YouthTeenMentorsPage]) {
    it(`${Page.name} contacts the local library`, () => {
      const {container} = render(<I18nProvider><MemoryRouter><Page /></MemoryRouter></I18nProvider>)
      const links = container.querySelectorAll('a[href^="mailto:"]')
      expect(links.length).toBeGreaterThan(0)
      for (const link of links) expect(link.getAttribute('href')?.split('?')[0]).toBe('mailto:desk@cedar.example')
      expect(container.textContent).not.toContain('l30.org')
    })
  }
})
