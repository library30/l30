// SPDX-License-Identifier: AGPL-3.0-or-later
// Only the upstream service operates these role mailboxes. A fork may use
// a different mail domain or a shared desk, so never invent an address.
export function libraryContact(
  contact: string | undefined,
  role: 'accessibility' | 'board' | 'library' | 'security',
  hostname = window.location.hostname,
): string {
  if (hostname === 'l30.org' || hostname === 'www.l30.org') return `${role}@l30.org`
  const email = contact?.trim() ?? ''
  return /^[^\s@?#%]+@[^\s@?#%]+$/.test(email) ? email : ''
}
