<template>
  <div class="jobs-page">
    <header class="pool-header">
      <div><h2>{{ uiText('作业池') }}</h2><span class="page-subtitle">{{ rawJobs.length }} {{ uiText('个作业 ·') }} {{ statusCount('running') }} {{ uiText('个运行中 ·') }} {{ statusCount('queued') }} {{ uiText('个待调度') }}</span></div>
      <div class="hero-actions">
        <el-button @click="showTagManager = true"><el-icon><PriceTag /></el-icon>{{ uiText('管理标签') }}</el-button>
        <el-button type="primary" @click="showAdd = true"><el-icon><Plus /></el-icon>{{ uiText('新建作业') }}</el-button>
      </div>
    </header>

    <QueueOverview/>

    <!-- Toolbar: search + filters -->
    <div class="toolbar">
      <div class="toolbar-left">
        <!-- Quick status pills -->
        <div class="status-pills">
          <button
            v-for="s in statusOptions" :key="s.value"
            class="status-pill"
            :aria-pressed="multiStatus === s.value"
            :class="[`pill-${s.value || 'all'}`, { active: multiStatus === s.value }]"
            @click="multiStatus = s.value"
          >
            {{ s.label }}
            <span v-if="s.count != null" class="pill-count">{{ s.count }}</span>
          </button>
        </div>
      </div>
      <div class="toolbar-right">
        <el-input
          v-model="searchText"
          :placeholder="uiText('搜索名称、命令或描述')"
          clearable
          size="small"
          style="width: 260px"
          @input="onSearchInput"
        >
          <template #prefix><el-icon><Search /></el-icon></template>
        </el-input>
        <el-select v-model="filterServer" :placeholder="uiText('服务器')" clearable size="small" style="width: 130px">
          <el-option v-for="s in serverNames" :key="s" :label="s" :value="s" />
        </el-select>
        <el-select v-model="filterTag" :placeholder="uiText('标签')" clearable size="small" style="width: 140px">
          <el-option v-for="t in allTags" :key="t.name" :label="t.name" :value="t.name">
            <span style="display:flex;align-items:center;gap:6px">
              <span class="tag-dot" :style="{ background: t.color }"></span>
              {{ t.name }}
            </span>
          </el-option>
        </el-select>
        <el-select v-model="sortField" size="small" style="width: 140px">
          <el-option label="ID" value="id" />
          <el-option :label="uiText('创建时间')" value="created_at" />
          <el-option :label="uiText('开始时间')" value="started_at" />
          <el-option :label="uiText('优先级')" value="priority" />
          <el-option :label="uiText('作业名称')" value="name" />
          <el-option :label="uiText('服务器')" value="server_name" />
        </el-select>
        <el-button class="icon-soft" size="small" @click="toggleOrder" :title="sortOrder === 'asc' ? uiText('Ascending') : uiText('Descending')">
          <el-icon v-if="sortOrder === 'asc'"><SortUp /></el-icon>
          <el-icon v-else><SortDown /></el-icon>
        </el-button>
      </div>
    </div>

    <div class="table-card">
      <el-table :data="jobs" stripe v-loading="loading" size="default" @sort-change="onTableSort">
        <el-table-column prop="id" label="ID" width="60" sortable="custom" />
        <el-table-column prop="name" :label="uiText('作业名称')" width="160" show-overflow-tooltip sortable="custom" />
        <el-table-column :label="uiText('执行主机')" width="130" sortable="custom">
          <template #default="{ row }">
            {{ row.assigned_server || row.server_name || (row.placement_mode === 'auto' ? 'auto' : '-') }}
          </template>
        </el-table-column>
        <el-table-column :label="uiText('允许主机')" min-width="140" show-overflow-tooltip><template #default="{row}">{{ hostScope(row) }}</template></el-table-column>
        <el-table-column prop="queue" :label="uiText('队列')" width="75" />
        <el-table-column prop="priority" :label="uiText('优先级')" width="85" sortable="custom" />
        <el-table-column prop="status" :label="uiText('状态')" width="100">
          <template #default="{ row }">
            <span class="status-badge" :class="`badge-${row.status}`">{{ statusOptions.find(option => option.value === row.status)?.label || row.status }}</span>
          </template>
        </el-table-column>
        <el-table-column :label="uiText('标签')" width="160">
          <template #default="{ row }">
            <div class="tag-list" v-if="row.tags && row.tags.length">
              <el-tag
                v-for="t in row.tags" :key="t.id"
                :color="t.color"
                size="small"
                effect="dark"
                class="job-tag"
                @click="filterTag = t.name"
              >{{ t.name }}</el-tag>
            </div>
            <span v-else class="no-tags">-</span>
          </template>
        </el-table-column>
        <el-table-column label="GPUs" width="90">
          <template #default="{ row }">
            {{ row.cpu_only ? uiText('CPU only') : (row.assigned_gpus || row.gpus || (row.placement_mode === 'auto' ? uiText('{0} auto', row.gpu_count) : 'invalid')) }}
          </template>
        </el-table-column>
        <el-table-column :label="uiText('开始时间')" width="150" show-overflow-tooltip sortable="custom">
          <template #default="{ row }">{{ formatTime(row.started_at) }}</template>
        </el-table-column>
        <el-table-column :label="uiText('用时')" width="100">
          <template #default="{ row }">{{ duration(row.started_at, row.finished_at, row.status) }}</template>
        </el-table-column>
        <el-table-column :label="uiText('活动')" width="165">
          <template #default="{ row }">
            <span v-if="row.status === 'running' && row.activity" class="activity-chip">
              GPU {{ row.activity.gpu_util ?? '?' }}% · {{ durationShort(row.activity.runtime_seconds) }}
            </span>
            <span v-else class="muted-dash">-</span>
          </template>
        </el-table-column>
        <el-table-column :label="uiText('Waiting')" width="210">
          <template #default="{ row }">
            <el-tooltip
              v-if="row.status === 'queued' && row.wait_reason"
              placement="top"
              :content="waitDetails(row.wait_reason)"
            >
              <span class="wait-chip" :class="`wait-${row.wait_reason.status}`">
                <span class="wait-dot"></span>
                {{ systemMessage(row.wait_reason.message) }}
              </span>
            </el-tooltip>
            <span v-else class="muted-dash">-</span>
          </template>
        </el-table-column>
        <el-table-column prop="command" :label="uiText('命令')" min-width="150" show-overflow-tooltip />
        <el-table-column :label="uiText('操作')" width="218" fixed="right">
          <template #default="{ row }">
            <div class="action-row">
              <el-button class="action-detail" size="small" text type="primary" @click="$router.push(`/jobs/${row.id}`)"><el-icon><View /></el-icon>{{ uiText('详情') }}</el-button>
              <el-button class="action-start" size="small" text type="success" @click="handleStart(row)" v-if="row.status === 'queued'"><el-icon><VideoPlay /></el-icon>{{ uiText('启动') }}</el-button>
              <el-button size="small" text type="info" @click="handlePause(row)" v-if="row.status === 'queued'"><el-icon><VideoPause /></el-icon>{{ uiText('暂停') }}</el-button>
              <el-button size="small" text type="success" @click="handleResume(row)" v-if="row.status === 'canceled'"><el-icon><Refresh /></el-icon>{{ uiText('恢复') }}</el-button>
              <el-button size="small" text type="warning" @click="handleRetry(row)" v-if="['failed','lost','completed','completed_with_warnings','canceled'].includes(row.status)"><el-icon><RefreshRight /></el-icon>{{ uiText('重试') }}</el-button>
              <el-button size="small" text type="danger" @click="handleStop(row)" v-if="['queued','running'].includes(row.status)"><el-icon><CircleClose /></el-icon>{{ uiText('停止') }}</el-button>
              <el-button size="small" text type="danger" @click="handleDelete(row)" v-if="row.status !== 'running'"><el-icon><Delete /></el-icon>{{ uiText('删除') }}</el-button>
            </div>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <!-- Add Job Dialog -->
    <el-dialog v-model="showAdd" :title="uiText('新建作业')" width="620px">
      <el-form :model="form" label-width="120px">
        <el-form-item :label="uiText('Name')" required>
          <el-input v-model="form.name" :placeholder="uiText('experiment name')" />
        </el-form-item>
        <el-form-item :label="uiText('Description')">
          <el-input v-model="form.description" type="textarea" :rows="2" :placeholder="uiText('What is this job training? Describe the experiment goal...')" />
        </el-form-item>
        <el-form-item :label="uiText('Tags')">
          <div style="display:flex;flex-direction:column;gap:6px;width:100%">
            <el-select
              v-model="form.tags"
              multiple
              filterable
              allow-create
              default-first-option
              :placeholder="uiText('Select or type new tags')"
              style="width:100%"
            >
              <el-option v-for="t in allTags" :key="t.id" :label="t.name" :value="t.name">
                <span style="display:flex;align-items:center;gap:6px">
                  <span class="tag-dot" :style="{ background: t.color }"></span>
                  {{ t.name }}
                </span>
              </el-option>
            </el-select>
          </div>
        </el-form-item>
        <el-form-item :label="uiText('Placement')">
          <el-segmented v-model="form.placement_mode" :options="placementOptions" />
        </el-form-item>
        <el-form-item :label="uiText('Server')" required v-if="form.placement_mode === 'pinned'">
          <el-select v-model="form.server_name" :placeholder="uiText('Select server')" style="width:100%">
            <el-option v-for="s in servers" :key="s.name" :label="`${s.name} (${s.host})`" :value="s.name" />
          </el-select>
        </el-form-item>
        <el-form-item :label="uiText('CPU only')" v-if="form.placement_mode === 'pinned'">
          <el-switch v-model="form.cpu_only" />
        </el-form-item>
        <el-form-item :label="uiText('Command')" required>
          <el-input v-model="form.command" type="textarea" :rows="3" placeholder="bash train.sh" />
        </el-form-item>
        <el-form-item :label="uiText('Working Dir')" required>
          <el-input v-model="form.cwd" placeholder="/shared/projects/..." />
        </el-form-item>
        <el-form-item :label="uiText('Conda Env')">
          <el-input v-model="form.conda_env" :placeholder="uiText('env name (optional)')" />
        </el-form-item>
        <el-form-item :label="uiText('Conda source')" v-if="form.conda_env && form.placement_mode === 'auto' && form.conda_policy !== 'none'">
          <el-select v-model="form.conda_source_server" clearable :placeholder="uiText('Required when same-name environments differ')" style="width:100%">
            <el-option v-for="s in servers" :key="s.name" :label="s.name" :value="s.name" />
          </el-select>
        </el-form-item>
        <el-form-item :label="uiText('GPU indices')" required v-if="form.placement_mode === 'pinned' && !form.cpu_only">
          <el-input v-model="form.gpus" :placeholder="uiText('0,1,2,3 or all')" />
        </el-form-item>
        <template v-else>
          <el-form-item :label="uiText('GPU count')" required>
            <el-input-number v-model="form.gpu_count" :min="1" :max="16" />
          </el-form-item>
          <el-form-item :label="uiText('GPU type')">
            <el-input v-model="form.gpu_type" :placeholder="uiText('A100, A40, or empty')" />
          </el-form-item>
          <el-form-item :label="uiText('Min memory MB')">
            <el-input-number v-model="form.min_gpu_memory_mb" :min="0" :step="1024" />
          </el-form-item>
          <el-form-item :label="uiText('Allowed servers')">
            <el-input v-model="form.allowed_servers" :placeholder="uiText('必填：允许的服务器，用逗号分隔')" />
          </el-form-item>
          <el-form-item :label="uiText('Excluded servers')">
            <el-input v-model="form.excluded_servers" :placeholder="uiText('comma-separated')" />
          </el-form-item>
          <el-form-item :label="uiText('Contiguous')">
            <el-switch v-model="form.require_contiguous" />
          </el-form-item>
        </template>
        <el-form-item :label="uiText('Conda policy')">
          <el-select v-model="form.conda_policy" style="width:100%">
            <el-option :label="uiText('Require existing')" value="existing" />
            <el-option :label="uiText('Auto migrate')" value="auto_migrate" />
            <el-option :label="uiText('No environment check')" value="none" />
          </el-select>
        </el-form-item>
        <el-form-item :label="uiText('Verify imports')" v-if="form.conda_policy === 'auto_migrate'">
          <el-input v-model="form.verify_imports" placeholder="torch,transformers" />
        </el-form-item>
        <el-form-item :label="uiText('Queue')">
          <el-input v-model="form.queue" placeholder="default" />
        </el-form-item>
        <el-form-item :label="uiText('I/O Resource')">
          <el-input v-model="form.io_resource" :placeholder="uiText('可选，例如 den-dataset')" />
        </el-form-item>
        <el-form-item :label="uiText('Priority')">
          <el-input-number v-model="form.priority" :min="-100" :max="100" />
        </el-form-item>
        <el-form-item :label="uiText('Scheduled')">
          <el-input v-model="form.scheduled_after" :placeholder="uiText('留空=立即; +2h; 2026-01-01 08:00')" />
        </el-form-item>
        <el-divider content-position="left">{{ uiText('高级选项 (留空=使用全局配置)') }}</el-divider>
        <div class="advanced-hint">
          <b>{{ uiText('并行策略：') }}</b>{{ uiText('普通任务仍按 gpuq 逻辑锁互斥；勾选软重叠后，该任务运行时不阻塞其它任务。 手动 Start 可选择忽略已有任务的逻辑锁，但仍会检查实时显存和利用率阈值。') }}
        </div>
        <el-form-item :label="uiText('Soft Overlap')">
          <el-switch
            v-model="form.soft_gpu_overlap"
            :active-text="uiText('运行时不占用调度锁')"
            :inactive-text="uiText('普通互斥')"
          />
        </el-form-item>
        <el-form-item :label="uiText('Launch Hold (s)')">
          <el-input-number v-model="form.launch_hold_s" :min="0" :max="3600" :step="30" placeholder="0" />
        </el-form-item>
        <el-form-item :label="uiText('Idle Util %')">
          <el-input-number v-model="form.idle_util_threshold" :min="0" :max="100" placeholder="5" />
        </el-form-item>
        <el-form-item :label="uiText('Idle Mem MB')">
          <el-input-number v-model="form.idle_mem_threshold_mb" :min="0" :max="50000" :step="500" placeholder="2000" />
        </el-form-item>
        <el-form-item :label="uiText('Idle Streak')">
          <el-input-number v-model="form.idle_streak_required" :min="1" :max="20" placeholder="3" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="showAdd = false">{{ uiText('Cancel') }}</el-button>
        <el-button type="primary" @click="handleAddJob" :loading="saving">{{ uiText('Add') }}</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="showStart" :title="uiText('Start Job Now')" width="560px" class="start-dialog">
      <div class="start-summary" v-if="startTarget">
        <div class="start-icon"><el-icon><VideoPlay /></el-icon></div>
        <div>
          <div><b>#{{ startTarget.id }}</b> {{ startTarget.name }}</div>
          <div class="muted">{{ uiText('Server') }} {{ startTarget.server_name }} · {{ startTarget.cpu_only ? uiText('CPU only') : `GPUs ${startTarget.gpus || 'invalid'}` }}</div>
        </div>
      </div>
      <el-form :model="startForm" label-width="160px">
        <el-form-item :label="uiText('Ignore GPUQ lock')">
          <el-switch
            v-model="startForm.force_overlap"
            :active-text="uiText('allow overlap')"
            :inactive-text="uiText('respect lock')"
          />
        </el-form-item>
        <el-form-item :label="uiText('Soft overlap marker')">
          <el-switch
            v-model="startForm.soft_gpu_overlap"
            :active-text="uiText('this job won\'t block later jobs')"
            :inactive-text="uiText('normal')"
          />
        </el-form-item>
        <el-form-item :label="uiText('Admission mode')">
          <el-switch
            v-model="startForm.ignore_gpu_util"
            :active-text="uiText('memory only')"
            :inactive-text="uiText('util + memory')"
          />
        </el-form-item>
        <el-form-item :label="uiText('Max GPU util %')">
          <el-input-number v-model="startForm.idle_util_threshold" :min="0" :max="100" :disabled="startForm.ignore_gpu_util" />
        </el-form-item>
        <el-form-item :label="uiText('Max GPU mem MB')">
          <el-input-number v-model="startForm.idle_mem_threshold_mb" :min="0" :max="80000" :step="500" />
        </el-form-item>
      </el-form>
      <div class="advanced-hint">
        {{ uiText('Start Now 可以绕过 gpuq 的“已有任务声明占卡”锁。打开 memory only 时，后端只按实时显存阈值放行，适合已有轻量进程占用低显存但 GPU util 偏高的情况。') }}
      </div>
      <template #footer>
        <el-button @click="showStart = false">{{ uiText('Cancel') }}</el-button>
        <el-button type="success" @click="confirmStart" :loading="starting">{{ uiText('Start') }}</el-button>
      </template>
    </el-dialog>

    <!-- Tag Manager Dialog -->
    <el-dialog v-model="showTagManager" :title="uiText('Manage Tags')" width="600px">
      <div style="margin-bottom: 16px">
        <el-button type="primary" size="small" @click="showNewTag = true">
          <el-icon style="margin-right:4px"><Plus /></el-icon> {{ uiText('New Tag') }}
        </el-button>
      </div>

      <!-- New tag form (inline) -->
      <div v-if="showNewTag" class="tag-form-inline">
        <el-input v-model="newTag.name" :placeholder="uiText('Tag name')" size="small" style="width: 120px" />
        <el-input v-model="newTag.description" :placeholder="uiText('Describe what this tag represents...')" size="small" style="flex:1" />
        <el-color-picker v-model="newTag.color" size="small" />
        <el-button type="primary" size="small" @click="handleCreateTag">{{ uiText('Save') }}</el-button>
        <el-button size="small" @click="showNewTag = false">{{ uiText('Cancel') }}</el-button>
      </div>

      <el-table :data="allTags" size="small" style="margin-top: 8px">
        <el-table-column :label="uiText('Color')" width="50">
          <template #default="{ row }">
            <span class="tag-dot-lg" :style="{ background: row.color }"></span>
          </template>
        </el-table-column>
        <el-table-column prop="name" :label="uiText('Name')" width="120" />
        <el-table-column prop="description" :label="uiText('Description')" min-width="200">
          <template #default="{ row }">
            <el-input
              v-if="editingTagId === row.id"
              v-model="editingTagDesc"
              size="small"
              @keyup.enter="saveTagEdit(row)"
              @blur="saveTagEdit(row)"
            />
            <span v-else class="tag-desc-text" @click="startTagEdit(row)">{{ row.description || uiText('(click to add description)') }}</span>
          </template>
        </el-table-column>
        <el-table-column :label="uiText('Jobs')" width="60">
          <template #default="{ row }">
            <span class="tag-job-count">{{ getTagJobCount(row.name) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="" width="80">
          <template #default="{ row }">
            <el-color-picker v-model="row.color" size="small" @change="saveTagColor(row)" />
          </template>
        </el-table-column>
        <el-table-column label="" width="50">
          <template #default="{ row }">
            <el-button size="small" text type="danger" @click="handleDeleteTag(row)"><el-icon><Delete /></el-icon></el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import {systemMessage,uiText,localeTag} from '@/stores/i18n'
import QueueOverview from '@/components/QueueOverview.vue'
import { ref, computed, onMounted, watch } from 'vue'
import { fetchJobs, addJob, cancelJob, retryJob, deleteJob, fetchServers, fetchTags, createTag, updateTag, deleteTag, startJob, pauseJob, resumeJob, stopJob } from '@/stores/api'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useRoute } from 'vue-router'
import axios from 'axios'

const servers = ref<any[]>([])
const allTags = ref<any[]>([])
const loading = ref(false)
const showAdd = ref(false)
const saving = ref(false)
const showTagManager = ref(false)
const showNewTag = ref(false)
const editingTagId = ref<number | null>(null)
const editingTagDesc = ref('')
const showStart = ref(false)
const starting = ref(false)
const startTarget = ref<any | null>(null)
const startForm = ref({
  force_overlap: true,
  soft_gpu_overlap: false,
  ignore_gpu_util: true,
  idle_util_threshold: 20,
  idle_mem_threshold_mb: 10000,
})
const admissionPolicy = ref({
  admission_force_overlap: false,
  admission_ignore_gpu_util: false,
  admission_idle_util_threshold: 5,
  admission_idle_mem_threshold_mb: 2000,
  admission_idle_streak_required: 3,
})

// Filters
const route = useRoute()
const multiStatus = ref(typeof route.query.status === 'string' ? route.query.status : '')
const filterServer = ref('')
const filterTag = ref('')
const searchText = ref('')
let searchTimer: any = null

// Sort
const sortField = ref('id')
const sortOrder = ref<'asc' | 'desc'>('desc')

const serverNames = computed(() => servers.value.map((s: any) => s.name))

const statusOptions = computed(() => {
  const counts: Record<string, number> = {}
  for (const j of rawJobs.value) {
    counts[j.status] = (counts[j.status] || 0) + 1
  }
  return [
    { label: uiText('全部'), value: '', count: rawJobs.value.length },
    { label: uiText('待调度'), value: 'queued', count: counts['queued'] || 0 },
    { label: uiText('运行中'), value: 'running', count: counts['running'] || 0 },
    { label: uiText('已完成'), value: 'completed', count: counts['completed'] || 0 },
    { label: uiText('完成有警告'), value: 'completed_with_warnings', count: counts['completed_with_warnings'] || 0 },
    { label: uiText('失败'), value: 'failed', count: counts['failed'] || 0 },
    { label: uiText('失联'), value: 'lost', count: counts['lost'] || 0 },
    { label: uiText('已取消'), value: 'canceled', count: counts['canceled'] || 0 },
  ]
})

const defaultForm = () => ({
  name: '', server_name: '', command: '', cwd: '', conda_env: '', gpus: '', queue: 'default', io_resource: '', priority: 0,
  placement_mode: 'auto', gpu_count: 1, cpu_only: false, gpu_type: '', min_gpu_memory_mb: 0,
  allowed_servers: '', excluded_servers: '', require_contiguous: false,
  conda_policy: 'existing', conda_source_server: '', verify_imports: '',
  description: '', notes: '', tags: [] as string[], soft_gpu_overlap: false,
  scheduled_after: '', launch_hold_s: undefined as number | undefined,
  idle_util_threshold: undefined as number | undefined,
  idle_mem_threshold_mb: undefined as number | undefined,
  idle_streak_required: undefined as number | undefined,
})
const form = ref(defaultForm())
function hostScope(row:any){
 if(row.placement_mode!=='auto')return uiText('只允许一台 · ')+(row.requested_server||row.server_name)
 let names=row.allowed_servers
 if(typeof names==='string'){try{names=JSON.parse(names)}catch{names=names.split(',')}}
 return names?.length?(names.length===1?uiText('只允许一台'):uiText('可选 ')+names.length+uiText(' 台'))+' · '+names.join('、'):uiText('全部主机（受排除条件限制）')
}
const placementOptions = computed(() => [
  { label: uiText('Auto select'), value: 'auto' },
  { label: uiText('Pin server'), value: 'pinned' },
])

const newTag = ref({ name: '', description: '', color: '#58a6ff' })

// Raw data from server (filtered by server/tag/search, but NOT by status — for pill counts)
const rawJobs = ref<any[]>([])

// The displayed jobs: client-side status filter
const jobs = computed(() => {
  if (!multiStatus.value) return rawJobs.value
  return rawJobs.value.filter((j: any) => j.status === multiStatus.value)
})

async function load() {
  loading.value = true
  try {
    const params: any = {}
    // Don't send status to API — we filter client-side for pill counts
    if (filterServer.value) params.server = filterServer.value
    if (filterTag.value) params.tag = filterTag.value
    if (searchText.value) params.search = searchText.value
    params.sort = sortField.value
    params.order = sortOrder.value
    const res = await fetchJobs(params)
    rawJobs.value = res.data
  } finally {
    loading.value = false
  }
}

function onSearchInput() {
  if (searchTimer) clearTimeout(searchTimer)
  searchTimer = setTimeout(load, 300)
}

function toggleOrder() {
  sortOrder.value = sortOrder.value === 'asc' ? 'desc' : 'asc'
  load()
}

function onTableSort({ prop, order }: any) {
  if (prop) sortField.value = prop
  sortOrder.value = order === 'descending' ? 'desc' : 'asc'
  load()
}

function formatTime(t: string | null) {
  if (!t) return '-'
  return new Date(t).toLocaleString(localeTag.value)
}

function duration(started: string | null, finished: string | null, status: string) {
  if (!started) return '-'
  const end = finished ? new Date(finished) : (status === 'running' ? new Date() : null)
  if (!end) return '-'
  const ms = end.getTime() - new Date(started).getTime()
  if (ms < 0) return '-'
  const s = Math.floor(ms / 1000)
  if (s < 60) return `${s}s`
  const m = Math.floor(s / 60)
  const rs = s % 60
  if (m < 60) return `${m}m${rs}s`
  const h = Math.floor(m / 60)
  const rm = m % 60
  return `${h}h${rm}m`
}

function durationShort(seconds: number | null | undefined) {
  if (seconds == null) return '-'
  const value = Math.max(0, Math.floor(Number(seconds)))
  if (value < 60) return `${value}s`
  if (value < 3600) return `${Math.floor(value / 60)}m`
  if (value < 86400) return `${Math.floor(value / 3600)}h`
  return `${Math.floor(value / 86400)}d`
}

function getTagJobCount(tagName: string) {
  return rawJobs.value.filter((j: any) => j.tags?.some((t: any) => t.name === tagName)).length
}

function statusCount(status: string) {
  return rawJobs.value.filter((j: any) => j.status === status).length
}

function waitDetails(reason: any) {
  if (!reason) return ''
  const details = Array.isArray(reason.details) && reason.details.length ? reason.details.map(systemMessage).join('; ') : systemMessage(reason.message)
  const th = reason.thresholds
    ? `\nthresholds: util<=${reason.thresholds.util}%, mem<=${reason.thresholds.mem_mb}MB, streak=${reason.thresholds.streak}`
    : ''
  return `${details || ''}${th}`
}

async function loadServers() {
  const res = await fetchServers()
  servers.value = res.data
}

async function loadTags() {
  try {
    const res = await fetchTags()
    allTags.value = res.data
  } catch { /* ignore */ }
}

async function loadAdmissionPolicy() {
  try {
    const res = await axios.get('/api/settings')
    admissionPolicy.value = {
      admission_force_overlap: !!res.data.admission_force_overlap,
      admission_ignore_gpu_util: !!res.data.admission_ignore_gpu_util,
      admission_idle_util_threshold: res.data.admission_idle_util_threshold ?? 5,
      admission_idle_mem_threshold_mb: res.data.admission_idle_mem_threshold_mb ?? 2000,
      admission_idle_streak_required: res.data.admission_idle_streak_required ?? 3,
    }
  } catch { /* keep defaults */ }
}

async function handleAddJob() {
  saving.value = true
  try {
    const payload: any = { ...form.value }
    if (payload.placement_mode === 'auto') {
      if (!String(payload.allowed_servers || '').trim()) { ElMessage.warning(uiText('请明确填写允许的服务器')); return }
      payload.server_name = ''
      payload.gpus = ''
      payload.cpu_only = false
    } else if (payload.cpu_only) {
      payload.gpus = ''
      payload.gpu_count = 0
    }
    if (payload.soft_gpu_overlap) {
      payload.notes = `${payload.notes || ''}\nsoft_gpu_overlap=1`.trim()
    }
    delete payload.soft_gpu_overlap
    await addJob(payload)
    ElMessage.success(uiText('Job added'))
    showAdd.value = false
    form.value = defaultForm()
    load()
  } catch (e: any) {
    ElMessage.error(e.response?.data?.error || uiText('Add failed'))
  } finally {
    saving.value = false
  }
}

function handleStart(row: any) {
  startTarget.value = row
  startForm.value = {
    force_overlap: admissionPolicy.value.admission_force_overlap,
    soft_gpu_overlap: false,
    ignore_gpu_util: admissionPolicy.value.admission_ignore_gpu_util,
    idle_util_threshold: admissionPolicy.value.admission_idle_util_threshold,
    idle_mem_threshold_mb: admissionPolicy.value.admission_idle_mem_threshold_mb,
  }
  showStart.value = true
}

async function confirmStart() {
  if (!startTarget.value) return
  starting.value = true
  try {
    const res = await startJob(startTarget.value.id, startForm.value)
    ElMessage.success(res.data.message || uiText('Job {0} started', startTarget.value.id))
    showStart.value = false
    load()
  } catch (e: any) {
    ElMessage.error(e.response?.data?.message || e.response?.data?.error || uiText('Start rejected'))
  } finally {
    starting.value = false
  }
}

async function handlePause(row: any) {
  try {
    await pauseJob(row.id)
    ElMessage.success(uiText('Job {0} paused', row.id))
    load()
  } catch (e: any) {
    ElMessage.error(e.response?.data?.error || uiText('Pause failed'))
  }
}

async function handleResume(row: any) {
  try {
    await resumeJob(row.id)
    ElMessage.success(uiText('Job {0} resumed', row.id))
    load()
  } catch (e: any) {
    ElMessage.error(e.response?.data?.error || uiText('Resume failed'))
  }
}

async function handleCancel(row: any) {
  try {
    await cancelJob(row.id)
    ElMessage.success(uiText('Job {0} canceled', row.id))
    load()
  } catch (e: any) {
    ElMessage.error(e.response?.data?.error || uiText('Cancel failed'))
  }
}

async function handleStop(row: any) {
  try {
    await ElMessageBox.confirm(uiText('Stop job {0}? Running jobs will have their screen session terminated.', row.id), uiText('Confirm'))
    await stopJob(row.id)
    ElMessage.success(uiText('Job {0} stopped', row.id))
    load()
  } catch (e: any) {
    if (e !== 'cancel') ElMessage.error(e.response?.data?.error || uiText('Stop failed'))
  }
}

async function handleRetry(row: any) {
  try {
    await retryJob(row.id)
    ElMessage.success(uiText('Job {0} requeued', row.id))
    load()
  } catch (e: any) {
    ElMessage.error(e.response?.data?.error || uiText('Retry failed'))
  }
}

async function handleDelete(row: any) {
  try {
    await ElMessageBox.confirm(uiText('Delete job {0}?', row.id), uiText('Confirm'))
    await deleteJob(row.id)
    ElMessage.success(uiText('Deleted'))
    load()
  } catch {}
}

// Tag management
async function handleCreateTag() {
  if (!newTag.value.name.trim()) { ElMessage.warning(uiText('Tag name required')); return }
  try {
    await createTag(newTag.value)
    ElMessage.success(uiText('Tag created'))
    newTag.value = { name: '', description: '', color: '#58a6ff' }
    showNewTag.value = false
    loadTags()
  } catch (e: any) {
    ElMessage.error(e.response?.data?.error || uiText('Create failed'))
  }
}

function startTagEdit(tag: any) {
  editingTagId.value = tag.id
  editingTagDesc.value = tag.description || ''
}

async function saveTagEdit(tag: any) {
  if (editingTagId.value !== tag.id) return
  try {
    await updateTag(tag.id, { description: editingTagDesc.value })
    tag.description = editingTagDesc.value
  } catch (e: any) {
    ElMessage.error(uiText('Update failed'))
  }
  editingTagId.value = null
}

async function saveTagColor(tag: any) {
  try {
    await updateTag(tag.id, { color: tag.color })
  } catch { ElMessage.error(uiText('Update failed')) }
}

async function handleDeleteTag(tag: any) {
  try {
    await ElMessageBox.confirm(uiText('Delete tag "{0}"?', tag.name), uiText('Confirm'))
    await deleteTag(tag.id)
    ElMessage.success(uiText('Tag deleted'))
    loadTags()
  } catch {}
}

// Reload on filter changes (multiStatus is client-side, no API call needed)
watch([filterServer, filterTag], load)
onMounted(() => { load(); loadServers(); loadTags(); loadAdmissionPolicy() })
</script>

<style scoped>
.jobs-page {
  position: relative;
}

.pool-header{display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;margin-bottom:20px}
.pool-header h2{margin:0;font-size:clamp(24px,2.1vw,32px);line-height:1.24;letter-spacing:-.035em}
.page-subtitle{display:block;margin-top:5px;font-size:13px;color:var(--mute)}
.hero-actions,.toolbar-right,.status-pills{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.hero-actions .el-button{margin:0}.hero-actions .el-icon{margin-right:6px}
.toolbar{padding:0;margin:0 0 14px;overflow:hidden}
.toolbar-left,.toolbar-right{padding:12px 14px}
.toolbar-left{border-bottom:1px solid var(--line)}
.status-pills{gap:4px}.status-pill{display:inline-flex;align-items:center;gap:6px;padding:5px 9px;border:1px solid transparent;border-radius:5px;background:transparent;color:var(--mute);font-size:13px;cursor:pointer}
.status-pill:hover,.status-pill.active{color:var(--accent);background:var(--raised);border-color:var(--line)}
.pill-count{min-width:17px;text-align:center;font:11px/17px var(--mono);background:var(--raised);border-radius:4px}
.table-card{overflow:hidden}.table-card :deep(.el-table-fixed-column--right){background:var(--surface)}
.status-badge {
  display: inline-block;
  padding: 2px 7px;
  border-radius: 8px;
  font-size: 13px;
  font-weight: 650;
}
.badge-queued { background: #fef3c7; color: #92400e; }
.badge-running { background: #dcfce7; color: #166534; }
.badge-completed { background: #dbeafe; color: #1e40af; }
.badge-completed_with_warnings { background: #fef3c7; color: #92400e; }
.badge-failed { background: #fee2e2; color: #991b1b; }
.badge-lost { background: #fee2e2; color: #991b1b; }
.badge-canceled { background: #f3f4f6; color: #6b7280; }

/* Tags in table */
.tag-list { display: flex; flex-wrap: wrap; gap: 3px; }
.job-tag { cursor: pointer; font-size: 11px !important; padding: 0 6px !important; height: 20px !important; line-height: 20px !important; border: none !important; }
.no-tags { color: #d1d5db; font-size: 13px; }
.muted-dash { color: #cbd5e1; }

.wait-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  max-width: 188px;
  padding: 4px 8px;
  border-radius: 8px;
  font-size: 12px;
  font-weight: 850;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  border: 1px solid transparent;
}
.wait-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  flex: 0 0 auto;
  background: currentColor;
}
.wait-blocked {
  background: #fff1f2;
  border-color: #fecdd3;
  color: #be123c;
}
.wait-waiting,
.wait-scheduled {
  background: #fff7ed;
  border-color: #fed7aa;
  color: #c2410c;
}
.wait-ready {
  background: #ecfdf5;
  border-color: #a7f3d0;
  color: #047857;
}

.action-row {
  display: flex;
  align-items: center;
  gap: 2px;
  flex-wrap: wrap;
}
.action-row :deep(.el-button) {
  margin-left: 0 !important;
  padding: 4px 7px;
  font-weight: 800;
}
.action-row :deep(.el-icon) {
  margin-right: 3px;
}
.action-start {
  background: #ecfdf5 !important;
  color: #047857 !important;
}
.action-detail {
  color:var(--accent);
}

.start-summary {
  display: flex;
  gap: 12px;
  align-items: center;
  padding: 14px;
  margin-bottom: 14px;
  border-radius: 8px;
  background: var(--raised);
  border: 1px solid var(--line);
}
.start-icon {
  width: 40px;
  height: 40px;
  display: flex;
  align-items: center;
  justify-content: center;
  border-radius: 8px;
  background: var(--accent);
  color: #fff;

}
.muted {
  margin-top: 3px;
  color: #64748b;
  font-size: 13px;
}
.advanced-hint {
  padding: 10px 12px;
  margin: 6px 0 14px;
  border-radius: 8px;
  background: #fff7ed;
  border: 1px solid #fed7aa;
  color: #7c2d12;
  line-height: 1.55;
  font-size: 13px;
}

.tag-dot { width: 8px; height: 8px; border-radius: 50%; display: inline-block; }
.tag-dot-lg { width: 14px; height: 14px; border-radius: 50%; display: inline-block; }

/* Tag manager */
.tag-form-inline { display: flex; gap: 8px; align-items: center; margin-bottom: 12px; }
.tag-desc-text { color: #6b7280; font-size: 13px; cursor: pointer; }
.tag-desc-text:hover { color: #3b82f6; }
.tag-job-count { color: #6b7280; font-size: 13px; }

@media(max-width:760px){
  .pool-header{align-items:flex-start}.toolbar-right{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr) auto}
  .toolbar-right :deep(.el-input),.toolbar-right :deep(.el-select){width:100%!important;min-width:0}
  .toolbar-right>:first-child{grid-column:1/-1}.toolbar-right>:nth-child(3){grid-column:2/-1}
  .table-card :deep(.el-table-fixed-column--right){position:static!important}
}
</style>
