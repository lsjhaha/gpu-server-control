<template>
  <div class="servers-page">
    <div class="page-header">
      <div>
        <div class="eyebrow">{{ uiText('Compute Fleet') }}</div>
        <h2>{{ uiText('服务器') }}</h2>
        <span class="page-subtitle">{{ uiText('管理服务器、SSH 连接和 GPU 探测。') }}</span>
      </div>
      <el-button class="add-btn" type="primary" @click="handleAdd">
        <el-icon style="margin-right:4px"><Plus /></el-icon> {{ uiText('Add Server') }}
      </el-button>
    </div>

    <div class="server-grid" v-loading="loading">
      <div v-for="row in servers" :key="row.id" class="server-card">
        <div class="server-card-top">
          <div class="server-title">
            <span class="status-dot" :class="row.status === 'online' ? 'dot-online' : 'dot-offline'"></span>
            <strong>{{ row.name }}</strong>
          </div>
          <el-tag :type="row.auth_type === 'key' ? 'success' : 'warning'" size="small" effect="plain">
            {{ uiText(row.auth_type) }}
          </el-tag>
          <el-tag v-if="row.jump_host" type="info" size="small" effect="plain">
            {{ uiText('via jump') }}
          </el-tag>
          <el-tag :type="row.schedule_enabled ? 'success' : 'info'" size="small" effect="plain">
            {{ row.schedule_enabled ? uiText('schedulable') : uiText('disabled') }}
          </el-tag>
        </div>
        <code class="host-code">{{ row.username }}@{{ row.host }}:{{ row.port }}</code>
        <code v-if="row.jump_host" class="host-code jump-code">
          jump {{ row.jump_username || row.username }}@{{ row.jump_host }}:{{ row.jump_port || 22 }}
        </code>
        <div class="server-meta">
          <div class="meta-block">
            <span class="meta-label">GPUs</span>
            <span class="meta-value">{{ row.gpu_count || '-' }}</span>
          </div>
          <div class="meta-block">
            <span class="meta-label">{{ uiText('Status') }}</span>
            <span class="meta-value">{{ uiText(row.status) }}</span>
          </div>
          <div class="meta-block conda-block">
            <span class="meta-label">Conda</span>
            <span class="meta-value small conda-path" :title="row.conda_path || '-'">{{ row.conda_path || '-' }}</span>
          </div>
        </div>
        <div class="server-actions">
          <el-button size="small" text type="primary" @click="handleTest(row)"><el-icon><Connection /></el-icon>{{ uiText('Test') }}</el-button>
          <el-button size="small" text type="success" @click="handleGpu(row)"><el-icon><DataLine /></el-icon>GPU</el-button>
          <el-button size="small" text @click="handleEdit(row)"><el-icon><Edit /></el-icon>{{ uiText('Edit') }}</el-button>
          <el-button size="small" text type="danger" @click="handleDelete(row)"><el-icon><Delete /></el-icon>{{ uiText('Del') }}</el-button>
        </div>
      </div>
    </div>

    <!-- GPU dialog -->
    <el-dialog v-model="showGpu" :title="uiText('GPU Status: {0}', gpuServer?.name)" width="520px" class="gpu-dialog">
      <div v-if="gpuLoading" v-loading="true" style="height: 100px"></div>
      <div v-else>
        <div v-for="g in gpuData" :key="g.gpu_index" class="gpu-card-dialog">
          <div class="gpu-row-dialog">
            <span class="gpu-id-dialog">GPU {{ g.gpu_index }}</span>
            <span class="gpu-name-dialog">{{ g.name }}</span>
            <div class="gpu-bar-dialog-wrap">
              <div class="gpu-bar-dialog" :style="{ width: memPercent(g) + '%', background: memColor(memPercent(g)) }"></div>
            </div>
            <span class="gpu-mem-dialog">{{ g.mem_used }}/{{ g.mem_total }}MB</span>
            <span class="gpu-util-dialog">{{ g.util }}%</span>
          </div>
          <div v-if="g.processes && g.processes.length" class="gpu-procs-dialog">
            <el-tooltip
              v-for="p in g.processes"
              :key="p.pid + '-' + (p.used_memory || 0)"
              placement="top"
              :content="p.cmd || p.process_name"
            >
              <span class="proc-chip-dialog" :class="{owned: p.job_id}">
                {{ p.display_user || p.user || 'unknown' }} · PID {{ p.pid }} <span v-if="p.job_id">#{{ p.job_id }}</span>
                <b>{{ p.used_memory || '?' }}MB</b>
              </span>
            </el-tooltip>
          </div>
        </div>
        <el-empty v-if="gpuData.length === 0" :description="uiText('No GPU data')" />
      </div>
    </el-dialog>

    <!-- Add/Edit dialog -->
    <el-dialog v-model="showAdd" :title="editing ? uiText('Edit Server') : uiText('Add Server')" width="620px">
      <el-form :model="form" label-width="100px">
        <el-form-item :label="uiText('Name')" required>
          <el-input v-model="form.name" :placeholder="uiText('e.g. gpu-server-1')" />
        </el-form-item>
        <el-form-item :label="uiText('Host')" required>
          <el-input v-model="form.host" :placeholder="uiText('e.g. 192.168.1.100')" />
        </el-form-item>
        <el-form-item :label="uiText('Port')">
          <el-input-number v-model="form.port" :min="1" :max="65535" />
        </el-form-item>
        <el-form-item :label="uiText('Username')" required>
          <el-input v-model="form.username" :placeholder="uiText('e.g. root')" />
        </el-form-item>
        <el-form-item :label="uiText('Auth Type')">
          <el-radio-group v-model="form.auth_type">
            <el-radio value="key">{{ uiText('SSH Key') }}</el-radio>
            <el-radio value="password">{{ uiText('Password') }}</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item :label="uiText('Password')" v-if="form.auth_type === 'password'">
          <el-input v-model="form.password" type="password" show-password />
        </el-form-item>
        <el-divider content-position="left">{{ uiText('Jump Host') }}</el-divider>
        <el-form-item :label="uiText('Jump Host')">
          <el-input v-model="form.jump_host" :placeholder="uiText('empty for direct SSH')" />
        </el-form-item>
        <el-form-item :label="uiText('Jump Port')" v-if="form.jump_host">
          <el-input-number v-model="form.jump_port" :min="1" :max="65535" />
        </el-form-item>
        <el-form-item :label="uiText('Jump User')" v-if="form.jump_host">
          <el-input v-model="form.jump_username" :placeholder="uiText('defaults to server username')" />
        </el-form-item>
        <el-form-item :label="uiText('Jump Auth')" v-if="form.jump_host">
          <el-radio-group v-model="form.jump_auth_type">
            <el-radio value="key">{{ uiText('SSH Key') }}</el-radio>
            <el-radio value="password">{{ uiText('Password') }}</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item :label="uiText('Jump Pass')" v-if="form.jump_host && form.jump_auth_type === 'password'">
          <el-input v-model="form.jump_password" type="password" show-password />
        </el-form-item>
        <el-form-item :label="uiText('Conda Path')">
          <el-input v-model="form.conda_path" :placeholder="uiText('e.g. /opt/conda')" />
        </el-form-item>
        <el-form-item :label="uiText('Scheduling')">
          <el-switch v-model="form.schedule_enabled" :active-text="uiText('Enabled')" :inactive-text="uiText('Disabled')" />
        </el-form-item>
        <el-form-item :label="uiText('Labels')">
          <el-input v-model="form.labels" placeholder="a100,high-memory,preferred" />
        </el-form-item>
        <el-form-item :label="uiText('Pack directory')">
          <el-input v-model="form.shared_pack_dir" :placeholder="uiText('server-visible shared archive path')" />
        </el-form-item>
        <el-form-item :label="uiText('Path mappings')">
          <el-input v-model="form.path_mappings" type="textarea" :rows="3" placeholder='{"/shared/projects":"/data/projects"}' />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="showAdd = false">{{ uiText('Cancel') }}</el-button>
        <el-button type="primary" @click="handleSave" :loading="saving">{{ uiText('Save') }}</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import {uiText} from '@/stores/i18n'
