<template>
  <div class="identity-bar" data-testid="identity-bar">
    <span class="identity-label">当前经办身份</span>
    <label>
      <span>保管组</span>
      <input v-model="group" data-testid="identity-group" @change="apply" />
    </label>
    <label>
      <span>经办人</span>
      <input v-model="operator" data-testid="identity-operator" @change="apply" />
    </label>
    <span class="identity-hint">{{ identity.group }} / {{ identity.operator }}（写操作与台账权限按此身份核验）</span>
  </div>
</template>

<script setup lang="ts">
import { ref } from 'vue'

import { identity, setIdentity } from '@/data/session'

const group = ref(identity.group)
const operator = ref(identity.operator)

function apply() {
  setIdentity(group.value, operator.value)
  group.value = identity.group
  operator.value = identity.operator
}
</script>
