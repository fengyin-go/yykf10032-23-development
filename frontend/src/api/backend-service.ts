import { request } from './client'
import { moduleMeta } from '@/data/modules'
import type { ActionResult, EntryRow, EvidenceRecord, OverviewResult, PageResult } from '@/data/types'

export { moduleMeta }

export async function listEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<PageResult> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}?${query}`)
  if (!response.ok) throw new Error('业务数据读取失败')
  return await response.json()
}

export async function createEntry(
  key: string,
  values: Record<string, string>,
): Promise<ActionResult> {
  const response = await request(`/api/${key}`, {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
  return await response.json()
}

export async function runAction(
  key: string,
  id: number,
  action: string,
): Promise<ActionResult> {
  const response = await request(`/api/${key}/${id}/actions`, {
    method: 'POST',
    body: JSON.stringify({ action }),
  })
  return await response.json()
}

export async function downloadEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<void> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}/export?${query}`)
  if (!response.ok) throw new Error('业务数据导出失败')
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `${key}.csv`
  document.body.appendChild(anchor)
  anchor.click()
  document.body.removeChild(anchor)
  URL.revokeObjectURL(url)
}

export async function loadOverview(): Promise<OverviewResult> {
  const response = await request('/api/overview')
  if (!response.ok) throw new Error('运营概览读取失败')
  return await response.json()
}

// ======== 现场资料证据保全 ========

/** 班组提交/补发巡检现场资料，后端按任务+设备幂等保全并返回证据回执。 */
export async function submitSiteEvidence(
  values: Record<string, string>,
): Promise<ActionResult> {
  const response = await request('/api/evidence/check-result/submit', {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
  return await response.json()
}

/** 按任务提交编号找回原证据（后端重启后同样可查）。 */
export async function fetchEvidenceBySubmissionNo(
  submissionNo: string,
): Promise<EvidenceRecord> {
  const response = await request(`/api/evidence/submission/${encodeURIComponent(submissionNo)}`)
  if (!response.ok) throw new Error('任务提交编号没有对应保全证据')
  return await response.json()
}

/** 列出全部证据回执，供审核时逐条核验。 */
export async function listEvidence(): Promise<EvidenceRecord[]> {
  const response = await request('/api/evidence')
  if (!response.ok) throw new Error('证据回执读取失败')
  return await response.json()
}