import { ref, onMounted } from 'vue'
import { fetchServers, addServer, updateServer, deleteServer, testConnection, fetchServerGpu } from '@/stores/api'
import { ElMessage, ElMessageBox } from 'element-plus'

const servers = ref<any[]>([])
const loading = ref(false)
const showAdd = ref(false)
const editing = ref<any>(null)
const saving = ref(false)
const showGpu = ref(false)
const gpuServer = ref<any>(null)
const gpuData = ref<any[]>([])
const gpuLoading = ref(false)

const defaultForm = () => ({
  name: '',
  host: '',
  port: 22,
  username: 'root',
  auth_type: 'key',
  password: '',
  jump_host: '',
  jump_port: 22,
  jump_username: '',
  jump_auth_type: 'key',
  jump_password: '',
  conda_path: '',
  schedule_enabled: true,
  labels: '',
  shared_pack_dir: '',
  path_mappings: '{}',
})
const form = ref(defaultForm())

async function load() {
  loading.value = true
  try {
    const res = await fetchServers()
    servers.value = res.data
  } finally {
    loading.value = false
  }
}

async function handleSave() {
  saving.value = true
  try {
    let serverId: number
    if (editing.value) {
      const res = await updateServer(editing.value.id, form.value)
      serverId = res.data.id
      ElMessage.success(uiText('Server updated'))
    } else {
      const res = await addServer(form.value)
      serverId = res.data.id
      ElMessage.success(uiText('Server added'))
    }
    showAdd.value = false
    editing.value = null
    form.value = defaultForm()
    await load()
    try {
      const gpuRes = await fetchServerGpu(serverId)
      if (Array.isArray(gpuRes.data) && gpuRes.data.length > 0) {
        await updateServer(serverId, { gpu_count: gpuRes.data.length })
        await load()
      }
    } catch {}
  } catch (e: any) {
    ElMessage.error(e.response?.data?.error || uiText('Save failed'))
  } finally {
    saving.value = false
  }
}

