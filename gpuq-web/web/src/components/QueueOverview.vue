<template>
  <details class="queue"><summary>{{ uiText('排队诊断 ·') }} {{ data?data.total+uiText(' 个待调度'):uiText('读取中') }}</summary>
    <p v-if="error">{{ error }}</p>
    <p v-if="data&&!data.total">{{ uiText('当前没有排队作业。') }}</p>
    <div v-for="job in data?.oldest" :key="job.id" class="queue-job">
      <router-link :to="'/jobs/'+job.id">{{ job.name }} #{{ job.id }}</router-link>
      · {{ waitTime(job.created_at) }} · {{ job.hosts.length===1?uiText('只允许一台'):uiText('允许 ')+job.hosts.length+uiText(' 台') }} · {{ job.cpu_only?'CPU':job.gpu_count+uiText(' 卡') }}
      <div>{{ systemMessage(job.current.message) }}</div>
      <span v-for="h in job.hosts" :key="h.server">{{ h.server }} · {{ uiText(h.reason) }}<template v-if="!job.cpu_only"> {{ uiText('· 空') }} {{ h.available.length }} {{ uiText('卡') }}</template></span>
    </div>
    <small v-if="data?.total>20">{{ uiText('按提交时间显示最久等待的 20 项') }}</small>
  </details>
</template>
<script setup lang="ts">
import {systemMessage,uiText} from '@/stores/i18n'
import {ref,onMounted,onBeforeUnmount} from 'vue'
import axios from 'axios'
const data=ref<any>(),error=ref('')
let timer:ReturnType<typeof setInterval>,busy=false
function waitTime(utc:string){const m=Math.max(0,Math.floor((Date.now()-Date.parse(utc))/60000));return m>=60?uiText('已排队 ')+Math.floor(m/60)+uiText(' 小时 ')+m%60+uiText(' 分钟'):uiText('已排队 ')+m+uiText(' 分钟')}
async function refresh(){if(busy)return;busy=true;try{data.value=(await axios.get('/api/v2/queue')).data;error.value=''}catch{error.value=uiText('队列诊断暂时不可用，将自动重试')}finally{busy=false}}
onMounted(()=>{refresh();timer=setInterval(refresh,15000)});onBeforeUnmount(()=>clearInterval(timer))
</script>
<style scoped>
.queue{margin:0 0 12px;padding:10px 14px;border:1px solid var(--line);border-radius:6px;background:var(--surface)}summary{cursor:pointer;font-weight:600}.queue-job{border-top:1px solid var(--line);padding:8px 0}.queue-job span{display:inline-block;margin-right:16px;color:var(--mute)}a{color:var(--accent)}
</style>
