<template>
  <div v-loading="loading">
    <div class="page-header">
      <div>
        <el-button @click="$router.push('/jobs')" size="small" text>
          <el-icon style="margin-right:4px"><ArrowLeft /></el-icon> Back
        </el-button>
        <div style="margin-top:8px;display:flex;align-items:center;gap:10px">
          <h2 style="font-size:20px;font-weight:700;color:var(--ink)">Job {{ job.id }}: {{ job.name }}</h2>
          <span class="status-badge" :class="`badge-${job.status}`">{{ job.status }}</span>
          <span v-if="isLive" class="live-badge">LIVE</span>
        </div>
      </div>
      <div>
        <el-button type="warning" @click="handleRetry" v-if="['failed','lost','completed','completed_with_warnings','canceled'].includes(job.status)">Retry</el-button>
        <el-button type="danger" @click="handleCancel" v-if="['queued','running'].includes(job.status)">Cancel</el-button>
      </div>
    </div>

    <!-- Tags -->
    <div class="tags-bar" v-if="job.tags?.length || editingTags">
      <div class="tags-display" v-if="!editingTags">
        <el-tag
          v-for="t in job.tags" :key="t.id"
          :color="t.color"
          effect="dark"
          size="small"
          class="detail-tag"
        >{{ t.name }}</el-tag>
        <el-button size="small" text @click="startEditTags"><el-icon style="margin-right:2px"><Edit /></el-icon>Edit</el-button>
      </div>
      <div v-else class="tags-edit">
        <el-select
          v-model="editTagNames"
          multiple
          filterable
          allow-create
          default-first-option
          placeholder="Select or type tags"
          size="small"
          style="min-width: 300px"
        >
          <el-option v-for="t in allTags" :key="t.id" :label="t.name" :value="t.name" />
        </el-select>
        <el-button type="primary" size="small" @click="saveTags">Save</el-button>
        <el-button size="small" @click="editingTags = false">Cancel</el-button>
      </div>
    </div>
    <div v-else class="tags-bar">
      <el-button size="small" text @click="startEditTags"><el-icon style="margin-right:2px"><Plus /></el-icon>Add tags</el-button>
    </div>

    <details v-if="decision" class="panel" style="margin-bottom:16px"><summary>调度依据 · 逐机资源和决策历史</summary>
      <p v-for="h in decision.candidates" :key="h.server">{{ h.server }} · {{ h.reason }} · 可用卡 {{ h.available.join(', ') || '—' }}</p>
      <p v-for="e in decision.history" :key="e.at+JSON.stringify(e.detail)">{{ e.at }} · {{ e.detail.message || e.detail.server }}</p></details>
    <el-row :gutter="16">
      <el-col :span="12">
        <div class="info-card">
          <div class="info-title">Job Info</div>
          <div class="info-grid">
            <div class="info-item"><span class="info-label">ID</span><span>{{ job.id }}</span></div>
            <div class="info-item"><span class="info-label">Placement</span><span>{{ job.placement_mode || 'pinned' }}</span></div>
            <div class="info-item"><span class="info-label">Server</span><span>{{ job.assigned_server || job.server_name || 'waiting' }}</span></div>
            <div class="info-item"><span class="info-label">Queue</span><span>{{ job.queue }}</span></div>
            <div class="info-item"><span class="info-label">I/O Resource</span><span>{{ job.io_resource || '-' }}</span></div>
            <div class="info-item"><span class="info-label">Priority</span><span>{{ job.priority }}</span></div>
            <div class="info-item"><span class="info-label">Resources</span><span>{{ job.cpu_only ? 'CPU only' : (job.assigned_gpus || job.gpus || (job.placement_mode === 'auto' ? `${job.gpu_count} auto` : 'invalid GPU request')) }}</span></div>
            <div class="info-item"><span class="info-label">Preparation</span><span>{{ job.preparation_status || 'ready' }} {{ job.preparation_message || '' }}</span></div>
            <div class="info-item"><span class="info-label">Conda</span><span>{{ job.conda_env || '-' }}</span></div>
            <div class="info-item"><span class="info-label">Scheduled</span><span>{{ job.scheduled_after || 'now' }}</span></div>
            <div class="info-item"><span class="info-label">Launch Hold</span><span>{{ job.launch_hold_s }}s</span></div>
          </div>
          <div class="info-item-full"><span class="info-label">CWD</span><code>{{ job.cwd }}</code></div>
          <div class="info-item-full"><span class="info-label">Command</span><code>{{ job.command }}</code></div>
        </div>
      </el-col>
      <el-col :span="12">
        <div class="info-card">
          <div class="info-title">Timeline</div>
          <div class="info-grid">
            <div class="info-item"><span class="info-label">Created</span><span>{{ formatTime(job.created_at) }}</span></div>
            <div class="info-item"><span class="info-label">Started</span><span>{{ formatTime(job.started_at) }}</span></div>
            <div class="info-item"><span class="info-label">Finished</span><span>{{ formatTime(job.finished_at) }}</span></div>
            <div class="info-item"><span class="info-label">Exit Code</span><span :class="job.exit_code === 0 ? 'text-green' : job.exit_code != null ? 'text-red' : ''">{{ job.exit_code ?? '-' }}</span></div>
            <div class="info-item"><span class="info-label">Screen</span><code>{{ job.screen_session || '-' }}</code></div>
            <div class="info-item"><span class="info-label">Log</span><code style="font-size:11px">{{ job.log_path || '-' }}</code></div>
            <div class="info-item"><span class="info-label">Process</span><span>{{ activityProcess }}</span></div>
            <div class="info-item"><span class="info-label">Runtime</span><span>{{ formatDuration(job.activity?.runtime_seconds) }}</span></div>
            <div class="info-item"><span class="info-label">GPU Activity</span><span>{{ activityGpu }}</span></div>
            <div class="info-item"><span class="info-label">Log Activity</span><span>{{ activityLog }}</span></div>
            <div class="info-item"><span class="info-label">Stage</span><span>{{ job.progress_stage || '-' }}</span></div>
            <div class="info-item"><span class="info-label">Progress</span><span>{{ progressText }}</span></div>
            <div class="info-item"><span class="info-label">Tool Errors</span><span>{{ job.tool_error_count || 0 }}</span></div>
            <div class="info-item"><span class="info-label">Heartbeat</span><span>{{ formatTime(job.last_heartbeat) }}</span></div>
          </div>
          <div class="info-item-full" v-if="job.mission_report"><span class="info-label">Mission Report</span><code>{{ job.mission_report }}</code></div>
          <div class="info-item-full" v-if="job.last_error"><span class="info-label">Actionable Error</span><code class="text-red">{{ job.failure_stage || job.progress_stage || 'runtime' }}: {{ job.last_error }}</code></div>
          <div class="info-item-full" v-if="job.cleanup_warning"><span class="info-label">Cleanup Warning</span><code>{{ job.cleanup_warning }}</code></div>
        </div>
      </el-col>
    </el-row>

    <!-- Description -->
    <div class="info-card" style="margin-top: 16px">
      <div class="desc-header">
        <span class="info-title" style="margin:0">Description</span>
        <el-button v-if="!editingDesc" size="small" text @click="startEditDesc"><el-icon style="margin-right:2px"><Edit /></el-icon></el-button>
      </div>
      <div v-if="!editingDesc" class="desc-content" @click="startEditDesc">
        {{ job.description || '(No description. Click to add one.)' }}
      </div>
      <div v-else>
        <el-input v-model="editDesc" type="textarea" :rows="3" placeholder="Describe this job's experiment goal, model, dataset..." />
        <div style="margin-top:8px;display:flex;gap:8px">
          <el-button type="primary" size="small" @click="saveDesc">Save</el-button>
          <el-button size="small" @click="editingDesc = false">Cancel</el-button>
        </div>
      </div>
    </div>

    <!-- Notes -->
    <div class="info-card" style="margin-top: 16px">
      <div class="desc-header">
        <span class="info-title" style="margin:0">Notes</span>
        <el-button v-if="!editingNotes" size="small" text @click="startEditNotes"><el-icon style="margin-right:2px"><Edit /></el-icon></el-button>
      </div>
      <div v-if="!editingNotes" class="desc-content" @click="startEditNotes">
        {{ job.notes || '(No notes. Click to add.)' }}
      </div>
      <div v-else>
        <el-input v-model="editNotes" type="textarea" :rows="2" placeholder="Any notes..." />
        <div style="margin-top:8px;display:flex;gap:8px">
          <el-button type="primary" size="small" @click="saveNotes">Save</el-button>
          <el-button size="small" @click="editingNotes = false">Cancel</el-button>
        </div>
      </div>
    </div>

    <div class="info-card" style="margin-top: 16px">
      <div class="log-header">
        <span class="info-title" style="margin:0">Logs</span>
        <el-button size="small" text @click="loadLogs" v-if="!isLive">Refresh</el-button>
      </div>
      <pre ref="logEl" class="log-content">{{ logs }}</pre>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted, onUnmounted, nextTick } from 'vue'
