/**
 * SPDX-FileCopyrightText: 2026 Luminary Nerds
 * SPDX-License-Identifier: AGPL-3.0-or-later
 */
// Strategic planning types shared by the strategic API modules.

// ==================== Shared Types ====================

export type GoalStatus = 'not_started' | 'on_track' | 'at_risk' | 'delayed' | 'completed'
export type PlanStatus = 'draft' | 'active' | 'archived'
export type MilestoneType = 'achievement' | 'event' | 'celebration' | 'recognition'

// ==================== Template Types ====================

export interface TemplateMetric {
  name: string
  unit?: string
  target_placeholder?: string
}

export interface GoalTemplate {
  id: number
  name: string
  description?: string
  category?: string
  suggested_timeline_months?: number
  default_metrics: TemplateMetric[]
  is_system_template: boolean
}

export interface TemplateCreateData {
  name: string
  description?: string
  category?: string
  suggested_timeline_months?: number
  default_metrics?: TemplateMetric[]
  is_system_template?: boolean
}

export interface TemplateUpdateData {
  name?: string
  description?: string
  category?: string
  suggested_timeline_months?: number
  default_metrics?: TemplateMetric[]
  is_system_template?: boolean
}

export interface SeedTemplatesResult {
  message: string
  total_templates: number
  created: number
  skipped: number
}

// ==================== Plan Types ====================

export interface StrategicPlanGoalRef {
  id: number
  title: string
}

export interface StrategicPlan {
  id: number
  title: string
  description?: string
  period_start: string
  period_end: string
  mission?: string
  vision?: string
  values: string[]
  status: PlanStatus
  last_reviewed?: string
  next_review?: string
  created_at: string
  goals: StrategicPlanGoalRef[]
}

export interface PlanSummary {
  id: number
  title: string
  status: PlanStatus
  period_start: string
  period_end: string
  goal_count: number
  overall_progress: number
}

export interface PaginatedPlanSummary {
  items: PlanSummary[]
  total: number
  page: number
  per_page: number
  total_pages: number
}

export interface PlanCreateData {
  title: string
  description?: string
  period_start: string
  period_end: string
  mission?: string
  vision?: string
  values?: string[]
  status?: PlanStatus
}

export interface PlanUpdateData {
  title?: string
  description?: string
  period_start?: string
  period_end?: string
  mission?: string
  vision?: string
  values?: string[]
  status?: PlanStatus
  next_review?: string
}

// ==================== Goal Types ====================

export interface GoalMetric {
  name: string
  current: number
  target: number
  unit?: string
}

export interface GoalUpdate {
  date: string
  progress: number
  note?: string
  updated_by?: string
}

export interface StrategicGoal {
  id: number
  plan_id: number
  title: string
  description?: string
  public_description?: string
  category?: string
  department?: string
  target_date?: string
  progress: number
  status: GoalStatus
  metrics: GoalMetric[]
  owner?: string
  priority: number
  is_public: boolean
  staff_can_update: boolean
  completed_date?: string
  updates: GoalUpdate[]
  created_at: string
}

export interface PaginatedGoalResponse {
  items: StrategicGoal[]
  total: number
  page: number
  per_page: number
  total_pages: number
}

export interface GoalCreateData {
  title: string
  description?: string
  public_description?: string
  category?: string
  department?: string
  target_date?: string
  progress?: number
  status?: GoalStatus
  metrics?: GoalMetric[]
  owner?: string
  priority?: number
  is_public?: boolean
  staff_can_update?: boolean
}


export interface ProgressUpdateData {
  progress: number
  note?: string
  status?: GoalStatus
}

export interface ReorderGoalsData {
  goal_ids: number[]
}

// ==================== Milestone Types ====================

export interface StrategicMilestone {
  id: number
  plan_id: number
  title: string
  description?: string
  achieved_date?: string
  celebration_text?: string
  impact_story?: string
  photo_url?: string
  is_public: boolean
  is_featured: boolean
  display_order: number
  milestone_type: MilestoneType
  goal_id?: number
  created_at: string
}

export interface PaginatedMilestoneResponse {
  items: StrategicMilestone[]
  total: number
  page: number
  per_page: number
  total_pages: number
}

export interface MilestoneCreateData {
  title: string
  description?: string
  achieved_date?: string
  celebration_text?: string
  impact_story?: string
  photo_url?: string
  is_public?: boolean
  is_featured?: boolean
  display_order?: number
  milestone_type?: MilestoneType
  goal_id?: number
}

export interface MilestoneUpdateData {
  title?: string
  description?: string
  achieved_date?: string
  celebration_text?: string
  impact_story?: string
  photo_url?: string
  is_public?: boolean
  is_featured?: boolean
  display_order?: number
  milestone_type?: MilestoneType
  goal_id?: number
}

// ==================== Dashboard & Analytics Types ====================

export interface GoalStatusBreakdown {
  not_started: number
  on_track: number
  at_risk: number
  delayed: number
  completed: number
}

export interface DepartmentBreakdown {
  department: string
  count: number
  progress: number
}

export interface CategoryBreakdown {
  category: string
  count: number
  progress: number
}

export interface RecentProgressUpdate {
  goal_id: number
  goal_title: string
  progress: number
  note?: string
  updated_at: string
  updated_by?: string
}

