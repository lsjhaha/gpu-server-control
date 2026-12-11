<template>
  <div class="settings-page">
    <div class="page-title">
      <div>
        <div class="eyebrow">Control Panel</div>
        <h2>设置</h2>
        <span class="page-subtitle">通知和全局 GPU 启动策略都放在这里。</span>
      </div>
    </div>

    <el-card class="settings-card">
      <template #header>Global GPU Admission</template>
      <div class="policy-hint">
        这里控制 queued job 何时可以启动。Start Now 也默认读取这组阈值；单个任务里旧的阈值字段只保留作兼容，不再作为主要控制面。
      </div>
      <el-form :model="form" label-width="180px">
        <el-form-item label="Ignore GPUQ lock">
          <el-switch
            v-model="form.admission_force_overlap"
            active-text="允许和已有 gpuq job 重叠"
            inactive-text="尊重任务占卡锁"
          />
        </el-form-item>
        <el-form-item label="调度策略"><el-select v-model="form.scheduler_mode"><el-option value="normal" label="Normal"/><el-option value="aggressive" label="Aggressive · 快速交接"/></el-select></el-form-item>
        <el-form-item label="Admission mode">
          <el-switch
            v-model="form.admission_ignore_gpu_util"
            active-text="只看显存"
            inactive-text="显存 + 利用率"
          />
        </el-form-item>
        <el-form-item label="Max GPU util %">
          <el-input-number v-model="form.admission_idle_util_threshold" :min="0" :max="100" :disabled="form.admission_ignore_gpu_util" />
        </el-form-item>
        <el-form-item label="Max GPU mem MB">
          <el-input-number v-model="form.admission_idle_mem_threshold_mb" :min="0" :max="100000" :step="500" />
        </el-form-item>
        <el-form-item label="Idle streak">
          <el-input-number v-model="form.admission_idle_streak_required" :min="1" :max="20" />
        </el-form-item>
      </el-form>
    </el-card>

    <el-card class="settings-card">
      <template #header>Queue &amp; I/O Concurrency</template>
      <div class="policy-hint">
        可按队列或共享数据资源限制同时运行数。留空表示无限制；例如 <code>{"den-infer": 8}</code>。
      </div>
      <el-form label-width="180px">
        <el-form-item label="Queue limits (JSON)">
          <el-input v-model="queueLimitsText" type="textarea" :rows="3" placeholder='{"default": 16}' />
        </el-form-item>
        <el-form-item label="I/O limits (JSON)">
          <el-input v-model="ioLimitsText" type="textarea" :rows="3" placeholder='{"den-dataset": 8}' />
        </el-form-item>
      </el-form>
    </el-card>

    <el-card class="settings-card">
      <template #header>DingTalk Notification</template>
      <el-form :model="form" label-width="140px">
        <el-form-item label="Webhook URL">
          <el-input v-model="form.dingtalk_webhook" placeholder="https://oapi.dingtalk.com/robot/send?access_token=..." />
        </el-form-item>
        <el-form-item label="Secret (加签)">
          <el-input v-model="form.dingtalk_secret" placeholder="SECxxx..." />
        </el-form-item>
        <el-form-item label="Notify on Complete">
          <el-switch v-model="form.notify_on_complete" />
        </el-form-item>
        <el-form-item label="Notify on Failure">
          <el-switch v-model="form.notify_on_failure" />
        </el-form-item>
        <el-form-item>
          <el-button type="primary" @click="handleSave" :loading="saving">Save</el-button>
          <el-button @click="handleTest" :loading="testing" :disabled="!form.dingtalk_webhook">Test</el-button>
        </el-form-item>
      </el-form>
    </el-card>
  </div>
</template>

<script setup lang="ts">
import { ref, onMounted } from 'vue'
import axios from 'axios'
import { ElMessage } from 'element-plus'

const form = ref({
  scheduler_mode: 'normal',
  dingtalk_webhook: '',
  dingtalk_secret: '',
  notify_on_complete: true,
  notify_on_failure: true,
  admission_ignore_gpu_util: false,
  admission_force_overlap: false,
  admission_idle_util_threshold: 5,
  admission_idle_mem_threshold_mb: 2000,
  admission_idle_streak_required: 3,
})
const saving = ref(false)
const testing = ref(false)
const queueLimitsText = ref('{}')
const ioLimitsText = ref('{}')

async function load() {
  const res = await axios.get('/api/settings')
  form.value = res.data
  queueLimitsText.value = JSON.stringify(res.data.queue_max_running || {}, null, 2)
  ioLimitsText.value = JSON.stringify(res.data.io_resource_limits || {}, null, 2)
}

async function handleSave() {
  saving.value = true
  try {
    const payload = {
      ...form.value,
      queue_max_running: JSON.parse(queueLimitsText.value || '{}'),
      io_resource_limits: JSON.parse(ioLimitsText.value || '{}'),
    }
    await axios.put('/api/settings', payload)
    ElMessage.success('Settings saved')
  } catch (e: any) {
    ElMessage.error(e.response?.data?.error || e.message || 'Save failed')
  } finally {
    saving.value = false
  }
}

async function handleTest() {
  testing.value = true
  try {
    await axios.put('/api/settings', form.value)
    const res = await axios.post('/api/settings/test-dingtalk')
    if (res.data.ok) {
      ElMessage.success('Test notification sent!')
    } else {
      ElMessage.error(res.data.error || 'Send failed')
    }
  } catch (e: any) {
    ElMessage.error('Test failed: ' + (e.response?.data?.error || e.message))
  } finally {
    testing.value = false
  }
}

onMounted(load)
</script>

<style scoped>
.settings-page {
  max-width: 920px;
}
.page-title {
  margin-bottom: 18px;
  padding: 22px;
  border-radius: 8px;
  border: 1px solid rgba(255,255,255,0.72);
  background:
    linear-gradient(90deg, rgba(45, 212, 191, 0.18), transparent 38%),
    linear-gradient(120deg, rgba(251, 191, 36, 0.22), transparent 58%),
    linear-gradient(135deg, rgba(255,255,255,0.94), rgba(255,255,255,0.66));
  box-shadow: 0 18px 48px rgba(15, 23, 42, 0.08);
}
.eyebrow {
  color: #0891b2;
  font-size: 12px;
  font-weight: 900;
  letter-spacing: 0.08em;
  text-transform: uppercase;
}
.page-title h2 {
  margin-top: 4px;
  font-size: 32px;
  line-height: 1.05;
  font-weight: 900;
  color: #172033;
}
.page-subtitle {
  color: #64748b;
  font-size: 15px;
  display: inline-block;
  margin-top: 7px;
}
.settings-card {
  max-width: 760px;
  margin-top: 16px;
  border-radius: 8px;
  border: 1px solid rgba(255,255,255,0.74);
  box-shadow: 0 14px 34px rgba(15,23,42,0.07);
}
.policy-hint {
  padding: 10px 12px;
  margin-bottom: 14px;
  border-radius: 8px;
  background: #ecfeff;
  border: 1px solid #a5f3fc;
  color: #155e75;
  line-height: 1.55;
  font-size: 13px;
}
</style>
