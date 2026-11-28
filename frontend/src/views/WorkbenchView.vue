<template>
  <section class="page" :data-module="meta.key">
    <header class="page-head">
      <div>
        <h2>{{ meta.name }}</h2>
        <p class="page-desc">{{ meta.desc }}</p>
      </div>
      <div class="page-actions">
        <template v-if="isMeterReading">
          <label class="batch-id-field">
            <span>批次号</span>
            <input v-model="batchIdInput" data-testid="batch-id" placeholder="批次号" />
          </label>
          <button class="btn ghost" data-testid="new-batch" type="button" @click="regenBatchId">
            新批次
          </button>
          <button
            class="btn primary"
            data-testid="batch-review"
            type="button"
            :disabled="!selectedIds.length || batchSubmitting"
            @click="submitBatchReview"
          >
            {{ batchSubmitting ? '提交中…' : `批量审核抄表${selectedIds.length ? `（${selectedIds.length}）` : ''}` }}
          </button>
        </template>
        <button class="btn primary" data-testid="open-create" type="button" @click="openCreate">
          登记{{ meta.entity }}
        </button>
        <button class="btn" data-testid="export" type="button" @click="exportRows">
          导出{{ meta.name }}清单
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

    <table class="data-table">
      <thead>
        <tr>
          <th v-if="isMeterReading" class="select-col">
            <input
              type="checkbox"
              data-testid="select-all"
              :checked="allPendingSelected"
              @change="toggleSelectAll"
            />
          </th>
          <th v-for="column in meta.fields" :key="column">{{ column }}</th>
          <th>当前状态</th>
          <th>可执行动作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in rows" :key="String(row.id)" :data-testid="`row-${row.id}`" :data-status="String(row.status)">
          <td v-if="isMeterReading" class="select-col">
            <input
              type="checkbox"
              :data-testid="`select-${row.id}`"
              :checked="selected.has(Number(row.id))"
              :disabled="row.status !== '待审核'"
              @change="toggleSelect(Number(row.id))"
            />
          </td>
          <td v-for="column in meta.fields" :key="column">{{ row[column] ?? '—' }}</td>
          <td>{{ row.status }}</td>
          <td class="row-actions">
            <button
              v-for="action in meta.actions"
              :key="action"
              class="link"
              type="button"
              :data-testid="`action-${row.id}-${action}`"
              @click="runAction(action, row)"
            >
              {{ action }}
            </button>
            <button
              v-if="isMeterReading"
              class="link"
              type="button"
              :data-testid="`detail-${row.id}`"
              @click="openReadingDetail(row)"
            >
              详情
            </button>
            <button
              v-if="isEnergyUsage"
              class="link"
              type="button"
              :data-testid="`basis-${row.id}`"
              @click="openUsageBasis(row)"
            >
              依据
            </button>
          </td>
        </tr>
        <tr v-if="!rows.length">
          <td :colspan="tableColspan" class="empty-state">
            暂无{{ meta.name }}数据，可先登记{{ meta.entity }}
          </td>
        </tr>
      </tbody>
    </table>

    <!-- 批量审核逐笔回执 -->
    <section v-if="isMeterReading && batchReceipts.length" class="receipt-panel" data-testid="receipt-panel">
      <h3>
        批次 {{ lastBatchId }} 逐笔回执
        <span class="receipt-summary">{{ batchMessage }}</span>
      </h3>
      <ul class="receipt-list">
        <li
          v-for="receipt in batchReceipts"
          :key="receipt.entry_id"
          class="receipt-item"
          :data-result="receipt.result"
          :data-testid="`receipt-${receipt.entry_id}`"
        >
          <span class="receipt-title">#{{ receipt.entry_id }} {{ receipt.仪表编号 }}</span>
          <span class="receipt-result">{{ receiptLabel(receipt.result) }}</span>
          <span v-if="receipt.用量 !== null" class="receipt-usage">用量 {{ receipt.用量 }} 度</span>
          <span class="receipt-message">{{ receipt.message }}</span>
        </li>
      </ul>
    </section>

    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>登记{{ meta.entity }}</h3>
        <label v-for="field in meta.fields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="createValues[field]" :data-testid="`create-${field}`" required />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="submit-create" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '确认登记' }}
          </button>
        </div>
      </form>
    </div>

    <!-- 抄表详情：批次回执与改值续办 -->
    <div v-if="readingDetail" class="modal-backdrop" data-testid="reading-detail-modal">
      <div class="modal">
        <h3>抄表详情 #{{ readingDetail.id }}</h3>
        <dl class="detail-grid">
          <template v-for="field in meta.fields" :key="field">
            <dt>{{ field }}</dt>
            <dd>{{ readingDetail[field] ?? '—' }}</dd>
          </template>
          <dt>当前状态</dt>
          <dd>{{ readingDetail.status }}</dd>
          <dt>审核批次</dt>
          <dd>{{ readingDetail['审核批次'] || '—' }}</dd>
        </dl>

        <div v-if="readingReceipt" class="receipt-in-detail" :data-result="readingReceipt.result">
          <strong>批次回执：{{ receiptLabel(readingReceipt.result) }}</strong>
          <p>{{ readingReceipt.message }}</p>
          <p v-if="readingReceipt.用量 !== null">受理用量：{{ readingReceipt.用量 }} 度</p>
        </div>
        <p v-else class="page-desc">该抄表单尚未进入批量审核批次。</p>

        <form v-if="canCorrect" class="correct-form" @submit.prevent="submitCorrect">
          <label class="create-field">
            <span>修正本次读数</span>
            <input v-model="correctValue" data-testid="correct-value" required />
          </label>
          <button class="btn primary" data-testid="submit-correct" type="submit" :disabled="correcting">
            {{ correcting ? '续办中…' : '沿原批项改值续办' }}
          </button>
        </form>

        <div class="page-actions">
          <button class="btn" type="button" @click="closeReadingDetail">关闭</button>
        </div>
      </div>
    </div>

    <!-- 能耗记录：签认依据与迟到异常跟进 -->
    <div v-if="usageBasis" class="modal-backdrop" data-testid="usage-basis-modal">
      <div class="modal">
        <h3>能耗依据与跟进 #{{ usageBasis.id }}（{{ usageBasis['设备编号'] }}）</h3>
        <h4 class="basis-heading">签认依据（受理后的抄表回执）</h4>
        <ul v-if="basisList.length" class="basis-list">
          <li v-for="(item, index) in basisList" :key="index">
            批次 {{ item['批次'] }} · 抄表#{{ item['抄表ID'] }} ·
            {{ item['上次读数'] }} → {{ item['本次读数'] }} · 用量 {{ item['用量'] }} 度
          </li>
        </ul>
        <p v-else class="page-desc">签认时尚无受理抄表依据。</p>

        <h4 class="basis-heading">迟到异常跟进（本期更正）</h4>
        <ul v-if="followupList.length" class="basis-list">
          <li v-for="(item, index) in followupList" :key="index">
            [{{ item['状态'] }}] {{ item['异常标记'] }}（批次 {{ item['批次'] }}，{{ item['时间'] }}）
          </li>
        </ul>
        <p v-else class="page-desc">暂无迟到异常跟进。</p>

        <div class="page-actions">
          <button class="btn" type="button" @click="usageBasis = null">关闭</button>
        </div>
      </div>
    </div>

    <!-- 跨模块数据流联动展示 -->
    <details v-if="dataFlows.length" class="data-flow-panel">
      <summary>
        跨模块数据流联动
        <span class="flow-badge">{{ dataFlows.length }}条</span>
      </summary>
      <ul class="flow-list">
        <li v-for="flow in dataFlows" :key="flow.key" class="flow-item">
          <span class="flow-direction">
            {{ flow.sourceLabel }} &#10132; {{ flow.targetLabel }}
          </span>
          <span class="flow-desc">{{ flow.desc }}</span>
        </li>
      </ul>
    </details>

    <footer class="page-foot">
      <span>共 {{ total }} 条{{ meta.name }}记录</span>
      <span v-if="errorMessage" class="error-text">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  batchReviewMeterReadings,
  correctMeterReading,
  createEntry,
  downloadEntries,
  fetchEntry,
  fetchMeterBatch,
  listEntries,
  moduleMeta,
  runAction as applyAction,
} from '@/api/backend-service'
import { MODULES } from '@/data/modules'
import type { EntryRow, ReviewReceipt } from '@/data/types'