export interface UpcomingDeadline {
  goal_id: number
  title: string
  target_date: string
  progress: number
  status: GoalStatus
  days_remaining: number
}

export interface AtRiskGoal {
  id: number
  title: string
  status: GoalStatus
  progress: number
  target_date?: string
  reason: string
}

export interface DashboardResponse {
  has_active_plan: boolean
  plan?: {
    id: number
    title: string
    period: string
    mission?: string
    vision?: string
    values: string[]
  }
  progress?: {
    overall: number
    total_goals: number
    completed: number
    on_track: number
    at_risk: number
    delayed: number
    not_started: number
  }
  by_category?: Record<string, { count: number; progress: number }>
  next_review?: string
}

export interface AnalyticsResponse {
  overall_progress: number
  goals_by_status: GoalStatusBreakdown
  goals_by_department: DepartmentBreakdown[]
  goals_by_category: CategoryBreakdown[]
  recent_progress_updates: RecentProgressUpdate[]
  upcoming_deadlines: UpcomingDeadline[]
  at_risk_goals: AtRiskGoal[]
  total_goals: number
  plan_period?: string
}

// ==================== Board Report Types ====================

export interface BoardReportGoal {
  id: number
  title: string
  description?: string
  category?: string
  department?: string
  progress: number
  status: GoalStatus
  target_date?: string
  owner?: string
  recent_updates: GoalUpdate[]
}

export interface BoardReportMilestone {
  id: number
  title: string
  description?: string
  achieved_date?: string
  celebration_text?: string
  milestone_type: MilestoneType
}

export interface BoardReportResponse {
  generated_at: string
  plan_id: number
  plan_title: string
  plan_period: string
  mission?: string
  vision?: string
  overall_progress: number
  status_summary: GoalStatusBreakdown
  goals_by_category: Record<string, { count: number; progress: number }>
  goals: BoardReportGoal[]
  milestones: BoardReportMilestone[]
  key_achievements: string[]
  areas_of_concern: string[]
}

// ==================== Public / Our Story Types ====================

export interface TimelineEvent {
  year: number
  title: string
  description?: string
  image_url?: string
}

export interface PublicGoalProgress {
  id: number
  title: string
  description?: string
  category?: string
  progress: number
  status: GoalStatus
}

export interface PublicMilestone {
  id: number
  title: string
  celebration_text?: string
  impact_story?: string
  photo_url?: string
  achieved_date?: string
  milestone_type: MilestoneType
}

export interface OurStoryResponse {
  has_plan: boolean
  library_name: string
  mission?: string
  vision?: string
  values: string[]
  story_intro?: string
  hero_image_url?: string
  history_timeline: TimelineEvent[]
  goals: PublicGoalProgress[]
  milestones: PublicMilestone[]
  plan_period?: string
}

// ==================== Import/Export Types ====================

export interface ImportPlanData {
  title: string
  description?: string
  period_start: string
  period_end: string
  mission?: string
  vision?: string
  values?: string[]
  story_intro?: string
  hero_image_url?: string
  history_timeline?: TimelineEvent[]
  goals?: GoalCreateData[]
  milestones?: MilestoneCreateData[]
}

export interface ImportPlanResult {
  message: string
  plan_id: number
  goals_imported: number
  milestones_imported: number
}

export interface ExportedPlan {
  title: string
  description?: string
  period_start: string
  period_end: string
  mission?: string
  vision?: string
  values: string[]
  story_intro?: string
  hero_image_url?: string
  history_timeline: TimelineEvent[]
  goals: GoalCreateData[]
  milestones: MilestoneCreateData[]
}

// ==================== Staff Goals View Types ====================

export interface StaffGoalView {
  id: number
  title: string
  description?: string
  category?: string
  department?: string
  progress: number
  status: GoalStatus
  can_update: boolean
  target_date?: string
  metrics: GoalMetric[]
}

export interface StaffGoalsResponse {
  has_plan: boolean
  plan_title?: string
  mission?: string
  goals: StaffGoalView[]
}

// ==================== Comment Types ====================

export interface CommentUserInfo {
  id: number
  email: string
  name?: string
}

export interface Comment {
  id: number
  goal_id: number
  user_id: number
  content: string
  parent_id?: number
  created_at: string
  updated_at?: string
  user?: CommentUserInfo
  replies: Comment[]
}

export interface CommentCreateData {
  content: string
  parent_id?: number
}

export interface CommentUpdateData {
  content: string
}

// ==================== Notification Types ====================

export type NotificationType = 'goal_update' | 'milestone_achieved' | 'deadline_approaching' | 'comment_reply' | 'general'

export interface Notification {
  id: number
  user_id: number
  notification_type: NotificationType
  title: string
  message?: string
  link?: string
  related_goal_id?: number
  related_milestone_id?: number
  is_read: boolean
  created_at: string
}

export interface UnreadCountResponse {
  unread_count: number
}

export interface MarkAllReadResponse {
  message: string
  count: number
}

// ==================== Attachment Types ====================

export interface Attachment {
  id: number
  goal_id?: number
  milestone_id?: number
  filename: string
  file_url: string
  file_type?: string
  file_size?: number
  uploaded_by_id?: number
  created_at: string
}
