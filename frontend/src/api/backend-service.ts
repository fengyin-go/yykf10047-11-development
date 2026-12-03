import { identityBody, identityQuery, request } from './client'
import { moduleMeta } from '@/data/modules'
import type {
  ActionResult,
  CustodyLedger,
  EntryRow,
  OverviewResult,
  PageResult,
  ReceiptRow,
} from '@/data/types'

export { moduleMeta }

export async function listEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<PageResult> {
  const query = new URLSearchParams(filters)
  identityQuery(query)
  query.set('size', '200')
  const items: EntryRow[] = []
  for (let page = 1; ; page++) {
    query.set('page', String(page))
    const response = await request(`/api/${key}?${query}`)
    if (!response.ok) throw new Error('业务数据读取失败')
    const result: PageResult = await response.json()
    items.push(...result.items)
    if (!result.items.length || items.length >= result.total) {
      return { ...result, items, total: items.length }
    }
  }
}

export async function createEntry(
  key: string,
  values: Record<string, string>,
  extra: Record<string, unknown> = {},
): Promise<ActionResult> {
  const response = await request(`/api/${key}`, {
    method: 'POST',
    body: JSON.stringify({ values, ...identityBody(extra) }),
  })
  return await response.json()
}

export async function runAction(
  key: string,
  id: number,
  action: string,
  extra: Record<string, unknown> = {},
): Promise<ActionResult> {
  const response = await request(`/api/${key}/${id}/actions`, {
    method: 'POST',
    body: JSON.stringify({ action, ...identityBody(extra) }),
  })
  return await response.json()
}

export async function downloadEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<void> {
  const query = identityQuery(new URLSearchParams(filters)).toString()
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

// ---- 标本领用回执 ------------------------------------------------------

export async function listReceipts(
  sampleNo = '',
  specimenNo = '',
): Promise<ReceiptRow[]> {
  const query = identityQuery(new URLSearchParams())
  if (sampleNo) query.set('样本编号', sampleNo)
  if (specimenNo) query.set('标本编号', specimenNo)
  const response = await request(`/api/specimen/receipts?${query}`)
  if (!response.ok) throw new Error('领用回执读取失败')
  const payload = await response.json()
  return payload.items as ReceiptRow[]
}

export async function markSpecimenKind(
  id: number,
  values: Record<string, unknown>,
): Promise<void> {
  const response = await request(`/api/specimen/${id}/mark`, {
    method: 'POST',
    body: JSON.stringify({ values, ...identityBody() }),
  })
  if (!response.ok) throw new Error('标本追溯信息写入失败')
}

// ---- 样本保管交接 ------------------------------------------------------

export async function loadCustody(
  sampleNo: string,
  opts: { history?: boolean } = {},
): Promise<CustodyLedger> {
  const query = identityQuery(new URLSearchParams())
  query.set('样本编号', sampleNo)
  if (opts.history) query.set('history', 'true')
  const response = await request(`/api/sample/custody?${query}`)
  if (!response.ok) throw new Error('样本交接台账读取失败')
  return await response.json()
}

export type TransferOptions = {
  '样本编号': string
  '当前保管组': string | null
  '保管授权联': string | null
  '可发起交接': boolean
  '说明': string
  '交接参与组': string[]
  '待签收交接': Record<string, unknown> | null
  '权限': {
    '可办理': boolean
    '只读': boolean
    '可发起交接': boolean
    '可签收': boolean
    '可取消移交': boolean
    '可查看': boolean
  }
}

export async function loadTransferOptions(sampleNo: string): Promise<TransferOptions> {
  const query = identityQuery(new URLSearchParams())
  const response = await request(
    `/api/sample/${encodeURIComponent(sampleNo)}/custody/options?${query}`)
  if (!response.ok) throw new Error('保管归属读取失败')
  return await response.json()
}

export async function startTransfer(
  sampleNo: string,
  toGroup: string,
  remark = '',
  idempotencyKey?: string,
): Promise<ActionResult> {
  const response = await request(
    `/api/sample/${encodeURIComponent(sampleNo)}/custody/transfers`, {
      method: 'POST',
      body: JSON.stringify(identityBody({
        接收组: toGroup, 备注: remark, 幂等键: idempotencyKey,
      })),
    })
  return await response.json()
}

export async function receiveTransfer(
  transactionId: number,
  checkedSpecimen: boolean,
  remark = '',
): Promise<ActionResult> {
  const response = await request(`/api/sample/custody/${transactionId}/receive`, {
    method: 'POST',
    body: JSON.stringify(identityBody({ 核查标本: checkedSpecimen, 备注: remark })),
  })
  return await response.json()
}

export async function cancelTransfer(
  transactionId: number,
  remark = '',
): Promise<ActionResult> {
  const response = await request(`/api/sample/custody/${transactionId}/cancel`, {
    method: 'POST',
    body: JSON.stringify(identityBody({ 备注: remark })),
  })
  return await response.json()
}

export async function loadOverview(): Promise<OverviewResult> {
  const response = await request('/api/overview')
  if (!response.ok) throw new Error('运营概览读取失败')
  return await response.json()
}
