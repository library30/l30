/**
 * SPDX-FileCopyrightText: 2026 Luminary Nerds
 * SPDX-License-Identifier: AGPL-3.0-or-later
 */
import { useState, useCallback, useMemo } from 'react'
import { ChevronDown, ChevronUp } from 'lucide-react'
import { FEATURE_GROUPS, activeFeaturesFor } from '@/lib/setup-features'
import FeatureOverrides from './FeatureOverrides'
import PageContainer from '@/components/layout/PageContainer'

interface SetupConfig {
  library_name: string
  library_short_name: string
  contact_email: string
  phone: string
  address_line1: string
  address_line2: string
  admin_first_name: string
  admin_last_name: string
  admin_email: string
  admin_password: string
  feature_preset: 'barebones' | 'small_library' | 'full'
  feature_overrides: Record<string, boolean>
  primary_color: string
  accent_color: string
  hero_title: string
  hero_subtitle: string
  tagline: string
}

interface Props {
  config: SetupConfig
  onChange: (config: SetupConfig) => void
  onBack: () => void
  onNext: () => void
  embedded?: boolean
}

export default function SetupStepFeatures({ config, onChange, onBack, onNext, embedded }: Props): React.ReactElement {
  const [customizeOpen, setCustomizeOpen] = useState(false)

  const activeFeatures = useMemo(
    () => activeFeaturesFor(config.feature_preset, config.feature_overrides),
    [config.feature_preset, config.feature_overrides],
  )

  const isCustom = Object.keys(config.feature_overrides).length > 0

  const selectPreset = useCallback(
    (preset: 'barebones' | 'small_library' | 'full') => {
      if (isCustom && !window.confirm('Choosing a preset will clear all custom choices, including imported settings. Continue?')) return
      onChange({ ...config, feature_preset: preset, feature_overrides: {} })
    },
    [config, onChange, isCustom],
  )

  const toggleFeature = useCallback(
    (key: string) => {
      const presetValue = activeFeaturesFor(config.feature_preset, {})[key]
      const currentValue = config.feature_overrides[key] ?? presetValue

      const newOverrides = { ...config.feature_overrides }
      const newValue = !currentValue

      if (newValue === presetValue) {
        delete newOverrides[key]
      } else {
        newOverrides[key] = newValue
      }

      onChange({ ...config, feature_overrides: newOverrides })
    },
    [config, onChange],
  )

  const isFeatureOn = useCallback(
    (key: string): boolean => {
      return activeFeatures[key] ?? false
    },
    [activeFeatures],
  )

  const presetCards: { id: 'barebones' | 'small_library' | 'full'; title: string; desc: string; star?: boolean }[] = [
    { id: 'barebones', title: 'Barebones', desc: 'Front desk and notifications. Events start off.' },
    { id: 'small_library', title: 'Small library', desc: 'Adds events and collection management. Meeting rooms start off.', star: true },
    { id: 'full', title: 'Everything', desc: 'Every feature turned on.' },
  ]

  return (
    <PageContainer width="form" className="py-8">
      {!embedded && (
        <>
          <h1 className="text-2xl font-serif font-bold text-lsc-dark dark:text-lsc-cream mb-2">
            What does your library offer?
          </h1>
          <p className="text-lg text-earth-600 dark:text-earth-400 mb-8">
            Don&apos;t worry, you can change any of these later.
          </p>
        </>
      )}

      {/* Preset cards */}
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-4 mb-6">
        {presetCards.map((p) => {
          const selected = config.feature_preset === p.id
          return (
            <button
              key={p.id}
              type="button"
              aria-pressed={selected}
              onClick={() => selectPreset(p.id)}
              className={`relative p-5 rounded-xl border-2 text-left transition-all ${
                selected
                  ? 'border-lsc-rose bg-lsc-rose/5 dark:bg-lsc-rose/10'
                  : 'border-lsc-border dark:border-earth-700 hover:border-lsc-border dark:hover:border-earth-600'
              }`}
            >
              {p.star && (
                <span className="absolute top-2 right-2 text-xs font-medium text-earth-800 dark:text-earth-100">
                  Recommended
                </span>
              )}
              <h3 className="font-serif font-bold text-lsc-dark dark:text-lsc-cream mb-1">{p.title}</h3>
              <p className="text-sm text-earth-600 dark:text-earth-400">{p.desc}</p>
            </button>
          )
        })}
      </div>

      <FeatureOverrides overrides={config.feature_overrides} />

      {/* Customize accordion */}
      <div className="bg-lsc-white dark:bg-earth-800 rounded-xl shadow-sm mb-8">
        <button
          type="button"
          aria-expanded={customizeOpen}
          onClick={() => setCustomizeOpen(!customizeOpen)}
          className="w-full flex items-center justify-between px-6 py-4 text-left"
        >
          <span className="font-medium text-lsc-dark dark:text-lsc-cream">Customize</span>
          {customizeOpen ? (
            <ChevronUp aria-hidden="true" className="w-5 h-5 text-earth-600" />
          ) : (
            <ChevronDown aria-hidden="true" className="w-5 h-5 text-earth-600" />
          )}
        </button>

        {customizeOpen && (
          <div className="px-6 pb-6 space-y-6">
            {FEATURE_GROUPS.map((group) => (
              <div key={group.label}>
                <h3 className="text-xs font-semibold uppercase tracking-wider text-earth-600 dark:text-earth-400 mb-3">
                  {group.label}
                </h3>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  {group.features.map((feature) => (
                    <label
                      key={feature.key}
                      className="flex items-center gap-3 cursor-pointer select-none"
                    >
                      <button
                        type="button"
                        role="switch"
                        aria-label={feature.label}
                        aria-checked={isFeatureOn(feature.key)}
                        onClick={() => toggleFeature(feature.key)}
                        className={`relative w-10 h-6 rounded-full transition-colors flex-shrink-0 ${
                          isFeatureOn(feature.key)
                            ? 'bg-lsc-rose'
                            : 'bg-earth-300 dark:bg-earth-600'
                        }`}
                      >
                        <span
                          className={`absolute top-0.5 left-0.5 w-5 h-5 bg-lsc-white rounded-full shadow transition-transform ${
                            isFeatureOn(feature.key) ? 'translate-x-4' : 'translate-x-0'
                          }`}
                        />
                      </button>
                      <span className="text-sm text-earth-800 dark:text-earth-200">
                        {feature.label}
                      </span>
                    </label>
                  ))}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {!embedded && (
        <div className="flex justify-between">
          <button
            type="button"
            onClick={onBack}
            className="px-6 py-3 rounded-xl font-medium text-lsc-dark/70 dark:text-lsc-cream/70 border border-lsc-border dark:border-earth-600 hover:bg-earth-50 dark:hover:bg-earth-800 transition-colors"
          >
            Back
          </button>
          <button
            type="button"
            onClick={onNext}
            className="px-6 py-3 rounded-xl font-medium text-white bg-lsc-rose hover:bg-lsc-rose/90 transition-colors"
          >
            Next
          </button>
        </div>
      )}
    </PageContainer>
  )
}
