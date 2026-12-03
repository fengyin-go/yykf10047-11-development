<template>
  <section class="page" :data-module="meta.key">
    <IdentityBar />

    <header class="page-head">
      <div>
        <h2>{{ meta.name }}</h2>
        <p class="page-desc">{{ meta.desc }}</p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="open-create" type="button" @click="openCreate">
          登记{{ meta.entity }}
        </button>
        <button class="btn" data-testid="export" type="button" @click="exportRows">
          导出{{ meta.name }}清单
        </button>
        <button
          v-if="meta.key === 'specimen'"
          class="btn ghost"
          data-testid="open-receipts"
          type="button"
          @click="receiptsOpen = !receiptsOpen"
        >
          领用回执
        </button>
      </div>
    </header>

    <div class="stat-row">
      <article v-for="item in stats" :key="item.label" class="stat-card">
        <span class="stat-label">{{ item.label }}</span>
        <strong class="stat-value">{{ item.value }}</strong>
      </article>
    </div>

    <p class="status-legend">
      <span v-for="item in statusSummary" :key="item.status" class="legend-item">
        {{ item.status }}：{{ item.count }}
      </span>
    </p>

    <form class="filter-bar" @submit.prevent="reload">
      <label v-for="field in filterFields" :key="field" class="filter-item">
        <span>{{ field }}</span>
        <input v-model="filters[field]" :data-testid="`filter-${field}`" :placeholder="`按${field}检索`" />
      </label>
      <button class="btn" data-testid="query" type="submit">查询</button>
      <button class="btn ghost" data-testid="reset" type="button" @click="resetFilters">重置条件</button>
    </form>

    <div class="table-scroll"><table class="data-table">
      <thead>
        <tr>
          <th v-for="column in columns" :key="column">{{ column }}</th>
          <th>当前状态</th>
          <th>可执行动作</th>
        </tr>
      </thead>
      <tbody>
        <tr
          v-for="row in rows"
          :key="String(row.id)"
          :data-testid="`row-${row.id}`"
          :data-status="String(row.status)"
          :data-readonly="row['只读'] ? 'true' : 'false'"
        >
          <td v-for="column in columns" :key="column">{{ row[column] ?? '—' }}</td>
          <td>
            {{ row.status }}
            <span v-if="row['只读']" class="readonly-tag" data-testid="readonly-tag">只读</span>
          </td>
          <td class="row-actions">
            <button
              v-for="action in meta.actions"
              :key="action"
              class="link"
              type="button"
              :data-testid="`action-${row.id}-${action}`"
              :disabled="meta.key === 'sample' && row['只读'] === true && action !== '撤回记录'"
              @click="runAction(action, row)"
            >
              {{ action }}
            </button>
            <button
              v-if="meta.key === 'sample'"
              class="link"
              type="button"
              :data-testid="`custody-${row.id}`"
              @click="openCustody(String(row['样本编号']))"
            >
              保管归属
            </button>
            <button
              v-if="meta.key === 'sample'"
              class="link"
              type="button"
              :data-testid="`ledger-${row.id}`"
              @click="openCustody(String(row['样本编号']), true)"
            >
              交接台账
            </button>
            <button
              v-if="meta.key === 'specimen'"
              class="link"
              type="button"
              :data-testid="`receipts-${row.id}`"
              @click="openReceipts(String(row['来源样本'] || ''))"
            >
              领用回执
            </button>
          </td>
        </tr>
        <tr v-if="!rows.length">
          <td :colspan="columns.length + 2" class="empty-state">
            暂无{{ meta.name }}数据，可先登记{{ meta.entity }}
          </td>
        </tr>
      </tbody>
    </table></div>

    <CustodyPanel
      v-if="custodySampleNo"
      :sample-no="custodySampleNo"
      @close="custodySampleNo = ''"
      @changed="reload"
    />
    <ReceiptsPanel
      v-if="receiptsOpen"
      :sample-no="receiptsSampleNo"
      @close="receiptsOpen = false"
    />

    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>登记{{ meta.entity }}</h3>
        <p v-if="meta.key === 'sample'" class="page-desc">
          登记即由当前保管组 {{ identity.group }} 受理，同时生成保管授权联
          <code>CUST-{样本编号}</code>。
        </p>
        <label v-for="field in createFields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input
            v-model="createValues[field]"
            :data-testid="`create-${field}`"
            :required="meta.fields.slice(0, 3).includes(field)"
          />
        </label>
        <template v-if="meta.key === 'specimen'">
          <p class="page-desc">
            标本制作要凭来源样本当前有效的保管授权联，由现保管组办理。
          </p>
          <label class="create-field">
            <span>保管授权联</span>
            <input v-model="createValues['保管授权联']" data-testid="create-保管授权联" required placeholder="例如 CUST-A-19 或 CUST-A-19-2" />
          </label>
          <button class="btn ghost" type="button" data-testid="fetch-link" @click="fetchCustodyLink">
            按来源样本取当前授权联
          </button>
        </template>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="submit-create" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '确认登记' }}
          </button>
        </div>
      </form>
    </div>

    <div v-if="accepting" class="modal-backdrop" data-testid="accept-modal">
      <form class="modal" @submit.prevent="submitAccept">
        <h3>提交受理 · {{ accepting.row['标本编号'] }}</h3>
        <p class="page-desc">
          受理时按来源样本 {{ accepting.row['来源样本'] }} 的当前有效保管归属核验资格；
          签收后原保管组的授权联会被拒绝，并留下可追溯的拒绝回执。
        </p>
        <label class="create-field">
          <span>保管授权联</span>
          <input v-model="accepting.link" data-testid="accept-link" required />
        </label>
        <p class="page-desc">经办组：{{ identity.group }} · 经办人：{{ identity.operator }}</p>
        <div class="page-actions">
          <button class="btn" type="button" @click="accepting = null">取消</button>
          <button class="btn primary" type="submit" data-testid="submit-accept">
            确认{{ accepting.action }}
          </button>
        </div>
      </form>
    </div>

    <footer class="page-foot">
      <span>共 {{ total }} 条{{ meta.name }}记录</span>
      <span v-if="flashMessage" class="ok-text" data-testid="flash">{{ flashMessage }}</span>
      <span v-if="errorMessage" class="error-text">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  createEntry,
  downloadEntries,
  listEntries,
  loadTransferOptions,
  moduleMeta,
  runAction as applyAction,
} from '@/api/backend-service'
import CustodyPanel from '@/components/CustodyPanel.vue'
import IdentityBar from '@/components/IdentityBar.vue'
import ReceiptsPanel from '@/components/ReceiptsPanel.vue'
import { identity } from '@/data/session'
import type { EntryRow } from '@/data/types'

