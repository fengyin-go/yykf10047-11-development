/** 工作台的记录、分页结果与操作回执。 */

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
  hold?: { action: string; source: string; match_field: string; source_status: string; message: string } | null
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
  receipt?: LedgerReceipt | null
}

export type LedgerReceipt = Record<string, unknown>

export type CustodyRow = {
  id: number
  '样本编号': string
  '保管组': string
  '原保管组': string
  '经办人': string
  '动作': string
  '授权联': string
  '备注': string
  status: string
  '有效保管组'?: string
  '只读'?: boolean
  '可办理'?: boolean
  '可查看'?: boolean
  '发起时间'?: string
  '签收时间'?: string
  '生效时间'?: string
  [field: string]: unknown
}

export type CustodyLedger = {
  items: CustodyRow[]
  total: number
  page: number
  size: number
  '样本编号': string | null
  '当前保管组': string | null
  '保管授权联': string | null
}

export type ReceiptRow = {
  '回执号': string
  '标本编号': string
  '来源样本': string
  '领用组': string
  '实际保管组'?: string
  '保管授权联': string
  '经办人': string
  '受理结果': string
  '受理时间': string
  '拒绝原因'?: string
  '可追溯'?: boolean
  [field: string]: unknown
}

export type OverviewResult = {
  cards: { label: string; value: number }[]
  modules: { name: string; created: number; pending: number; abnormal: number }[]
}
