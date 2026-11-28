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
}

/** 批量审核抄表的逐笔回执 */
export type ReviewReceipt = {
  entry_id: number
  仪表编号: string
  result: 'accepted' | 'rejected' | 'duplicate'
  message: string
  用量: number | null
  依据: Record<string, string | number> | null
  异常标记: string
  时间: string
}

export type BatchReviewResult = {
  ok: boolean
  message: string
  batch_id: string
  receipts: ReviewReceipt[]
}

export type MeterBatch = {
  batch_id: string
  module: string
  action: string
  created_at: string
  receipts: ReviewReceipt[]
}

export type OverviewResult = {
  cards: { label: string; value: number }[]
  modules: { name: string; created: number; pending: number; abnormal: number }[]
}