const props = defineProps<{ moduleKey: string }>()
const meta = moduleMeta(props.moduleKey)
const rows = ref<EntryRow[]>([])
const total = ref(0)
const errorMessage = ref('')
const flashMessage = ref('')
const filters = ref<Record<string, string>>({})
const filterFields = meta.fields.slice(0, 3)
const showCreate = ref(false)
const creating = ref(false)
const createValues = ref<Record<string, string>>({})
const custodySampleNo = ref('')
const receiptsOpen = ref(false)
const receiptsSampleNo = ref('')
const accepting = ref<{ row: EntryRow; action: string; link: string } | null>(null)

const columns = computed(() => {
  if (meta.key === 'sample') return [...meta.fields, '有效保管组']
  if (meta.key === 'specimen') return [...meta.fields, '领用组', '保管授权联', '受理凭证']
  return meta.fields
})
const createFields = computed(() => meta.fields)
const stats = computed(() => [
  { label: meta.metrics[0], value: total.value },
  { label: meta.metrics[1], value: rows.value.filter((row) => row.status === meta.statuses[1]).length },
  {
    label: meta.metrics[2],
    value: rows.value.filter((row) => row.status === (meta.statuses.includes('已确认') ? '已确认' : meta.statuses[meta.statuses.length - 1])).length,
  },
])
const statusSummary = computed(() =>
  meta.statuses.map((status) => ({
    status,
    count: rows.value.filter((row) => String(row.status) === status).length,
  })),
)

