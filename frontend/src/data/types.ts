/** 纯前端数据层的公共类型：与全栈版后端返回的结构保持一致，换回后端时页面不用改。 */

export type EntryRow = {
  id: number
  status: string
  pending: boolean
  abnormal: boolean
  [field: string]: string | number | boolean
}

export type ModuleMeta = {
  key: string
  name: string
  entity: string
  desc: string
  fields: string[]
  statuses: string[]
  actions: string[]
  actionTargets: Record<string, string>
  metrics: string[]
}

export type PageResult = {
  items: EntryRow[]
  total: number
  page: number
  size: number
}

export type ActionResult = {
  ok: boolean
  message: string
  entry?: EntryRow | null
  evidence?: EvidenceRecord | null
}

export type EvidenceRecord = {
  idempotency_key: string
  submission_no: string
  receipt_no: string
  snapshot_hash: string
  evidence_complete: boolean
  submit_count: number
  review_status: string
  first_submitted_at: string
  last_resubmitted_at: string
  check_result_id: number | null
  site_values: Record<string, string>
}

export type OverviewResult = {
  cards: { label: string; value: number }[]
  modules: { name: string; created: number; pending: number; abnormal: number }[]
}
