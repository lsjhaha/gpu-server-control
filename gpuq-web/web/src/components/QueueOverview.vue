<template>
  <details class="queue"><summary>排队诊断 · {{ data?data.total+' 个待调度':'读取中' }}</summary>
    <p v-if="error">{{ error }}</p>
    <p v-if="data&&!data.total">当前没有排队作业。</p>
    <div v-for="job in data?.oldest" :key="job.id" class="queue-job">
      <router-link :to="'/jobs/'+job.id">{{ job.name }} #{{ job.id }}</router-link>
      · {{ waitTime(job.created_at) }} · {{ job.hosts.length===1?'只允许一台':'允许 '+job.hosts.length+' 台' }} · {{ job.cpu_only?'CPU':job.gpu_count+' 卡' }}
      <div>{{ job.current.message }}</div>
      <span v-for="h in job.hosts" :key="h.server">{{ h.server }} · {{ h.reason }}<template v-if="!job.cpu_only"> · 空 {{ h.available.length }} 卡</template></span>
    </div>
    <small v-if="data?.total>20">按提交时间显示最久等待的 20 项</small>
  </details>
</template>
<script setup lang="ts">
import {ref,onMounted,onBeforeUnmount} from 'vue'
import axios from 'axios'
const data=ref<any>(),error=ref('')
let timer:ReturnType<typeof setInterval>,busy=false
function waitTime(utc:string){const m=Math.max(0,Math.floor((Date.now()-Date.parse(utc))/60000));return m>=60?'已排队 '+Math.floor(m/60)+' 小时 '+m%60+' 分钟':'已排队 '+m+' 分钟'}
async function refresh(){if(busy)return;busy=true;try{data.value=(await axios.get('/api/v2/queue')).data;error.value=''}catch{error.value='队列诊断暂时不可用，将自动重试'}finally{busy=false}}
onMounted(()=>{refresh();timer=setInterval(refresh,15000)});onBeforeUnmount(()=>clearInterval(timer))
</script>
<style scoped>
.queue{margin:0 0 12px;padding:10px 14px;border:1px solid var(--line);border-radius:6px;background:var(--surface)}summary{cursor:pointer;font-weight:600}.queue-job{border-top:1px solid var(--line);padding:8px 0}.queue-job span{display:inline-block;margin-right:16px;color:var(--mute)}a{color:var(--accent)}
</style>