import { useRoute } from 'vue-router'
import { fetchJob, fetchJobLogs, cancelJob, retryJob, updateJob, fetchTags } from '@/stores/api'
import { ElMessage } from 'element-plus'
import { io, Socket } from 'socket.io-client'

const route = useRoute()
const jobId = Number(route.params.id)

const job = ref<any>({})
const logs = ref('')
const loading = ref(false)
const logEl = ref<HTMLElement | null>(null)
let pollTimer: any = null
let socket: Socket | null = null

// Tags
const allTags = ref<any[]>([])
const editingTags = ref(false)
const editTagNames = ref<string[]>([])

// Description
const editingDesc = ref(false)
const editDesc = ref('')

// Notes
const editingNotes = ref(false)
const editNotes = ref('')

const isLive = computed(() => job.value.status === 'running')
const activityProcess = computed(() => job.value.activity?.process_alive === true ? 'Alive' : job.value.activity?.process_alive === false ? 'Not alive' : 'Unknown')
const activityGpu = computed(() => job.value.activity?.gpu_util == null ? 'No recent sample' : `${job.value.activity.gpu_util}% · ${job.value.activity.gpu_mem_used_mb} MB`)
const activityLog = computed(() => job.value.activity?.log_age_seconds == null ? 'Unknown' : `updated ${formatDuration(job.value.activity.log_age_seconds)} ago`)
const progressText = computed(() => job.value.progress_total ? `${job.value.progress_current || 0}/${job.value.progress_total}` : '-')

