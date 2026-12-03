/** 统一请求封装：拼后端地址、抛网络错误、给页脚留一句可读的说明。

经办身份用查询参数或请求体传递。浏览器的 HTTP 头只允许 Latin-1 字节，
中文组名放进头会在 fetch 里直接抛错，所以这里不依赖自定义请求头。
*/
import { identity } from '@/data/session'

const API_BASE = import.meta.env.VITE_API_BASE ?? ''

export function identityQuery(query: URLSearchParams): URLSearchParams {
  query.set('保管组', identity.group)
  query.set('经办人', identity.operator)
  return query
}

export function identityBody(extra: Record<string, unknown> = {}): Record<string, unknown> {
  return { ...extra, 保管组: identity.group, 经办人: identity.operator }
}

export function request(path: string, init?: RequestInit): Promise<Response> {
  const url = path.startsWith('http') ? path : `${API_BASE}${path}`
  return fetch(url, {
    headers: { 'Content-Type': 'application/json' },
    ...init,
  }).catch((error: unknown) => {
    const detail = error instanceof Error ? error.message : '请求未送达'
    throw new Error(`接口请求失败：${detail}`)
  })
}

export async function fetchJson<T>(path: string): Promise<T> {
  const response = await request(path)
  if (!response.ok) {
    throw new Error(`接口返回 ${response.status}，数据未更新`)
  }
  return (await response.json()) as T
}
