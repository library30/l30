#!/usr/bin/env node
/**
 * SPDX-FileCopyrightText: 2026 Luminary Nerds
 * SPDX-License-Identifier: AGPL-3.0-or-later
 *
 * Records the board-demo promo reel (promo.html) to an MP4.
 *
 *   node scripts/record-promo.mjs [--out promo.mp4] [--theme dark|light]
 *
 * Starts a Vite dev server, plays src/promo/PromoReel.tsx in headless
 * Chromium, captures frames over the DevTools screencast, and encodes a
 * 1920x1080 30fps H.264 file with ffmpeg (must be on PATH). The API is
 * stubbed, so no backend is needed.
 */
import { spawn, execFileSync } from 'node:child_process'
import { mkdtempSync, writeFileSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { chromium } from 'playwright'

const args = Object.fromEntries(
  process.argv.slice(2).join(' ').split('--').filter(Boolean).map((a) => a.trim().split(/\s+/)),
)
const out = path.resolve(args.out ?? 'promo.mp4')
const theme = args.theme ?? 'dark'
const port = 5199
const url = `http://localhost:${port}/promo.html?theme=${theme}`

const vite = spawn('npx', ['vite', '--port', String(port), '--strictPort'], {
  stdio: ['ignore', 'pipe', 'inherit'],
  detached: true, // own process group, so the whole npx/vite tree can be stopped
})
await new Promise((resolve, reject) => {
  vite.stdout.on('data', (d) => { if (String(d).includes('Local:')) resolve() })
  vite.on('exit', (c) => reject(new Error(`vite exited ${c}`)))
})

const frames = mkdtempSync(path.join(tmpdir(), 'promo-'))
let browser
try {
  // Set CHROMIUM_PATH if Playwright's bundled browser isn't installed.
  browser = await chromium.launch(
    process.env.CHROMIUM_PATH ? { executablePath: process.env.CHROMIUM_PATH } : {},
  )
  // 1024x576 CSS px at 1.875x -> 1920x1080 frames; the small layout keeps text large.
  const page = await browser.newPage({ viewport: { width: 1024, height: 576 }, deviceScaleFactor: 1.875 })
  await page.route('**/api/**', (route) => {
    const p = new URL(route.request().url()).pathname
    if (p.endsWith('/branding')) {
      return route.fulfill({ json: { product_name: 'L30', library_name: 'L30 Library' } })
    }
    if (p.endsWith('/branding/setup-status')) {
      return route.fulfill({ json: { setup_complete: true, has_admin: true } })
    }
    return route.fulfill({ status: 404, json: { detail: 'stubbed' } })
  })

  // Warm the dev server's module graph so the first frames aren't a cold load.
  await page.goto(url, { waitUntil: 'networkidle' })

  const cdp = await page.context().newCDPSession(page)
  const shots = []
  cdp.on('Page.screencastFrame', ({ data, metadata, sessionId }) => {
    const file = path.join(frames, `f${String(shots.length).padStart(5, '0')}.jpg`)
    writeFileSync(file, Buffer.from(data, 'base64'))
    shots.push({ file, t: metadata.timestamp })
    void cdp.send('Page.screencastFrameAck', { sessionId }).catch(() => {})
  })
  await cdp.send('Page.startScreencast', { format: 'jpeg', quality: 92, maxWidth: 1920, maxHeight: 1080 })
  await page.reload({ waitUntil: 'networkidle' })
  await page.waitForFunction(() => document.body.dataset.promoState === 'done', null, { timeout: 180_000 })
  await cdp.send('Page.stopScreencast')

  // Frames arrive only on paint; hold each until the next one.
  const list = shots.map((s, i) => {
    const next = shots[i + 1]?.t ?? s.t + 0.5
    return `file '${s.file}'\nduration ${Math.max(next - s.t, 0.001).toFixed(4)}`
  })
  list.push(`file '${shots.at(-1).file}'`)
  writeFileSync(path.join(frames, 'list.txt'), list.join('\n'))
  execFileSync('ffmpeg', [
    '-y', '-v', 'error', '-f', 'concat', '-safe', '0', '-i', path.join(frames, 'list.txt'),
    '-vf', 'scale=1920:1080:flags=lanczos,fps=30,format=yuv420p',
    '-c:v', 'libx264', '-preset', 'slow', '-crf', '18', '-movflags', '+faststart', out,
  ], { stdio: 'inherit' })
  console.log(`${shots.length} frames -> ${out}`)
} finally {
  await browser?.close()
  process.kill(-vite.pid)
  rmSync(frames, { recursive: true, force: true })
}
