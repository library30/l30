/**
 * SPDX-FileCopyrightText: 2026 Luminary Nerds
 * SPDX-License-Identifier: AGPL-3.0-or-later
 */
import { createElement } from 'react'
import { Bus } from 'lucide-react'
import type {
  PartnerStatus,
  BulkCheckoutStatus,
  DepositStatus,
  OutreachNotificationTemplate,
  NotificationType,
  NotificationChannel,
} from '../../../api/staff-outreach-api'

export type { PartnerStatus, BulkCheckoutStatus, DepositStatus, OutreachNotificationTemplate, NotificationType, NotificationChannel }

export type TabId = "overview" | "partners" | "visits" | "checkouts" | "deposits" | "cards" | "templates" | "reports" | "bookmobile"

/** Roles the backend's require_staff accepts; the bookmobile patron type is refused there. */
const BOOKMOBILE_STAFF_ROLES = ["staff", "admin", "super_admin", "director", "legal"]

export function canManageBookmobile(role: string | undefined): boolean {
  return role !== undefined && BOOKMOBILE_STAFF_ROLES.includes(role)
}

/** The "bookmobile" tab entry for staff roles, nothing for anyone else. */
export function bookmobileTabEntries(
  user: { role: string } | null,
  label: string,
): { id: TabId; label: string; icon: React.ReactNode }[] {
  return canManageBookmobile(user?.role)
    ? [{ id: "bookmobile", label, icon: createElement(Bus, { className: "w-4 h-4" }) }]
    : []
}

export type BulkActionType = "partner_status" | "cancel_visits" | "extend_due" | "forfeit_deposits"

export interface TemplateFormState {
  name: string
  notification_type: NotificationType
  channel: NotificationChannel
  subject: string
  body: string
  is_active: boolean
  is_default: boolean
}

export const FIELD_CLASS =
  "w-full px-3 py-2 bg-lsc-white dark:bg-earth-700 border border-lsc-border dark:border-earth-700 rounded-lg text-lsc-dark dark:text-lsc-cream"
