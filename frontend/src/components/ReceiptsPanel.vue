<template>
  <section class="receipts-panel" data-testid="receipts-panel">
    <header class="custody-head">
      <div>
        <h3>领用回执 · {{ sampleNo || '全部来源样本' }}</h3>
        <p class="page-desc">
          回执记录实际受理时的保管组、判断用的保管授权联和经办人；归属切换后迟到的提交会留下「已拒绝」回执。
        </p>
      </div>
      <button class="btn ghost" type="button" @click="emit('close')">收起</button>
    </header>

    <div class="table-scroll">
      <table class="data-table">
        <thead>
          <tr>
            <th>回执号</th>
            <th>标本编号</th>
            <th>来源样本</th>
            <th>领用组</th>
            <th>保管授权联</th>
            <th>经办人</th>
            <th>受理结果</th>
            <th>受理时间</th>
            <th>追溯</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="(item, index) in receipts" :key="`${item['标本编号']}-${index}`" :data-testid="`receipt-${index}`">
            <td><code>{{ item['回执号'] || '—' }}</code></td>
            <td>{{ item['标本编号'] }}</td>
            <td>{{ item['来源样本'] }}</td>
            <td>{{ item['领用组'] || '—' }}</td>
            <td><code>{{ item['保管授权联'] || '—' }}</code></td>
            <td>{{ item['经办人'] || '—' }}</td>
            <td>
              <span :class="item['受理结果'] === '已受理' ? 'ok-text' : 'error-text'">
                {{ item['受理结果'] }}
              </span>
              <span v-if="item['拒绝原因']" class="receipt-reason">{{ item['拒绝原因'] }}</span>
            </td>
            <td>{{ item['受理时间'] }}</td>
            <td>{{ item['可追溯'] ? `可追溯（${item['领用组']}）` : '仅核验记录' }}</td>
          </tr>
          <tr v-if="!receipts.length">
            <td colspan="9" class="empty-state">还没有领用回执</td>
          </tr>
        </tbody>
      </table>
    </div>
    <p v-if="errorMessage" class="error-text">{{ errorMessage }}</p>
  </section>
</template>

<script setup lang="ts">
import { ref, watch } from 'vue'

import { listReceipts } from '@/api/backend-service'
import type { ReceiptRow } from '@/data/types'

const props = defineProps<{ sampleNo: string }>()
const emit = defineEmits<{ (event: 'close'): void }>()

const receipts = ref<ReceiptRow[]>([])
const errorMessage = ref('')

async function reload() {
  errorMessage.value = ''
  try {
    receipts.value = await listReceipts(props.sampleNo)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '领用回执读取失败'
  }
}

watch(() => props.sampleNo, reload, { immediate: true })
</script>
