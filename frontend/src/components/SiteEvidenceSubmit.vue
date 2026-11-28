<template>
  <div class="modal-backdrop" data-testid="evidence-submit-modal" @click.self="$emit('close')">
    <form class="modal" @submit.prevent="submit">
      <h3>巡检现场资料保全提交</h3>
      <p class="modal-tip">
        资料按「关联任务 + 巡检设备」幂等保全：掉线重发只会找回原任务提交编号与证据回执，
        不会重复生成待审核资料。压力读数与渗漏描述须同笔提交。
      </p>
      <label v-for="field in siteFields" :key="field" class="create-field">
        <span>
          {{ field }}
          <em v-if="requiredFields.includes(field)" class="required-mark">*</em>
        </span>
        <input
          v-model="form[field]"
          :data-testid="`evidence-${field}`"
          :placeholder="fieldPlaceholder(field)"
        />
      </label>
      <p v-if="hint" class="modal-tip" data-testid="evidence-hint">{{ hint }}</p>
      <div class="page-actions">
        <button class="btn" type="button" @click="$emit('close')">取消</button>
        <button class="btn primary" data-testid="evidence-submit" type="submit" :disabled="submitting">
          {{ submitting ? '提交中…' : '保全提交' }}
        </button>
      </div>
    </form>
  </div>
</template>

<script setup lang="ts">
import { reactive, ref } from 'vue'

import { submitSiteEvidence } from '@/api/backend-service'
import type { ActionResult } from '@/data/types'

const emit = defineEmits<{
  (e: 'close'): void
  (e: 'submitted', result: ActionResult): void
}>()

const siteFields = [
  '关联任务', '巡检设备', '巡检项目', '检查结果', '压力读数',
  '渗漏描述', '检查时间', '检查人员', '现场照片', '备注说明',
]
const requiredFields = ['关联任务', '巡检设备', '压力读数']

const form = reactive<Record<string, string>>(
  Object.fromEntries(siteFields.map((field) => [field, ''])),
)
const submitting = ref(false)
const hint = ref('')

function fieldPlaceholder(field: string): string {
  if (field === '压力读数') return '例如 2.1（MPa）'
  if (field === '渗漏描述') return '例如 密封圈处渗漏；无渗漏填「无」'
  return `请填写${field}`
}

async function submit() {
  submitting.value = true
  hint.value = ''
  try {
    const result = await submitSiteEvidence({ ...form })
    if (!result.ok) {
      hint.value = result.message
      return
    }
    emit('submitted', result)
  } catch (error) {
    hint.value = error instanceof Error ? error.message : '保全提交失败'
  } finally {
    submitting.value = false
  }
}
</script>