function handleAdd() {
  editing.value = null
  form.value = defaultForm()
  showAdd.value = true
}

function handleEdit(row: any) {
  editing.value = row
  form.value = { ...defaultForm(), ...row, password: '', jump_password: '' }
  showAdd.value = true
}

async function handleDelete(row: any) {
  try {
    await ElMessageBox.confirm(uiText('Delete server "{0}"?', row.name), uiText('Confirm'))
    await deleteServer(row.id)
    ElMessage.success(uiText('Deleted'))
    load()
  } catch {}
}

async function handleTest(row: any) {
  try {
    const res = await testConnection(row.id)
    if (res.data.ok) {
      ElMessage.success(uiText(res.data.message))
      try {
        const gpuRes = await fetchServerGpu(row.id)
        if (Array.isArray(gpuRes.data) && gpuRes.data.length > 0) {
          await updateServer(row.id, { gpu_count: gpuRes.data.length })
          await load()
        }
      } catch {}
    } else {
      ElMessage.error(res.data.message)
    }
    load()
  } catch (e: any) {
    ElMessage.error(uiText('Test failed'))
  }
}

async function handleGpu(row: any) {
  gpuServer.value = row
  showGpu.value = true
  gpuLoading.value = true
  try {
    const res = await fetchServerGpu(row.id)
    gpuData.value = res.data
  } catch (e: any) {
    gpuData.value = []
    ElMessage.error(e.response?.data?.error || uiText('Failed to fetch GPU info'))
  } finally {
    gpuLoading.value = false
  }
}

function memPercent(gpu: any) {
  if (!gpu.mem_total) return 0
  return Math.round((gpu.mem_used / gpu.mem_total) * 100)
}
function memColor(pct: number) {
  if (pct >= 90) return '#da3633'
  if (pct >= 70) return '#d29922'
  if (pct >= 30) return '#58a6ff'
  return '#484f58'
}

onMounted(load)
</script>

