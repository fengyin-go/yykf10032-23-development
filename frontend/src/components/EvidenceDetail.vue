<template>
  <div class="modal-backdrop" data-testid="evidence-detail-modal" @click.self="$emit('close')">
    <div class="modal">
      <h3>证据回执详情</h3>
      <p v-if="loading" class="modal-tip">正在按任务提交编号找回保全证据…</p>
      <p v-else-if="loadError" class="error-text" data-testid="evidence-detail-error">{{ loadError }}</p>
      <template v-else-if="evidence">
        <dl class="evidence-detail">
          <dt>任务提交编号</dt><dd data-testid="detail-submission-no">{{ evidence.submission_no }}</dd>
          <dt>证据回执</dt><dd>{{ evidence.receipt_no }}</dd>
          <dt>保全指纹</dt><dd class="hash-cell">{{ evidence.snapshot_hash }}</dd>
          <dt>资料完整性</dt>
          <dd>
            <span :class="evidence.evidence_complete ? 'tag ok' : 'tag warn'" data-testid="detail-complete">
              {{ evidence.evidence_complete ? '完整（压力与渗漏同笔）' : '不完整，暂不能签认' }}
            </span>
          </dd>
          <dt>提交次数</dt><dd>{{ evidence.submit_count }}（含掉线重发）</dd>
          <dt>首次提交</dt><dd>{{ evidence.first_submitted_at }}</dd>
          <dt>最近补发</dt><dd>{{ evidence.last_resubmitted_at }}</dd>
          <dt>审核处置</dt><dd>{{ evidence.review_status }}</dd>
        </dl>
        <h4>保全的现场资料（同一笔快照）</h4>
        <table class="data-table evidence-site-table">
          <tbody>
            <tr v-for="field in siteFields" :key="field">
              <th>{{ field }}</th>
              <td :data-testid="`detail-site-${field}`">{{ evidence.site_values[field] || '—' }}</td>
            </tr>
          </tbody>
        </table>
        <div class="page-actions">
          <button class="btn" type="button" @click="$emit('close')">关闭</button>
          <button
            v-if="canReview"
            class="btn primary"
            type="button"
            data-testid="detail-review"
            @click="$emit('review', evidence)"
          >
            核验无误，审核结果
          </button>
          <button
            v-if="canRework"
            class="btn primary"
            type="button"
            data-testid="detail-rework"
            @click="$emit('rework', evidence)"
          >
            发起整修
          </button>
        </div>
      </template>
    </div>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'

import { fetchEvidenceBySubmissionNo } from '@/api/backend-service'
import type { EvidenceRecord } from '@/data/types'

const props = defineProps<{
  submissionNo: string
  canReview: boolean
  canRework: boolean
}>()

const emit = defineEmits<{
  (e: 'close'): void
  (e: 'review', evidence: EvidenceRecord): void
  (e: 'rework', evidence: EvidenceRecord): void
}>()

const siteFields = [
  '关联任务', '巡检设备', '巡检项目', '检查结果', '压力读数',
  '渗漏描述', '检查时间', '检查人员', '现场照片', '备注说明',
]

const evidence = ref<EvidenceRecord | null>(null)
const loading = ref(true)
const loadError = ref('')

onMounted(async () => {
  try {
    evidence.value = await fetchEvidenceBySubmissionNo(props.submissionNo)
  } catch (error) {
    loadError.value = error instanceof Error ? error.message : '证据找回失败'
  } finally {
    loading.value = false
  }
})
</script>
