<template>
  <div>
    <div class="page-header">
      <div>
        <h2>{{ uiText('Conda 环境迁移') }}</h2>
        <span class="page-subtitle">{{ uiText('通过共享存储打包、迁移并验证环境。') }}</span>
      </div>
    </div>

    <div class="info-card migration-card">
      <div class="info-title">{{ uiText('Verified Migration') }}</div>
      <el-form :model="migrationForm" label-width="110px">
        <el-row :gutter="12">
          <el-col :xs="24" :sm="12" :md="6">
            <el-form-item :label="uiText('Source')" required>
              <el-select v-model="migrationForm.source_server" :placeholder="uiText('Reference server')" style="width:100%">
                <el-option v-for="s in servers" :key="s.name" :label="s.name" :value="s.name" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :xs="24" :sm="12" :md="6">
            <el-form-item :label="uiText('Target')" required>
              <el-select v-model="migrationForm.target_server" :placeholder="uiText('Target server')" style="width:100%">
                <el-option v-for="s in servers" :key="s.name" :label="s.name" :value="s.name" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :xs="24" :sm="12" :md="6">
            <el-form-item :label="uiText('Environment')" required>
              <el-input v-model="migrationForm.env_name" :placeholder="uiText('environment name')" />
            </el-form-item>
          </el-col>
          <el-col :xs="24" :sm="12" :md="6">
            <el-form-item :label="uiText('Verify imports')">
              <el-input v-model="migrationForm.verify_imports" placeholder="torch,transformers" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-form-item>
          <el-button type="primary" @click="startMigration" :loading="migrationStarting">
            <el-icon style="margin-right:4px"><Promotion /></el-icon> {{ uiText('Start migration') }}
          </el-button>
        </el-form-item>
      </el-form>
    </div>

    <el-row :gutter="16" class="transfer-row">
      <!-- Pack -->
      <el-col :xs="24" :md="12" class="transfer-column">
        <div class="info-card">
          <div class="info-title">{{ uiText('Pack Environment') }}</div>
          <el-form :model="packForm" label-width="100px">
            <el-form-item :label="uiText('Source Server')">
              <el-select v-model="packForm.server" :placeholder="uiText('Select server')" style="width:100%" @change="loadEnvs">
                <el-option v-for="s in servers" :key="s.name" :label="`${s.name} (${s.host})`" :value="s.name" />
              </el-select>
            </el-form-item>
            <el-form-item :label="uiText('Env Name')">
              <el-select v-model="packForm.env_name" :placeholder="uiText('Select environment')" style="width:100%" :loading="envLoading">
                <el-option v-for="e in envs" :key="e.name" :label="e.name" :value="e.name" />
              </el-select>
            </el-form-item>
            <el-form-item>
              <el-button type="primary" @click="handlePack" :loading="packing">
                <el-icon style="margin-right:4px"><Upload /></el-icon> {{ uiText('Pack') }}
              </el-button>
            </el-form-item>
          </el-form>
        </div>
      </el-col>

      <!-- Unpack -->
      <el-col :xs="24" :md="12" class="transfer-column">
        <div class="info-card">
          <div class="info-title">{{ uiText('Unpack Environment') }}</div>
          <el-form :model="unpackForm" label-width="100px">
            <el-form-item :label="uiText('Target Server')">
              <el-select v-model="unpackForm.server" :placeholder="uiText('Select server')" style="width:100%">
                <el-option v-for="s in servers" :key="s.name" :label="`${s.name} (${s.host})`" :value="s.name" />
              </el-select>
            </el-form-item>
            <el-form-item :label="uiText('Archive')">
              <el-select v-model="unpackForm.archive" :placeholder="uiText('Select archive')" style="width:100%">
                <el-option v-for="a in archives" :key="a.name" :label="`${a.name} (${a.size_mb}MB)`" :value="a.name" />
              </el-select>
            </el-form-item>
            <el-form-item :label="uiText('Target Path')">
              <el-input v-model="unpackForm.target_path" :placeholder="uiText('留空=自动 (conda_base/envs/env_name)')" />
            </el-form-item>
            <el-form-item>
              <el-button type="success" @click="handleUnpack" :loading="unpacking">
                <el-icon style="margin-right:4px"><Download /></el-icon> {{ uiText('Unpack') }}
              </el-button>
            </el-form-item>
          </el-form>
        </div>
      </el-col>
    </el-row>

    <div class="info-card" style="margin-top:16px">
      <div class="info-title">{{ uiText('Migration Tasks') }}</div>
      <el-table :data="migrations" stripe size="small" :empty-text="uiText('No migrations')">
        <el-table-column prop="id" label="ID" width="60" />
        <el-table-column prop="env_name" :label="uiText('Environment')" min-width="130" />
        <el-table-column :label="uiText('Route')" min-width="160">
          <template #default="{ row }">{{ row.source_server }} -> {{ row.target_server }}</template>
        </el-table-column>
        <el-table-column prop="stage" :label="uiText('Stage')" width="110" />
        <el-table-column prop="status" :label="uiText('Status')" width="100" />
        <el-table-column prop="message" :label="uiText('Message')" min-width="240" show-overflow-tooltip />
      </el-table>
    </div>

    <!-- Archives list -->
    <div class="info-card" style="margin-top:16px">
      <div class="info-title">{{ uiText('Archives in Shared Storage') }}</div>
      <div class="info-subtitle archive-path" style="margin-bottom:12px;color:var(--mute);font-size:13px">
        {{ archivePath || uiText('Shared archive path unavailable') }}
      </div>
      <el-table :data="archives" stripe size="small" :empty-text="uiText('No archives found')">
        <el-table-column prop="name" :label="uiText('Archive Name')" min-width="250" />
        <el-table-column prop="size_mb" :label="uiText('Size (MB)')" width="120" />
        <el-table-column prop="modified" :label="uiText('Modified')" width="160" />
      </el-table>
    </div>
  </div>