// 跨模块数据流定义
const DATA_FLOW_DEFS: Record<string, { key: string, name: string, desc: string, source: string, target: string }> = {
  'check_result_to_fault_report': { key: 'check_result_to_fault_report', name: '巡检记录→故障上报', desc: '审核通过且异常时自动创建故障上报草稿', source: 'check_result', target: 'fault_report' },
  'fault_to_repair_order': { key: 'fault_to_repair_order', name: '故障上报→维修派单', desc: '确认故障后自动生成维修派单草稿', source: 'fault_report', target: 'repair_order' },
  'repair_to_spare_part': { key: 'repair_to_spare_part', name: '维修派单→配件管理', desc: '完工时自动扣减配件数量', source: 'repair_order', target: 'spare_part' },
  'meter_to_energy_alarm': { key: 'meter_to_energy_alarm', name: '仪表抄录→能耗分析', desc: '异常标记自动联动能耗分析报警', source: 'meter_reading', target: 'energy_usage' },
  'safety_to_maintain_task': { key: 'safety_to_maintain_task', name: '安全检查→保养记录', desc: '隐患确认后自动创建整修保养任务', source: 'safety_check', target: 'maintain_record' },
  'calibration_to_maintain_status': { key: 'calibration_to_maintain_status', name: '设备校准→保养记录', desc: '校准过期时自动更新保养状态', source: 'calibration', target: 'maintain_record' },
  'check_result_to_patrol_task': { key: 'check_result_to_patrol_task', name: '巡检记录→巡检任务', desc: '审核通过后更新关联任务为已完成', source: 'check_result', target: 'patrol_task' },
  'repair_to_fault_fixed': { key: 'repair_to_fault_fixed', name: '维修派单→故障上报', desc: '完工后标记关联故障为已修复', source: 'repair_order', target: 'fault_report' },
}

