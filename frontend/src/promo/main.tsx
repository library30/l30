/**
 * SPDX-FileCopyrightText: 2026 Luminary Nerds
 * SPDX-License-Identifier: AGPL-3.0-or-later
 */
// Dev-only entry (promo.html) that plays the board-demo scenes as a
// presenter-free reel for screen recording. See scripts/record-promo.mjs.
import ReactDOM from 'react-dom/client'
import '../index.css'
import '@fontsource/cormorant-garamond/500.css'
import '@fontsource/cormorant-garamond/600.css'
import '@fontsource/cormorant-garamond/700.css'
import { BrandingProvider } from '@/contexts/BrandingContext'
import { UnifiedAccessibilityProvider } from '@/features/accessibility'
import { I18nProvider } from '@/i18n/I18nContext'
import { loadLanguage } from '@/i18n/translations'
import { PromoReel } from './PromoReel'

const params = new URLSearchParams(window.location.search)
const theme = params.get('theme') === 'light' ? 'light' : 'dark'
// The accessibility provider owns the theme class; seed its saved setting.
localStorage.setItem('accessibility-settings', JSON.stringify({ theme }))
document.documentElement.classList.toggle('dark', theme === 'dark')

void loadLanguage('en').finally(() => {
  ReactDOM.createRoot(document.getElementById('root')!).render(
    <BrandingProvider>
      <I18nProvider>
        <UnifiedAccessibilityProvider>
          <PromoReel />
        </UnifiedAccessibilityProvider>
      </I18nProvider>
    </BrandingProvider>,
  )
})
