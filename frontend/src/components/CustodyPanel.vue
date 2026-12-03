<template>
  <section v-if="visible" class="custody-panel" data-testid="custody-panel">
    <header class="custody-head">
      <div>
        <h3>保管归属 · {{ sampleNo }}</h3>
        <p class="page-desc">
          当前有效保管组：<strong data-testid="custody-current">{{ options?.['当前保管组'] || '未登记' }}</strong>
          <span v-if="options?.['保管授权联']">
            · 保管授权联 <code data-testid="custody-link">{{ options['保管授权联'] }}</code>
          </span>
        </p>
        <p v-if="options?.['说明']" class="custody-hint">{{ options['说明'] }}</p>
      </div>
      <div class="page-actions">
        <button class="btn" type="button" :disabled="!options?.['可发起交接']" data-testid="open-transfer" @click="openTransfer">
          发起保管交接
        </button>
        <button class="btn ghost" type="button" @click="emit('close')">收起</button>
      </div>
    </header>

    <form v-if="transferTo" class="custody-transfer" @submit.prevent="submitTransfer">
      <label>
        <span>接收组</span>
        <input v-model="transferTo.接收组" data-testid="transfer-to" placeholder="例如 乙组" />
      </label>
      <label>
        <span>备注</span>
        <input v-model="transferTo.备注" />
      </label>
      <button class="btn primary" type="submit" data-testid="submit-transfer">发起移交</button>
      <button class="btn ghost" type="button" @click="transferTo = null">取消</button>
    </form>

    <div class="table-scroll">
      <table class="data-table">
        <thead>
          <tr>
            <th>动作</th>
            <th>保管组</th>
            <th>原保管组</th>
            <th>经办人</th>
            <th>授权联</th>
            <th>状态</th>
            <th>时间</th>
            <th>可执行操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="item in ledger.items" :key="item.id" :data-testid="`custody-row-${item.id}`">
            <td>{{ item['动作'] }}</td>
            <td>{{ item['保管组'] }}</td>
            <td>{{ item['原保管组'] || '—' }}</td>
            <td>{{ item['经办人'] }}</td>
            <td><code>{{ item['授权联'] || '—' }}</code></td>
            <td>{{ item.status }}</td>
            <td>{{ item['签收时间'] || item['发起时间'] || item['accept_time'] || '—' }}</td>
            <td class="row-actions">
              <span v-if="item.status === '待签收' && canReceive(item)" class="receipt-hint">待核查实际标本后签收</span>
              <button
                v-if="item.status === '待签收' && canReceive(item)"
                class="link"
                type="button"
                :data-testid="`receive-${item.id}`"
                @click="receive(item)"
              >
                核查标本并签收
              </button>
              <button
                v-if="item.status === '待签收'
                  && item['原保管组'] === (options?.['待签收交接'] as Record<string, unknown> | null)?.['原保管组']
                  && (options?.['权限']['可取消移交'] ?? false)"
                class="link"
                type="button"
                :data-testid="`cancel-${item.id}`"
                @click="cancel(item)"
              >
                取消移交
              </button>
              <span v-if="item['只读']" class="readonly-tag">只读</span>
            </td>
          </tr>
          <tr v-if="!ledger.items.length">
            <td colspan="8" class="empty-state">还没有保管交接记录</td>
          </tr>
        </tbody>
      </table>
    </div>

    <p v-if="feedback" :class="feedback.ok ? 'ok-text' : 'error-text'" data-testid="custody-feedback">
      {{ feedback.message }}
    </p>
    <p v-if="errorMessage" class="error-text">{{ errorMessage }}</p>
  </section>
</template>

<script setup lang="ts">
import { ref, watch } from 'vue'

import {
  cancelTransfer,
  loadCustody,
  loadTransferOptions,
  receiveTransfer,
  startTransfer,
  type TransferOptions,
} from '@/api/backend-service'
import type { CustodyLedger, CustodyRow } from '@/data/types'

const props = defineProps<{ sampleNo: string }>()
const emit = defineEmits<{ (event: 'close'): void; (event: 'changed'): void }>()

const visible = ref(Boolean(props.sampleNo))
const options = ref<TransferOptions | null>(null)
const ledger = ref<CustodyLedger>({
  items: [], total: 0, page: 1, size: 50, '样本编号': null, '当前保管组': null, '保管授权联': null,
})
const transferTo = ref<{ 接收组: string; 备注: string } | null>(null)
const feedback = ref<{ ok: boolean; message: string } | null>(null)
const errorMessage = ref('')

async function reload() {
  if (!props.sampleNo) return
  errorMessage.value = ''
  try {
    const [nextOptions, nextLedger] = await Promise.all([
      loadTransferOptions(props.sampleNo),
      loadCustody(props.sampleNo, { history: true }),
    ])
    options.value = nextOptions
    ledger.value = nextLedger
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '保管归属读取失败'
  }
}

watch(() => props.sampleNo, () => {
  visible.value = Boolean(props.sampleNo)
  void reload()
}, { immediate: true })

function openTransfer() {
  transferTo.value = { 接收组: '', 备注: '' }
}

function canReceive(item: CustodyRow): boolean {
  // 但书：以样本当前的待签收记录为准，台账里所有待签收行都指向同一笔。
  return (options.value?.['权限']['可签收'] ?? false) && item['保管组'] === options.value?.['待签收交接']?.['保管组']
}

async function submitTransfer() {
  if (!transferTo.value) return
  const to = transferTo.value['接收组'].trim()
  if (!to) {
    feedback.value = { ok: false, message: '请填写接收组' }
    return
  }
  const result = await startTransfer(props.sampleNo, to, transferTo.value['备注'])
  feedback.value = { ok: result.ok, message: result.message }
  if (result.ok) transferTo.value = null
  await reload()
  emit('changed')
}

async function receive(item: CustodyRow) {
  const result = await receiveTransfer(item.id, true)
  feedback.value = { ok: result.ok, message: result.message }
  await reload()
  emit('changed')
}

async function cancel(item: CustodyRow) {
  const result = await cancelTransfer(item.id)
  feedback.value = { ok: result.ok, message: result.message }
  await reload()
  emit('changed')
}
</script>
