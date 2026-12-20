/**
 * SPDX-FileCopyrightText: 2026 Luminary Nerds
 * SPDX-License-Identifier: AGPL-3.0-or-later
 */
import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { SCENES } from '@/components/board-demo/board-demo-data'
import { CheckoutScene } from '@/components/board-demo/CheckoutScene'
import { HoldsScene } from '@/components/board-demo/HoldsScene'
import { DashboardScene } from '@/components/board-demo/DashboardScene'
import { CommunityValueScene } from '@/components/board-demo/CommunityValueScene'
import { CatalogSearchScene } from '@/components/board-demo/CatalogSearchScene'
import { AccessibilityScene } from '@/components/board-demo/AccessibilityScene'
import { SecurityScene } from '@/components/board-demo/SecurityScene'
import { WowScene } from '@/components/board-demo/WowScene'

type Step =
  | { kind: 'card'; title: string; subtitle: string; seconds: number }
  | { kind: 'scene'; index: number; Component: React.FC; seconds: number; caption: string }

// Seconds per beat. Scene beats are sized to let each scene's own
// animation (checkout timeline, hold steps, search typing) finish.
const STEPS: Step[] = [
  { kind: 'card', title: 'L30', subtitle: 'The open-source library system for every community', seconds: 4 },
  { kind: 'scene', index: 1, Component: CheckoutScene, seconds: 9, caption: 'Check out three books in four seconds' },
  { kind: 'scene', index: 2, Component: HoldsScene, seconds: 7, caption: 'Holds placed, queued and texted to patrons automatically' },
  { kind: 'scene', index: 3, Component: DashboardScene, seconds: 7, caption: 'See your whole collection at a glance' },
  { kind: 'scene', index: 4, Component: CommunityValueScene, seconds: 7, caption: 'Show your community what the library is worth' },
  { kind: 'scene', index: 5, Component: CatalogSearchScene, seconds: 7, caption: 'Search the way patrons actually ask' },
  { kind: 'scene', index: 6, Component: AccessibilityScene, seconds: 6, caption: 'Built for every patron, every ability' },
  { kind: 'scene', index: 7, Component: SecurityScene, seconds: 6, caption: 'Reading history stays private by default' },
  { kind: 'scene', index: 8, Component: WowScene, seconds: 9, caption: 'Free, open source and made for libraries' },
  { kind: 'card', title: 'Try the live demo', subtitle: 'demo.l30.org', seconds: 5 },
]

export const TOTAL_SECONDS = STEPS.reduce((n, s) => n + s.seconds, 0)

/**
 * Keeps tall scenes readable: shrinks them at most to MIN_SCALE, then
 * pans down through whatever still overflows over the beat.
 */
const MIN_SCALE = 0.8
function FitToFrame({ seconds, children }: { seconds: number; children: React.ReactNode }) {
  const outer = useRef<HTMLDivElement>(null)
  const inner = useRef<HTMLDivElement>(null)
  const [fit, setFit] = useState({ scale: 1, pan: 0 })
  const [panning, setPanning] = useState(false)
  useLayoutEffect(() => {
    const measure = () => {
      if (!outer.current || !inner.current) return
      const avail = outer.current.clientHeight
      const need = inner.current.scrollHeight
      const scale = Math.max(Math.min(avail / need, 1), MIN_SCALE)
      setFit({ scale, pan: Math.max(need * scale - avail, 0) })
    }
    measure()
    const ro = new ResizeObserver(measure)
    if (inner.current) ro.observe(inner.current)
    return () => ro.disconnect()
  }, [])
  useEffect(() => {
    const t = setTimeout(() => setPanning(true), 1500)
    return () => clearTimeout(t)
  }, [])
  const panMs = Math.max(seconds * 1000 - 2500, 1000)
  return (
    <div ref={outer} className="flex-1 min-h-0 overflow-hidden">
      <div
        ref={inner}
        style={{
          transform: `translateY(${panning ? -fit.pan : 0}px) scale(${fit.scale})`,
          transformOrigin: 'top center',
          transition: `transform ${panMs}ms ease-in-out`,
        }}
      >
        {children}
      </div>
    </div>
  )
}

function TitleCard({ title, subtitle }: { title: string; subtitle: string }) {
  return (
    <div className="h-full flex flex-col items-center justify-center gap-6 animate-[promo-fade_700ms_ease-out]">
      <img src="/logo.svg" alt="" className="h-24 w-auto" />
      <h1 className="font-serif text-7xl font-bold text-lsc-dark dark:text-lsc-cream">{title}</h1>
      <p className="text-2xl text-lsc-dark/70 dark:text-lsc-cream/70">{subtitle}</p>
    </div>
  )
}

function SceneBeat({ index, Component, seconds, caption }: { index: number; Component: React.FC; seconds: number; caption: string }) {
  const scene = SCENES[index]!
  return (
    <div className="h-full flex flex-col px-10 py-6 gap-4 animate-[promo-fade_600ms_ease-out]">
      <div className={`rounded-xl bg-gradient-to-r ${scene.bgGradient} px-6 py-3 flex items-center gap-5 shrink-0`}>
        <div className="p-3 rounded-xl bg-lsc-white/80 dark:bg-earth-800/80 shadow-sm">
          <scene.icon className={`w-7 h-7 ${scene.color}`} />
        </div>
        <div>
          <h1 className="text-3xl font-serif font-bold text-lsc-dark dark:text-lsc-cream">{scene.title}</h1>
          <p className="text-lg text-lsc-dark/70 dark:text-lsc-cream/70">{scene.subtitle}</p>
        </div>
      </div>
      <FitToFrame seconds={seconds}>
        <div className="promo-scene max-w-6xl mx-auto">
          <Component />
        </div>
      </FitToFrame>
      <p className="shrink-0 text-center text-3xl font-semibold text-lsc-dark dark:text-lsc-cream animate-[promo-fade_800ms_ease-out_400ms_both]">
        {caption}
      </p>
    </div>
  )
}

export function PromoReel() {
  const [step, setStep] = useState(-1)

  // Wait for fonts, then start; the recorder watches data-promo-state.
  useEffect(() => {
    void document.fonts.ready.then(() => setStep(0))
  }, [])

  useEffect(() => {
    if (step < 0) return
    document.body.dataset.promoState = step >= STEPS.length ? 'done' : 'playing'
    if (step >= STEPS.length) return
    const t = setTimeout(() => setStep((s) => s + 1), STEPS[step]!.seconds * 1000)
    return () => clearTimeout(t)
  }, [step])

  const current = STEPS[Math.min(Math.max(step, 0), STEPS.length - 1)]!
  return (
    <div className="w-screen h-screen overflow-hidden bg-lsc-cream dark:bg-earth-900">
      <style>{`@keyframes promo-fade { from { opacity: 0; transform: translateY(12px) } to { opacity: 1; transform: none } }
        .promo-scene button[aria-label$='demo animation'] { visibility: hidden }`}</style>
      {step >= 0 && (
        current.kind === 'card'
          ? <TitleCard key={step} title={current.title} subtitle={current.subtitle} />
          : <SceneBeat key={step} index={current.index} Component={current.Component} seconds={current.seconds} caption={current.caption} />
      )}
    </div>
  )
}