<style scoped>
.page-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 18px;
  padding: 22px;
  border-radius: 8px;
  border: 1px solid rgba(255,255,255,0.72);
  background:
    linear-gradient(90deg, rgba(167, 139, 250, 0.20), transparent 38%),
    linear-gradient(120deg, rgba(45, 212, 191, 0.20), transparent 58%),
    linear-gradient(135deg, rgba(255,255,255,0.94), rgba(255,255,255,0.66));
  box-shadow: 0 18px 48px rgba(15, 23, 42, 0.08);
}
.eyebrow {
  color: #7c3aed;
  font-size: 12px;
  font-weight: 900;
  letter-spacing: 0.08em;
  text-transform: uppercase;
}
.page-header h2 { margin-top: 4px; font-size: 32px; line-height: 1.05; font-weight: 900; color: #172033; }
.page-subtitle { color: #64748b; font-size: 15px; display: inline-block; margin-top: 7px; }
.add-btn {
  border: 0 !important;
  background: linear-gradient(135deg, #8b5cf6, #06b6d4) !important;
  box-shadow: 0 12px 24px rgba(124, 58, 237, 0.20);
  font-weight: 800;
}

.server-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(320px, 1fr));
  gap: 14px;
}

.server-card {
  background: rgba(255,255,255,0.84);
  border-radius: 8px;
  border: 1px solid rgba(255,255,255,0.74);
  padding: 16px;
  box-shadow: 0 14px 34px rgba(15,23,42,0.07);
}
.server-card-top {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
}
.server-title {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 18px;
  color: #172033;
}

.status-dot { width: 8px; height: 8px; border-radius: 50%; display: inline-block; }
.dot-online { background: #238636; box-shadow: 0 0 6px #23863688; }
.dot-offline { background: #da3633; }

.host-code {
  display: block;
  margin-top: 10px;
  background: #f8fafc;
  padding: 8px 10px;
  border-radius: 8px;
  font-size: 13px;
  color: #475569;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  max-width: 100%;
}
.jump-code {
  margin-top: 6px;
  color: #64748b;
}

.server-meta {
  display: grid;
  grid-template-columns: 64px 78px minmax(0, 1fr);
  gap: 10px;
  margin-top: 14px;
}
.meta-block {
  min-width: 0;
}
.meta-label {
  display: block;
  color: #94a3b8;
  font-size: 11px;
  font-weight: 800;
  text-transform: uppercase;
}
.meta-value {
  display: block;
  color: #334155;
  font-size: 14px;
  font-weight: 800;
  margin-top: 3px;
}
.meta-value.small {
  font-family: monospace;
  font-size: 12px;
}
.conda-block {
  min-width: 0;
}
.conda-path {
  max-width: 100%;
  overflow: hidden;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow-wrap: anywhere;
  word-break: break-word;
  line-height: 1.35;
}
.server-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
  margin-top: 14px;
  padding-top: 10px;
  border-top: 1px solid rgba(226,232,240,0.78);
}
.server-actions :deep(.el-button) {
  margin-left: 0 !important;
  font-weight: 800;
}
.server-actions :deep(.el-icon) {
  margin-right: 3px;
}

/* GPU dialog */
.gpu-card-dialog { padding: 10px 0; border-bottom: 1px dashed rgba(226, 232, 240, 0.85); }
.gpu-card-dialog:last-child { border-bottom: 0; }
.gpu-row-dialog { display: flex; align-items: center; gap: 10px; }
.gpu-id-dialog { width: 60px; font-weight: 700; font-size: 15px; color: #374151; }
.gpu-name-dialog { width: 110px; font-size: 13px; color: #6b7280; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.gpu-bar-dialog-wrap { flex: 1; height: 14px; background: #f3f4f6; border-radius: 7px; overflow: hidden; }
.gpu-bar-dialog { height: 100%; border-radius: 7px; transition: width 0.5s; }
.gpu-mem-dialog { width: 100px; text-align: right; font-size: 14px; font-weight: 600; color: #374151; }
.gpu-util-dialog { width: 50px; text-align: right; font-size: 13px; color: #6b7280; }
.gpu-procs-dialog { margin: 7px 0 0 70px; display: flex; flex-wrap: wrap; gap: 6px; }
.proc-chip-dialog {
  max-width: 180px;
  display: inline-flex;
  gap: 5px;
  padding: 3px 7px;
  border-radius: 8px;
  background: linear-gradient(135deg, #ecfdf5, #ecfeff);
  border: 1px solid rgba(20, 184, 166, 0.24);
  color: #047857;
  font-size: 11px;
  font-weight: 800;
  white-space: nowrap;
}
.proc-chip-dialog{background:#eff1ef;color:#3e4e45}.proc-chip-dialog.owned{background:#d9efdc;color:#115b3a}
</style>
