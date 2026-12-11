<template>
  <section class="audit">
    <p v-if="records.some(r=>r.evaluation_audit?.basis==='external_execution')">{{ uiText('外部调度器发布的分支进度，可点作业编号核对提交回执。') }}</p>
    <p v-if="reference">{{ uiText('按每个训练目录最新已保存的 checkpoint 核对；项目可声明指定 step 或全部已保存 checkpoint。') }}</p>
    <p v-if="items.length">{{ items.length }} {{ uiText('项核对 ·') }} {{ missing.length }} {{ uiText('项待处理') }}
      <label><input v-model="showAll" type="checkbox"> {{ uiText('显示全部') }}</label></p>
    <p v-else>{{ uiText('此实验尚未声明下游评测或提供 checkpoint 记录。') }}</p>
    <div v-if="items.length" class="audit-scroll"><table><thead><tr><th>{{ uiText('训练设置') }}</th><th>{{ uiText('评测任务') }}</th><th>{{ uiText('Checkpoint / 输入') }}</th><th>{{ uiText('状态') }}</th><th>{{ uiText('提交方 / 作业') }}</th></tr></thead>
      <tbody><tr v-for="(item,i) in (showAll?items:missing)" :key="i"><td>{{ item.setting }}<small v-if="item.config">{{ item.config }}</small><small v-if="item.training">{{ item.training }}</small></td><td>{{ item.task }}</td>
      <td>{{ item.step!=null?'step '+item.step:Object.values(item.inputs||{}).join('、')||'—' }}</td><td>{{ names[item.status] ? uiText(names[item.status]) : label(item.status) }}</td>
      <td>{{ item.owner }} <router-link v-if="item.job_id" :to="'/jobs/'+item.job_id">#{{ item.job_id }}</router-link>
      <button v-if="item.status==='ready_manual'" @click="$emit('release',item.run,item.stage_id)">{{ uiText('补此评测') }}</button></td></tr></tbody></table></div>
  </section>
</template>
<script setup lang="ts">
import {uiText} from '@/stores/i18n'
import {computed,ref} from 'vue'
const props=defineProps<{records:any[];label:(s:string)=>string}>()
defineEmits<{release:[run:number,stage:number]}>()
const showAll=ref(false)
const names:Record<string,string>={completed_no_score:'执行完成，暂无标量',scored:'已出分',missing_score:'有 checkpoint，缺分数',missing_checkpoint:'待产出 checkpoint',ready_manual:'输入就绪，可补评测',waiting_input:'等待训练产物'}
const items=computed(()=>props.records.flatMap(r=>(r.evaluation_audit?.items||[]).map((i:any)=>({...i,run:r.id}))))
const reference=computed(()=>props.records.some(r=>r.evaluation_audit?.basis==='latest_saved_comparison'))
const missing=computed(()=>items.value.filter(i=>!['completed','scored','not_applicable'].includes(i.status)))
</script>
<style scoped>
.audit{padding:0 16px 16px}.audit label{margin-left:12px}.audit-scroll{overflow:auto;max-height:65vh}.audit table{width:100%;border-collapse:collapse}.audit th,.audit td{border-bottom:1px solid var(--line);text-align:left;padding:6px}.audit small{display:block;color:var(--mute)}.audit button,.audit a{color:var(--accent)}
</style>