function resetFilters() {
  filters.value = {}
  void reload()
}

async function exportRows() {
  errorMessage.value = ''
  try {
    await downloadEntries(meta.key, filters.value)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '导出失败'
  }
}

function openCreate() {
  createValues.value = Object.fromEntries(meta.fields.map((field) => [field, '']))
  if (meta.key === 'specimen') createValues.value['保管授权联'] = ''
  errorMessage.value = ''
  flashMessage.value = ''
  showCreate.value = true
}

async function fetchCustodyLink() {
  const sampleNo = (createValues.value['来源样本'] || '').trim()
  if (!sampleNo) {
    errorMessage.value = '请先填写来源样本'
    return
  }
  try {
    const options = await loadTransferOptions(sampleNo)
    errorMessage.value = ''
    if (!options['保管授权联']) {
      errorMessage.value = options['说明'] || `样本 ${sampleNo} 还没有保管授权联`
      return
    }
    createValues.value['保管授权联'] = options['保管授权联']
    flashMessage.value = `${sampleNo} 当前有效保管组：${options['当前保管组']}`
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '保管归属读取失败'
  }
}

async function submitCreate() {
  creating.value = true
  errorMessage.value = ''
  flashMessage.value = ''
  try {
    if (meta.key === 'specimen' && !createValues.value['保管授权联']?.trim()) {
      throw new Error('标本制作需要保管授权联')
    }
    const result = await createEntry(meta.key, createValues.value)
    if (!result.ok) throw new Error(result.message)
    flashMessage.value = result.message
    showCreate.value = false
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '登记失败'
  } finally {
    creating.value = false
  }
}

function openCustody(sampleNo: string, openLedgerOnly = false) {
  if (!sampleNo) {
    errorMessage.value = '这一行没有样本编号，无法查看保管归属'
    return
  }
  custodySampleNo.value = sampleNo
  receiptsOpen.value = receiptsOpen.value || openLedgerOnly
  if (openLedgerOnly) receiptsSampleNo.value = sampleNo
}

function openReceipts(sampleNo: string) {
  receiptsSampleNo.value = sampleNo
  receiptsOpen.value = true
}

async function runAction(action: string, row: EntryRow) {
  errorMessage.value = ''
  flashMessage.value = ''
  if (meta.key === 'specimen' && action !== '撤回记录') {
    accepting.value = {
      row,
      action,
      link: String(row['保管授权联'] ?? ''),
    }
    return
  }
  try {
    const result = await applyAction(meta.key, Number(row.id), action)
    if (!result.ok) throw new Error(result.message)
    flashMessage.value = result.message
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '操作失败'
  }
}

async function submitAccept() {
  if (!accepting.value) return
  const { row, action, link } = accepting.value
  const sampleNo = String(row['来源样本'] || '')
  try {
    const result = await applyAction(meta.key, Number(row.id), action, {
      values: { 保管授权联: link.trim(), 来源样本: sampleNo },
    })
    accepting.value = null
    if (!result.ok) throw new Error(result.message)
    flashMessage.value = result.message
    await reload()
  } catch (error) {
    accepting.value = null
    errorMessage.value = error instanceof Error ? error.message : '受理失败'
    await reload()
  }
}

let requestNumber = 0
async function reload() {
  const current = ++requestNumber
  errorMessage.value = ''
  try {
    const payload = await listEntries(meta.key, filters.value)
    if (current !== requestNumber) return
    rows.value = payload.items
    total.value = payload.total
  } catch (error) {
    if (current === requestNumber) errorMessage.value = error instanceof Error ? error.message : '业务列表读取失败'
  }
}

onMounted(reload)
</script>
