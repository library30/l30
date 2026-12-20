// SPDX-License-Identifier: AGPL-3.0-or-later
// Run in the distribution image's build stage, before Vite emits compressed copies.
import { readFileSync, writeFileSync } from 'node:fs'

const url = new URL(process.env.L30_PUBLIC_URL)
if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password ||
    url.pathname !== '/' || url.search || url.hash) {
  throw new Error('FRONTEND_URL must be an HTTP(S) origin without a path or credentials')
}
const name = process.env.L30_LIBRARY_NAME?.trim() || 'Library'
const description = 'Search the catalog, reserve a room, check your holds, find events.'
const escaped = name.replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;')
  .replaceAll('"', '&quot;').replaceAll("'", '&#x27;')

function update(file, transform) {
  const source = readFileSync(file, 'utf8').replaceAll('https://l30.org', url.origin)
  writeFileSync(file, transform(source))
}

for (const file of ['robots.txt', 'sitemap.xml', 'sitemap-pages.xml']) {
  update('public/' + file, source => source)
}
update('public/.well-known/security.txt', source =>
  source.replace(/^Contact: .*$/m, 'Contact: ' + url.origin + '/security'))
update('public/manifest.json', source =>
  JSON.stringify({ ...JSON.parse(source), name, short_name: name }, null, 2))

update('index.html', source => source
  .replace(/<script defer src="\/script.js"[^>]*><\/script>/, '')
  .replace(/<meta (?:property="og:image"|name="twitter:image")[^>]*>/g, '')
  .replace('library, L30, community library', 'library, community library')
  .replaceAll('L30 Library', () => escaped)
  .replaceAll('L30 Board Meetings', 'Board Meetings')
  .replaceAll('L30. A complete library system. Free, open-source, yours.', () => escaped)
  .replaceAll('Tour a full working demo library. The community is fictional. The software is real.', description)
  .replaceAll('content="L30"', () => `content="${escaped}"`)
  .replace('<title>Library</title>', () => `<title>${escaped}</title>`)
  .replace(/<script type="application\/ld\+json">([\s\S]*?)<\/script>/, (_, data) => {
    const schema = JSON.parse(data)
    for (const entry of schema['@graph']) {
      entry.name = name
      if (entry.description) entry.description = description
    }
    return '<script type="application/ld+json">' + JSON.stringify(schema).replaceAll('<', '\\u003c') + '</script>'
  })
)
