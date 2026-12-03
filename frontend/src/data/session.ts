import { computed, reactive } from 'vue'

const GROUP_KEY = 'workbench-group'
const OPERATOR_KEY = 'workbench-operator'

function read(key: string, fallback: string): string {
  try {
    return localStorage.getItem(key) || fallback
  } catch {
    return fallback
  }
}

export const identity = reactive({
  group: read(GROUP_KEY, '甲组'),
  operator: read(OPERATOR_KEY, '张工'),
})

/** 切换保管组/经办人；写操作和台账查看权限立即按新身份生效。 */
export function setIdentity(group?: string, operator?: string): void {
  if (group && group.trim()) identity.group = group.trim()
  if (operator && operator.trim()) identity.operator = operator.trim()
  try {
    localStorage.setItem(GROUP_KEY, identity.group)
    localStorage.setItem(OPERATOR_KEY, identity.operator)
  } catch {
    /* 隐私模式下写不进去也不影响本次会话 */
  }
}

export const identityLabel = computed(() => `${identity.group} / ${identity.operator}`)