const MODULE_NAME_MAP: Record<string, string> = Object.fromEntries(
  MODULES.map((m) => [m.key, m.name])
)

const props = defineProps<{ moduleKey: string }>()
const meta = moduleMeta(props.moduleKey)
const rows = ref<EntryRow[]>([])
const total = ref(0)
const errorMessage = ref('')
const filters = ref<Record<string, string>>({})
const filterFields = meta.fields.slice(0, 3)
const showCreate = ref(false)
const creating = ref(false)
const createValues = ref<Record<string, string>>({})
const stats = computed(() => [
  { label: meta.metrics[0], value: total.value },
  { label: meta.metrics[1], value: rows.value.filter((row) => row.status === meta.statuses[1]).length },
  {
    label: meta.metrics[2],
    value: rows.value.filter((row) => row.status === meta.statuses[meta.statuses.length - 1]).length,
  },
])
const statusSummary = computed(() =>
  meta.statuses.map((status) => ({
    status,
    count: rows.value.filter((row) => String(row.status) === status).length,
  })),
)
const dataFlows = computed(() =>
  Object.values(DATA_FLOW_DEFS)
    .filter((f) => f.source === meta.key || f.target === meta.key)
    .map((f) => ({
      ...f,
      sourceLabel: MODULE_NAME_MAP[f.source] || f.source,
      targetLabel: MODULE_NAME_MAP[f.target] || f.target,
    })),
)

// ======== 仪表抄录：批量审核 ========
const isMeterReading = computed(() => meta.key === 'meter_reading')
const isEnergyUsage = computed(() => meta.key === 'energy_usage')
const tableColspan = computed(() => meta.fields.length + 2 + (isMeterReading.value ? 1 : 0))

const selected = ref<Set<number>>(new Set())
const selectedIds = computed(() => [...selected.value])
const batchSubmitting = ref(false)
const batchReceipts = ref<ReviewReceipt[]>([])
const batchMessage = ref('')
const lastBatchId = ref('')
const batchIdInput = ref(genBatchId())

const pendingRows = computed(() => rows.value.filter((row) => row.status === '待审核'))
const allPendingSelected = computed(
  () => pendingRows.value.length > 0 && pendingRows.value.every((row) => selected.value.has(Number(row.id))),
)

function genBatchId(): string {
  const stamp = new Date().toISOString().slice(0, 10).replace(/-/g, '')
  return `BATCH-${stamp}-${Math.random().toString(36).slice(2, 6).toUpperCase()}`
}

function regenBatchId() {
  batchIdInput.value = genBatchId()
}

function toggleSelect(id: number) {
  const next = new Set(selected.value)
  if (next.has(id)) next.delete(id)
  else next.add(id)
  selected.value = next
}