function formatDuration(value: number | null | undefined) {
  if (value == null) return '-'
  const seconds = Math.max(0, Number(value))
  if (seconds < 60) return `${Math.floor(seconds)}s`
  if (seconds < 3600) return `${Math.floor(seconds / 60)}m`
  if (seconds < 86400) return `${Math.floor(seconds / 3600)}h ${Math.floor((seconds % 3600) / 60)}m`
  return `${Math.floor(seconds / 86400)}d ${Math.floor((seconds % 86400) / 3600)}h`
}

const decision=ref<any>(null)
async function load() {
  loading.value = true
  try {
    const res = await fetchJob(jobId)
    job.value = res.data
    decision.value = (await fetch('/api/v2/jobs/'+jobId+'/explain').then(r=>r.json()))
  } finally {
    loading.value = false
  }
}

async function loadLogs() {
  try {
    const res = await fetchJobLogs(jobId, 500)
    logs.value = res.data.logs
    scrollToBottom()
  } catch {
    logs.value = '[Failed to load logs]'
  }
}

async function loadTags() {
  try { allTags.value = (await fetchTags()).data } catch {}
}

function scrollToBottom() {
  nextTick(() => { if (logEl.value) logEl.value.scrollTop = logEl.value.scrollHeight })
}

function startLogStream() {
  if (socket) return
  socket = io({ transports: ['polling'], upgrade: false })
  socket.on('connect', () => { socket!.emit('subscribe_job', { job_id: jobId }) })
  socket.on('log_line', (data: any) => {
    if (data.job_id === jobId) { logs.value += data.line; scrollToBottom() }
  })
  socket.on('job_updated', (data: any) => {
    if (data.id === jobId) {
      job.value = data
      if (data.status !== 'running') { stopLogStream(); loadLogs() }
    }
  })
}

function stopLogStream() {
  if (socket) { socket.emit('unsubscribe_job', { job_id: jobId }); socket.disconnect(); socket = null }
}

function formatTime(t: string | null) {
  if (!t) return '-'
  return new Date(t).toLocaleString()
}

// --- Inline editing ---
function startEditTags() {
  editTagNames.value = (job.value.tags || []).map((t: any) => t.name)
  editingTags.value = true
}

async function saveTags() {
  try {
    const res = await updateJob(jobId, { tags: editTagNames.value })
    job.value = res.data
    editingTags.value = false
    ElMessage.success('Tags updated')
  } catch (e: any) {
    ElMessage.error(e.response?.data?.error || 'Update failed')
  }
}

