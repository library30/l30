/**
 * SPDX-FileCopyrightText: 2026 Luminary Nerds
 * SPDX-License-Identifier: AGPL-3.0-or-later
 */
import { SETUP_SWITCHES, featureLabel } from '@/lib/setup-features'

export default function FeatureOverrides({ overrides }: { overrides: Record<string, boolean> }) {
  const visible = SETUP_SWITCHES.map(item => item.key as string)
  const keys = Object.keys(overrides)
  const groups = [
    { heading: 'Custom choices', keys: keys.filter(key => visible.includes(key)) },
    { heading: 'Imported settings outside these switches', keys: keys.filter(key => !visible.includes(key)) },
  ]
  return (
    <div aria-live="polite" className="text-sm text-lsc-dark dark:text-lsc-cream">
      {groups.map(group => group.keys.length > 0 && (
        <div key={group.heading} className="my-4">
          <h3 className="font-medium">{group.heading}</h3>
          <ul>{group.keys.map(key => (
            <li key={key}>{featureLabel(key)} · {overrides[key] ? 'On' : 'Off'}</li>
          ))}</ul>
        </div>
      ))}
    </div>
  )
}
