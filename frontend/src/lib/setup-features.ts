/**
 * SPDX-FileCopyrightText: 2026 Luminary Nerds
 * SPDX-License-Identifier: AGPL-3.0-or-later
 */
import { presets } from './setup-presets.json'

interface FeatureItem {
  key: keyof typeof presets.full
  label: string
}

interface FeatureGroup {
  label: string
  features: FeatureItem[]
}

export const FEATURE_GROUPS: FeatureGroup[] = [
  {
    label: 'Core',
    features: [
      { key: 'events_enabled', label: 'Events' },
      { key: 'meeting_rooms_enabled', label: 'Meeting Rooms' },
      { key: 'printing_enabled', label: 'Printing & Scanning' },
      { key: 'sip2_rfid_enabled', label: 'Self-Checkout (SIP2)' },
    ],
  },
  {
    label: 'Programs',
    features: [
      { key: 'reading_programs_enabled', label: 'Reading Programs' },
      { key: 'reading_programs_booklist_enabled', label: 'Reading Programs: Booklist' },
      { key: 'reading_programs_paper_log_enabled', label: 'Reading Programs: Paper Log' },
      { key: 'book_clubs_enabled', label: 'Book Clubs' },
      { key: 'book_club_history_enabled', label: 'Book Club Discussion Archive' },
      { key: 'storytime_enabled', label: 'Storytime' },
      { key: 'learning_platform_enabled', label: 'Learning Platform' },
      { key: 'for_teachers_enabled', label: 'For Teachers Portal' },
    ],
  },
  {
    label: 'Digital',
    features: [
      { key: 'digital_access_enabled', label: 'Digital Resources' },
      { key: 'free_ebooks_enabled', label: 'Free Ebooks' },
      { key: 'ai_tools_enabled', label: 'AI Tools' },
      { key: 'streaming_enabled', label: 'Streaming' },
    ],
  },
  {
    label: 'Community',
    features: [
      { key: 'makerspace_enabled', label: 'Makerspace' },
      { key: 'genealogy_enabled', label: 'Genealogy' },
      { key: 'legal_services_enabled', label: 'Legal Services' },
      { key: 'volunteers_enabled', label: 'Volunteers' },
      { key: 'home_delivery_enabled', label: 'Home Delivery' },
    ],
  },
  {
    label: 'Staff Tools',
    features: [
      { key: 'staff_scheduling_enabled', label: 'Staff Scheduling' },
      { key: 'training_modules_enabled', label: 'Training' },
      { key: 'collection_management_enabled', label: 'Collection Management' },
      { key: 'board_features_enabled', label: 'Board Features' },
    ],
  },
]

export const SETUP_SWITCHES = FEATURE_GROUPS.flatMap(group => group.features)

export function activeFeaturesFor(
  preset: keyof typeof presets,
  overrides: Record<string, boolean>,
): Record<string, boolean> {
  return { ...presets[preset], ...overrides }
}

export function featureLabel(key: string): string {
  return SETUP_SWITCHES.find(item => item.key === key)?.label ??
    key.replace(/_enabled$/, '').replace(/_/g, ' ').replace(/^./, c => c.toUpperCase())
}

export function confirmFeatures(
  preset: keyof typeof presets,
  overrides: Record<string, boolean>,
  saved: Record<string, unknown> | null | undefined,
): void {
  const expected = activeFeaturesFor(preset, overrides)
  const keys = new Set([...SETUP_SWITCHES.map(item => item.key), ...Object.keys(overrides)])
  const differences: string[] = []
  for (const key of keys) {
    const value = saved?.[key]
    if (value === expected[key]) continue
    const actual = typeof value === 'boolean' ? (value ? 'on' : 'off') : 'unconfirmed'
    differences.push(`${featureLabel(key)} (reviewed ${expected[key] ? 'on' : 'off'}, saved value ${actual})`)
  }
  if (differences.length) {
    throw new Error(`Settings were saved, but confirmation failed for ${differences.join(', ')}. Review your choices before trying again.`)
  }
}
