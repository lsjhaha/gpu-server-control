<template>
  <div class="dashboard">
    <div class="exp-head">
      <div><h1>{{ uiText('调度总览') }}</h1><span class="muted">{{ onlineCount }} / {{ data.servers.length }} {{ uiText('台服务器在线 ·') }} {{ totalCards }} {{ uiText('张 GPU') }}</span></div>
      <el-button type="primary" @click="$router.push('/jobs')">{{ uiText('查看作业池') }} <el-icon><Right/></el-icon></el-button>
    </div>

    <div class="job-strip" :aria-label="uiText('作业状态')">
      <router-link v-for="(count,status) in normalizedJobCounts" :key="status" :to="{path:'/jobs',query:{status}}">
        <span><i :class="'signal-'+status"></i>{{ uiText(statusLabel[status]) }}</span><b>{{ count }}</b>
      </router-link>
    </div>

    <div class="section-header fleet-heading">
      <h2>{{ uiText('集群卡位') }}</h2>
      <span class="section-sub">{{ freeCards }} / {{ totalCards }} {{ uiText('张 GPU 可调度') }}</span><span v-if="apiDelayed" role="status" class="section-sub">{{ uiText('连接中断 · 显示上次采样') }}</span>
    </div>
    <div class="server-grid">
      <section v-for="sv in data.servers" :key="sv.server.name" class="server-card rack">
        <header class="server-header">
          <div class="host-line">
            <h3><i class="status-dot" :class="{online:sv.server.status==='online'}" :title="sv.server.status==='online' ? uiText('在线') : uiText('离线')"></i>{{ sv.server.name }}</h3>
            <code :title="sv.server.host">{{ sv.server.host }}</code>
          </div>
          <div class="host-meta">
            <span>{{ commonModel(sv) || (sv.gpus.length ? uiText('混合 GPU') : '') }}</span>
            <span>{{ sv.initializing ? uiText('等待采样') : sv.server.status !== 'online' ? (sv.gpus.length?uiText('离线 · 上次 ')+sampleTime(sv):uiText('主机离线')) : sv.stale ? uiText('上次采样 ')+sampleTime(sv) : freeCount(sv)+' / '+sv.gpus.length+(sv.historical?uiText(' 上次可用'):uiText(' 可调度')) }}</span>
          </div>
        </header>
        <p v-if="!sv.gpus.length" class="no-gpu">{{ sv.initializing ? uiText('正在首次采集') : uiText('暂无 GPU 数据') }}</p>
        <div v-else class="gpu-row column-head" aria-hidden="true">
          <span>{{ uiText('卡号') }}</span><span>{{ uiText('状态') }}</span><span class="memory-heading">{{ uiText('显存用量（MB）') }}</span><span>{{ uiText('利用率') }}</span>
        </div>
        <div v-for="gpu in sv.gpus" :key="gpu.gpu_index" :id="gpuId(sv.server.name,gpu.gpu_index)" tabindex="-1" class="gpu-item">
          <div class="gpu-row">
            <button type="button" class="gpu-id" :title="slotLabel(sv,gpu)" :aria-label="slotLabel(sv,gpu)" @click="focusCard(sv.server.name,gpu.gpu_index)">{{ gpu.gpu_index }}</button>
            <span class="availability" :class="'state-'+rackState(sv,gpu)">{{ sv.historical && gpu.availability==='available' ? uiText('上次空闲') : uiText(gpuLabel[gpu.availability] || gpu.availability) || uiText('未知') }}</span>
            <div class="gpu-bar-wrap"><div class="gpu-bar" :class="memoryBand(gpu)" :style="{width:memPercent(gpu)+'%'}"></div></div>
            <span class="gpu-mem">{{ gpu.mem_used ?? '—' }}<small> / {{ gpu.mem_total ?? '—' }}</small></span>
            <span class="gpu-util">{{ gpu.util == null ? '—' : gpu.util+'%' }}</span>
          </div>
          <div v-if="!commonModel(sv)" class="gpu-model">{{ gpu.name }}</div>
          <div v-if="gpu.processes?.length" class="proc-list">
            <template v-for="(proc,index) in gpu.processes" :key="proc.pid">
              <el-tooltip v-if="index < 2 || expanded.has(gpuId(sv.server.name,gpu.gpu_index))" placement="top" popper-class="gpu-process-tip" :content="procTooltip(proc)">
                <span class="proc-chip" :class="{'proc-job':proc.job_id}">
                  <b>{{ proc.display_user || proc.user || 'unknown' }}</b>
                  <span>{{ proc.used_memory ?? '?' }} MB</span>
                  <router-link v-if="proc.job_id" :to="'/jobs/'+proc.job_id">#{{ proc.job_id }}</router-link>
                  <span v-else>PID {{ proc.pid }}</span>
                </span>
              </el-tooltip>
            </template>
            <button v-if="gpu.processes.length > 2" type="button" class="more-procs"
              :aria-expanded="expanded.has(gpuId(sv.server.name,gpu.gpu_index))" @click="toggleProcesses(gpuId(sv.server.name,gpu.gpu_index))">
              {{ expanded.has(gpuId(sv.server.name,gpu.gpu_index)) ? uiText('收起') : '+'+(gpu.processes.length-2)+uiText(' 个进程') }}
            </button>
          </div>
          <div v-if="gpu.process_error" class="proc-error">{{ uiText('进程查询失败') }}</div>
          <div v-if="unlistedJobs(sv,gpu).length" class="leases">{{ uiText('已分配') }} <router-link v-for="job in unlistedJobs(sv,gpu)" :key="job.id" :to="'/jobs/'+job.id">#{{ job.id }}</router-link></div>
        </div>
      </section>
    </div>
    <!-- Recent jobs -->
    <div class="section-header">
      <h2>{{ uiText('最近作业') }}</h2>
      <el-button size="small" text type="primary" @click="$router.push('/jobs')">{{ uiText('查看全部 →') }}</el-button>
    </div>
    <div class="table-card">
      <el-table :data="data.recent_jobs" stripe size="small" style="width: 100%">
        <el-table-column prop="id" label="ID" width="60" />
        <el-table-column prop="name" :label="uiText('作业名称')" min-width="120" />
        <el-table-column prop="server_name" :label="uiText('服务器')" width="100" />
        <el-table-column prop="status" :label="uiText('状态')" width="100">
          <template #default="{ row }">
            <span class="status-badge" :class="`badge-${row.status}`">{{ uiText(statusLabel[row.status] || row.status) }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="gpus" label="GPUs" width="70" />
        <el-table-column prop="command" :label="uiText('命令')" show-overflow-tooltip />
        <el-table-column label="" width="100">
          <template #default="{ row }">
            <el-button size="small" text type="primary" @click="$router.push(`/jobs/${row.id}`)">{{ uiText('详情') }}</el-button>
          </template>
        </el-table-column>
      </el-table>
    </div>
  </div>
</template>

<script setup lang="ts">
import {uiText,localeTag} from '@/stores/i18n'
import { computed, ref, onMounted, onUnmounted } from 'vue'
import { Right } from '@element-plus/icons-vue'
import { dashboardFrame, mergeDashboard } from '@/stores/dashboard'
import { fetchDashboard } from '@/stores/api'

const data = ref<any>(dashboardFrame.value)
const apiDelayed = ref(false)
let alive = true

let timer: any = null

const statusLabel:Record<string,string>={running:'运行中',queued:'待调度',completed:'已完成',completed_with_warnings:'完成 · 有警告',failed:'失败',lost:'失联',canceled:'已取消'}
const gpuLabel:Record<string,string>={available:'可调度',reserved:'已分配',busy_external:'外部占用',busy_gpuq:'作业占用',disabled:'已停调',stale:'数据过期'}
const normalizedJobCounts = computed(() => {
  const counts = data.value.job_counts || {}
  return {
    running: counts.running || 0,
    queued: counts.queued || 0,
    completed: counts.completed || 0,
    completed_with_warnings: counts.completed_with_warnings || 0,
    failed: counts.failed || 0,
    lost: counts.lost || 0,
    canceled: counts.canceled || 0,
  }
})

function sampleTime(sv:any){
  return sv.collected_at ? new Date(sv.collected_at+'Z').toLocaleTimeString(localeTag.value,{hour12:false}) : '—'
}
let loading=false
async function load() {
  if(loading)return
  loading=true
  try {
    const res = await fetchDashboard()
    if(!alive)return
    data.value = mergeDashboard(res.data, data.value)
    dashboardFrame.value = data.value
    dashboardFrame.received = Date.now()
    apiDelayed.value = false
  } catch (e: any) {
    apiDelayed.value = Date.now() - dashboardFrame.received > 45000
    console.error('Failed to load dashboard:', e)
  } finally { loading=false }
}

function memPercent(gpu: any) {
  if (!gpu.mem_total) return 0
  return Math.round((gpu.mem_used / gpu.mem_total) * 100)
}

function commonModel(sv: any): string {
  const first = sv.gpus[0]?.name
  return first && sv.gpus.every((gpu: any) => gpu.name === first) ? first : ''
}

function memoryBand(gpu: any) {
  const percent = memPercent(gpu)
  if (percent >= 90) return 'mem-full'
  if (percent >= 70) return 'mem-high'
  if (percent >= 30) return 'mem-mid'
  return 'mem-low'
}

const expanded = ref(new Set<string>())
// Keep allocations visible even before a process appears or while its chip is folded.
function unlistedJobs(sv: any, gpu: any) {
  const processes = gpu.processes || []
  const visible = expanded.value.has(gpuId(sv.server.name, gpu.gpu_index)) ? processes : processes.slice(0, 2)
  return (gpu.gpuq_jobs || []).filter((job: any) => !visible.some((proc: any) => proc.job_id === job.id))
}

function toggleProcesses(key: string) {
  if (expanded.value.has(key)) expanded.value.delete(key)
  else expanded.value.add(key)
}

const onlineCount=computed(()=>data.value.servers.filter((s:any)=>s.server.status==='online').length)
const totalCards=computed(()=>data.value.servers.reduce((sum:number,s:any)=>sum+s.gpus.length,0))
const rackLabels={free:'可调度',gpuq:'GPUQ 占位',external:'外部占用',other:'其他状态'}
function rackState(sv:any,gpu:any):keyof typeof rackLabels {
  if(sv.server.status!=='online') return 'other'
  switch(gpu.availability){
    case 'available':return 'free'
    case 'reserved':case 'busy_gpuq':return 'gpuq'
    case 'busy_external':return 'external'
    default:return 'other'
  }
}
const freeCount=(sv:any)=>sv.gpus.filter((gpu:any)=>rackState(sv,gpu)==='free').length
const freeCards=computed(()=>data.value.servers.reduce((sum:number,sv:any)=>sum+(sv.historical?0:freeCount(sv)),0))
const gpuId=(name:string,index:number)=>'gpu-'+name+'-'+index
function slotLabel(sv:any,gpu:any){
  return sv.server.name+' · GPU '+gpu.gpu_index+' · '+uiText(rackLabels[rackState(sv,gpu)])+uiText('，查看卡位详情')
}
function focusCard(name:string,index:number){
  const target=document.getElementById(gpuId(name,index))
  target?.focus({preventScroll:true})
  target?.scrollIntoView({block:'center'})
}

function procTooltip(proc: any) {
  const user = proc.display_user || proc.user || 'unknown'
  const job = proc.job_id ? uiText('job #{0}', proc.job_id) : uiText('no gpuq job')
  const pid = proc.pid ? uiText('pid {0}', proc.pid) : uiText('pid unknown')
  const cmd = proc.cmd || proc.process_name || ''
  return `${user} · ${job} · ${pid}${cmd ? ` · ${cmd}` : ''}`
}

onMounted(() => {
  load()
  timer = setInterval(load, 15000)
})
onUnmounted(() => { alive=false; if (timer) clearInterval(timer) })
</script>

<style scoped>
.dashboard h2{font-size:18px;line-height:1.3;margin:0;letter-spacing:-.025em}
.section-header{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}
.job-strip{display:grid;grid-template-columns:repeat(7,minmax(0,1fr));border:1px solid var(--line);border-radius:8px;background:var(--surface);padding:12px 0}.job-strip a{padding:0 clamp(8px,1.4vw,22px);border-left:1px solid var(--line);color:var(--ink);text-decoration:none}.job-strip a:first-child{border:0}.job-strip a:hover{background:var(--raised)}.job-strip span{display:flex;align-items:center;gap:6px;color:var(--mute);font-size:12px}.job-strip i{width:7px;height:7px;flex:none;border-radius:50%;background:#89929c}.job-strip .signal-running{background:#27875f}.job-strip .signal-queued,.job-strip .signal-completed_with_warnings{background:#b6761f}.job-strip .signal-completed{background:#4977a6}.job-strip .signal-failed,.job-strip .signal-lost{background:#ba565c}.job-strip b{display:block;font:650 25px/1.4 var(--mono)}
.section-header{margin:22px 0 12px}.section-sub{font-size:12px}.fleet-heading{justify-content:flex-start;align-items:baseline}
.server-grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:16px;align-items:start}
.dashboard .server-card.rack{min-width:0;padding:15px 16px 8px;border-radius:9px;background:var(--surface);box-shadow:0 3px 14px rgb(20 35 54 / 6%)}
.rack .server-header{display:block;padding:0 0 9px;background:transparent;border-bottom:1px solid var(--line)}
.host-line,.host-meta{display:flex;align-items:baseline;justify-content:space-between;gap:8px}
.host-line h3{display:flex;align-items:center;gap:8px;margin:0;font-size:17px;font-weight:700}
.host-line code{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:var(--host-color,#665297);font:600 12px var(--mono)}
.status-dot{width:8px;height:8px;flex:none;border-radius:50%;background:var(--mute)}
.status-dot.online{background:#25966b;box-shadow:0 0 0 3px rgb(37 150 107 / 11%)}
.host-meta,.gpu-model,.leases,.no-gpu,.proc-error{font-size:11px;color:var(--mute)}
.host-meta{margin-top:5px}.no-gpu{padding:7px 0}
.gpu-row{display:grid;grid-template-columns:24px var(--gpu-status-width,50px) minmax(16px,1fr) 96px var(--gpu-util-width,36px);align-items:center;gap:6px}
.column-head{margin:9px 0 2px;color:var(--mute);font-size:10px}
.column-head .memory-heading{grid-column:3 / 5}.column-head :last-child{text-align:right}
.gpu-item{padding:7px 0;border-bottom:1px dashed var(--line);scroll-margin:18px}
.gpu-item:last-child{border-bottom:0}.gpu-item:focus-visible,.gpu-id:focus-visible,.more-procs:focus-visible{outline:2px solid var(--accent);outline-offset:1px}
.gpu-id{color:var(--ink);font:600 13px var(--mono);border:none;border-radius:4px;background:var(--raised);width:24px;min-height:22px;cursor:pointer}
.availability{font-size:12px;font-weight:650;color:var(--mute)}
.state-free{color:var(--green)}.state-gpuq{color:var(--state-job,#28659b)}.state-external{color:var(--state-external,#966018)}
.gpu-bar-wrap{height:10px;background:var(--raised);border-radius:8px;overflow:hidden}
.rack .gpu-bar-wrap .gpu-bar{height:100%;border-radius:inherit;background:var(--fill);transition:width .3s ease}
.mem-low{--fill:#8d99a5}.mem-mid{--fill:#5797d4}.mem-high{--fill:#d79a36}.mem-full{--fill:#d95f62}
.gpu-mem,.gpu-util{white-space:nowrap;text-align:right;font:600 12px var(--mono);color:var(--ink)}
.gpu-mem small,.gpu-util{font-size:11px;color:var(--mute);font-weight:500}
.proc-list,.leases,.gpu-model,.proc-error{margin:4px 0 0 30px}
.proc-list{display:flex;align-items:center;flex-wrap:wrap;gap:4px}
.proc-chip{display:inline-flex;align-items:baseline;max-width:100%;min-width:0;gap:5px;border:1px solid #dce2e7;border-radius:6px;background:#f4f6f8;color:#576473;padding:2px 6px;white-space:nowrap;font:11px/1.45 var(--mono)}
.proc-chip b{overflow:hidden;text-overflow:ellipsis;min-width:0}.proc-chip.proc-job{border-color:#b4dacc;background:#eaf6f0;color:#196142}
.proc-chip a,.leases a{color:inherit;text-underline-offset:2px}.leases a{margin-inline-start:4px}
:global(.gpu-process-tip){max-width:min(440px,calc(100vw - 24px));overflow-wrap:anywhere}
.more-procs{background:none;border:0;padding:3px;color:var(--accent);font:inherit;font-size:11px;cursor:pointer}
@media(max-width:1280px){.server-grid{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media(max-width:820px){.server-grid{grid-template-columns:1fr}}
@media(max-width:400px){.dashboard .server-card.rack{padding-inline:10px}.gpu-row{column-gap:4px}.proc-list,.leases{margin-left:0}}
.table-card{overflow:hidden}.status-badge{color:#33485c}
@media(max-width:720px){.job-strip{grid-template-columns:repeat(4,1fr);row-gap:12px}.job-strip a:nth-child(5){border:0}.job-strip span{font-size:11px}.job-strip b{font-size:21px}}
</style>