function toggleSelectAll() {
  const next = new Set(selected.value)
  if (allPendingSelected.value) {
    for (const row of pendingRows.value) next.delete(Number(row.id))
  } else {
    for (const row of pendingRows.value) next.add(Number(row.id))
  }
  selected.value = next
}

function receiptLabel(result: string): string {
  if (result === 'accepted') return '已受理'
  if (result === 'rejected') return '已拒绝'
  return '重复提交'
}

async function submitBatchReview() {
  const batchId = batchIdInput.value.trim()
  if (!batchId) {
    errorMessage.value = '请先填写批次号'
    return
  }
  batchSubmitting.value = true
  errorMessage.value = ''
  try {
    const result = await batchReviewMeterReadings(batchId, selectedIds.value)
    if (!result.ok && !result.receipts.length) throw new Error(result.message)
    batchReceipts.value = result.receipts
    batchMessage.value = result.message
    lastBatchId.value = result.batch_id
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '批量审核失败'
  } finally {
    batchSubmitting.value = false
  }
}

// ======== 抄表详情：批次回执与改值续办 ========
const readingDetail = ref<EntryRow | null>(null)
const readingReceipt = ref<ReviewReceipt | null>(null)
const correctValue = ref('')
const correcting = ref(false)
const canCorrect = computed(
  () => readingDetail.value?.status === '待审核' && readingReceipt.value?.result === 'rejected',
)

async function openReadingDetail(row: EntryRow) {
  errorMessage.value = ''
  try {
    const entry = await fetchEntry(meta.key, Number(row.id))
    readingDetail.value = entry
    readingReceipt.value = null
    correctValue.value = String(entry['本次读数'] ?? '')
    const batchId = String(entry['审核批次'] ?? '')
    if (batchId) {
      try {
        const batch = await fetchMeterBatch(batchId)
        readingReceipt.value =
          batch.receipts.find((item) => Number(item.entry_id) === Number(row.id)) ?? null
      } catch {
        readingReceipt.value = null
      }
    }
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '抄表详情读取失败'
  }
}

function closeReadingDetail() {
  readingDetail.value = null
  readingReceipt.value = null
}

async function submitCorrect() {
  if (!readingDetail.value) return
  correcting.value = true
  errorMessage.value = ''
  try {
    const result = await correctMeterReading(
      Number(readingDetail.value.id),
      { 本次读数: correctValue.value },
    )
    if (!result.ok) errorMessage.value = result.message
    await openReadingDetail(readingDetail.value)
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '改值续办失败'
  } finally {
    correcting.value = false
  }
}

// ======== 能耗分析：签认依据与迟到异常跟进 ========
const usageBasis = ref<EntryRow | null>(null)

function listField(row: EntryRow, field: string): Record<string, unknown>[] {
  const value = (row as Record<string, unknown>)[field]
  return Array.isArray(value) ? (value as Record<string, unknown>[]) : []
}

const basisList = computed(() => (usageBasis.value ? listField(usageBasis.value, '签认依据') : []))
const followupList = computed(() => (usageBasis.value ? listField(usageBasis.value, '异常跟进') : []))

async function openUsageBasis(row: EntryRow) {
  errorMessage.value = ''
  try {
    usageBasis.value = await fetchEntry(meta.key, Number(row.id))
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '能耗依据读取失败'
  }
}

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
  errorMessage.value = ''
  showCreate.value = true
}

async function submitCreate() {
  creating.value = true
  errorMessage.value = ''
  try {
    const result = await createEntry(meta.key, createValues.value)
    if (!result.ok) throw new Error(result.message)
    showCreate.value = false
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '登记失败'
  } finally {
    creating.value = false
  }
}

async function runAction(action: string, row: EntryRow) {
  errorMessage.value = ''
  try {
    const result = await applyAction(meta.key, Number(row.id), action)
    if (!result.ok) throw new Error(result.message)
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '操作失败'
  }
}

async function reload() {
  errorMessage.value = ''
  try {
    const payload = await listEntries(meta.key, filters.value)
    rows.value = payload.items
    total.value = payload.total
    // 已不再是待审核的行自动退出勾选（已受理项不重复提交）
    const pendingIds = new Set(
      payload.items.filter((row) => row.status === '待审核').map((row) => Number(row.id)),
    )
    selected.value = new Set([...selected.value].filter((id) => pendingIds.has(id)))
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '业务列表读取失败'
  }
}

onMounted(reload)
</script>