</template>

<script setup lang="ts">
import {uiText} from '@/stores/i18n'
import { ref, onMounted, onUnmounted } from 'vue'
import axios from 'axios'
import { fetchServers } from '@/stores/api'
import { ElMessage } from 'element-plus'

const servers = ref<any[]>([])
const envs = ref<any[]>([])
const archives = ref<any[]>([])
const archivePath = ref('')
const envLoading = ref(false)
const packing = ref(false)
const unpacking = ref(false)
const migrations = ref<any[]>([])
const migrationStarting = ref(false)
let migrationTimer: any = null

const packForm = ref({ server: '', env_name: '' })
const unpackForm = ref({ server: '', archive: '', target_path: '' })
const migrationForm = ref({ source_server: '', target_server: '', env_name: '', verify_imports: '' })

async function loadServers() {
  const res = await fetchServers()
  servers.value = res.data
}

async function loadEnvs() {
  if (!packForm.value.server) return
  envLoading.value = true
  try {
    const res = await axios.get(`/api/conda/list?server=${packForm.value.server}`)
    envs.value = res.data.envs
  } catch (e: any) {
    ElMessage.error(e.response?.data?.error || uiText('Failed to list envs'))
    envs.value = []
  } finally {
    envLoading.value = false
  }
}

async function loadArchives() {
  try {
    const res = await axios.get('/api/conda/archives?include_path=1')
    if (Array.isArray(res.data)) {
      archives.value = res.data
      archivePath.value = ''
    } else {
      archives.value = res.data.archives || []
      archivePath.value = res.data.path || ''
    }
  } catch {}
}

async function loadMigrations() {
  try {
    const res = await axios.get('/api/conda/migrations')
    migrations.value = res.data
  } catch {}
}

async function startMigration() {
  if (!migrationForm.value.source_server || !migrationForm.value.target_server || !migrationForm.value.env_name) {
    ElMessage.warning(uiText('Source, target, and environment are required'))
    return
  }
  migrationStarting.value = true
  try {
    const res = await axios.post('/api/conda/migrations', migrationForm.value)
    ElMessage.success(uiText('Migration #{0} started', res.data.id))
    loadMigrations()
  } catch (e: any) {
    ElMessage.error(e.response?.data?.error || uiText('Migration failed to start'))
  } finally {
    migrationStarting.value = false
  }
}

async function handlePack() {
  if (!packForm.value.server || !packForm.value.env_name) {
    ElMessage.warning(uiText('Select server and environment'))
    return
  }
  packing.value = true
  try {
    const res = await axios.post('/api/conda/pack', packForm.value)
    ElMessage.success(uiText('Packed: {0}', res.data.archive))
    loadArchives()
  } catch (e: any) {
    ElMessage.error(e.response?.data?.error || uiText('Pack failed'))
  } finally {
    packing.value = false
  }
}

async function handleUnpack() {
  if (!unpackForm.value.server || !unpackForm.value.archive) {
    ElMessage.warning(uiText('Select server and archive'))
    return
  }
  unpacking.value = true
  try {
    const res = await axios.post('/api/conda/unpack', unpackForm.value)
    ElMessage.success(uiText('Unpacked to {0}', res.data.target_path))
  } catch (e: any) {
    ElMessage.error(e.response?.data?.error || uiText('Unpack failed'))
  } finally {
    unpacking.value = false
  }
}

onMounted(() => {
  loadServers(); loadArchives(); loadMigrations()
  migrationTimer = setInterval(loadMigrations, 5000)
})
onUnmounted(() => { if (migrationTimer) clearInterval(migrationTimer) })
</script>

<style scoped>
.page-header { display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 20px; }
.page-header h2 { font-size: 26px; font-weight: 700; color: #1f2937; }
.page-subtitle { color: #6b7280; font-size: 15px; }
.info-card { background: #fff; border-radius: 12px; border: 1px solid #e5e7eb; padding: 18px 22px; }
.info-title { font-weight: 700; font-size: 17px; color: #1f2937; margin-bottom: 14px; }
.migration-card { margin-bottom: 16px; }
.archive-path { overflow-wrap: anywhere; }
@media (max-width: 991px) {
  .transfer-column + .transfer-column { margin-top: 16px; }
}
</style>
