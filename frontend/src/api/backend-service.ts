import { request } from './client'
import { moduleMeta } from '@/data/modules'
import type {
  ActionResult,
  BatchReviewResult,
  EntryRow,
  MeterBatch,
  OverviewResult,
  PageResult,
} from '@/data/types'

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

export async function fetchEntry(key: string, id: number): Promise<EntryRow> {
  const response = await request(`/api/${key}/${id}`)
  if (!response.ok) throw new Error('单据详情读取失败')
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

/** 批量审核抄表：多选待审核抄表一次提交，返回逐笔回执 */
export async function batchReviewMeterReadings(
  batchId: string,
  entryIds: number[],
): Promise<BatchReviewResult> {
  const response = await request('/api/meter_reading/batch-review', {
    method: 'POST',
    body: JSON.stringify({ batch_id: batchId, entry_ids: entryIds }),
  })
  return await response.json()
}

/** 查询批次回执：抄表详情页与能耗分析据此核对受理依据 */
export async function fetchMeterBatch(batchId: string): Promise<MeterBatch> {
  const response = await request(`/api/meter_reading/batches/${encodeURIComponent(batchId)}`)
  if (!response.ok) throw new Error('批次回执读取失败')
  return await response.json()
}

/** 抄表详情页改值续办：沿原批项修正读数后重新审核 */
export async function correctMeterReading(
  id: number,
  values: Record<string, string>,
  batchId?: string,
): Promise<ActionResult> {
  const response = await request(`/api/meter_reading/${id}/correct`, {
    method: 'POST',
    body: JSON.stringify({ values, batch_id: batchId ?? null }),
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