function startEditDesc() {
  editDesc.value = job.value.description || ''
  editingDesc.value = true
}

async function saveDesc() {
  try {
    const res = await updateJob(jobId, { description: editDesc.value })
    job.value = res.data
    editingDesc.value = false
    ElMessage.success('Description updated')
  } catch (e: any) {
    ElMessage.error('Update failed')
  }
}

function startEditNotes() {
  editNotes.value = job.value.notes || ''
  editingNotes.value = true
}

async function saveNotes() {
  try {
    const res = await updateJob(jobId, { notes: editNotes.value })
    job.value = res.data
    editingNotes.value = false
    ElMessage.success('Notes updated')
  } catch (e: any) {
    ElMessage.error('Update failed')
  }
}

async function handleCancel() {
  try { await cancelJob(jobId); ElMessage.success('Canceled'); load() }
  catch (e: any) { ElMessage.error(e.response?.data?.error || 'Cancel failed') }
}

async function handleRetry() {
  try { await retryJob(jobId); ElMessage.success('Requeued'); load() }
  catch (e: any) { ElMessage.error(e.response?.data?.error || 'Retry failed') }
}

onMounted(async () => {
  await load(); await loadLogs(); await loadTags()
  if (isLive.value) {
    startLogStream()
    pollTimer = setInterval(load, 15000)
  }
  else if (job.value.status === 'queued') {
    pollTimer = setInterval(async () => {
      await load()
      if (job.value.status === 'running') { clearInterval(pollTimer); pollTimer = null; await loadLogs(); startLogStream() }
      else if (!['queued'].includes(job.value.status)) { clearInterval(pollTimer); pollTimer = null }
    }, 5000)
  }
})

onUnmounted(() => { stopLogStream(); if (pollTimer) clearInterval(pollTimer) })
</script>

<style scoped>
.page-header { display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 16px; }

/* Tags bar */
.tags-bar { margin-bottom: 16px; background: #fff; border-radius: 12px; border: 1px solid #e5e7eb; padding: 10px 18px; }
.tags-display { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.tags-edit { display: flex; align-items: center; gap: 8px; }
.detail-tag { font-size: 12px !important; border: none !important; }

.info-card {
  background: #fff;
  border-radius: 12px;
  border: 1px solid #e5e7eb;
  padding: 18px 22px;
}
.info-title { font-weight: 700; font-size: 17px; color: #1f2937; margin-bottom: 14px; }
.info-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 10px 20px; }
.info-item { display: flex; justify-content: space-between; font-size: 15px; }
.info-label { color: #6b7280; }
.info-item-full { font-size: 15px; margin-top: 8px; }
.info-item-full code { background: #f3f4f6; padding: 3px 8px; border-radius: 4px; font-size: 13px; }

/* Description / Notes */
.desc-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px; }
.desc-content {
  color: #4b5563;
  font-size: 14px;
  line-height: 1.6;
  cursor: pointer;
  padding: 8px 12px;
  border-radius: 6px;
  min-height: 40px;
}
.desc-content:hover { background: #f9fafb; }

.log-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px; }
.log-content {
  background: #0d1117;
  color: #c9d1d9;
  padding: 18px;
  border-radius: 8px;
  font-size: 14px;
  line-height: 1.6;
  max-height: 500px;
  overflow-y: auto;
  white-space: pre-wrap;
  word-break: break-all;
  font-family: 'SF Mono', 'Fira Code', monospace;
}

.status-badge { display: inline-block; padding: 2px 10px; border-radius: 12px; font-size: 12px; font-weight: 600; }
.badge-queued { background: #fef3c7; color: #92400e; }
.badge-running { background: #dcfce7; color: #166534; }
.badge-completed { background: #dbeafe; color: #1e40af; }
.badge-completed_with_warnings { background: #fef3c7; color: #92400e; }
.badge-failed { background: #fee2e2; color: #991b1b; }
.badge-lost { background: #fee2e2; color: #991b1b; }
.badge-canceled { background: #f3f4f6; color: #6b7280; }

.live-badge {
  background: #238636;
  color: #fff;
  padding: 2px 10px;
  border-radius: 12px;
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 1px;
  animation: pulse 2s infinite;
}
@keyframes pulse { 0%, 100% { opacity: 1; } 50% { opacity: 0.6; } }

.text-green { color: #238636; font-weight: 600; }
.text-red { color: #da3633; font-weight: 600; }
</style>
