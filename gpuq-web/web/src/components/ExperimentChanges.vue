<template>
  <details v-if="changes.length" class="changes"><summary>{{ uiText('上次查看以来 ·') }} {{ changes.length }} {{ uiText('项变化') }}</summary>
    <button v-for="item in changes" :key="item.id" @click="$emit('locate',item.id)">{{ item.title }} · {{ item.change }}</button>
    <button @click="acknowledge">{{ uiText('标为已读') }}</button>
  </details>
</template>
<script setup lang="ts">
import {uiText} from '@/stores/i18n'
import {computed,ref,watch} from 'vue'
const props=defineProps<{records:any[];storageKey:string}>()
defineEmits<{locate:[id:number]}>()
type Entry={state:string;score:string}
const baseline=ref<Record<string,Entry>>({})
let previousKey=''
const entries=computed(()=>props.records.flatMap(r=>r.stages.map((s:any)=>{
  const metrics=s.results?.metrics||{}
  const score=s.state==='completed'||s.state==='observed'?JSON.stringify(Object.entries(metrics).sort()):''
  return {id:s.id,key:JSON.stringify([r.family,r.snapshot?Object.entries(s.params).sort():s.id,s.name]),title:s.identity.setting+' · '+s.name,state:s.state,score:score==='[]'?'':score}
})))
const changes=computed(()=>entries.value.flatMap(e=>{
  const old=baseline.value[e.key]
  let change=''
  if(e.state!==old?.state && ['completed','failed','invalid','lost'].includes(e.state))change=e.state==='completed'?uiText('新完成'):uiText('执行异常')
  else if(e.score && old?.score!==e.score)change=uiText('评测结果已更新')
  return change?[{...e,change}]:[]
}))
function snapshot(){return Object.fromEntries(entries.value.map(e=>[e.key,{state:e.state,score:e.score}]))}
function acknowledge(){baseline.value=snapshot()}
watch([()=>props.storageKey,entries],()=>{
  if(!entries.value.length)return
  const key='gpuq.changes.v1.'+props.storageKey
  if(previousKey!==key){
    previousKey=key
    try{baseline.value=JSON.parse(localStorage.getItem(key)||'null')||snapshot()}catch{acknowledge()}
  }
  try{localStorage.setItem(key,JSON.stringify(snapshot()))}catch{/* storage unavailable */}
},{immediate:true})
</script>
<style scoped>
.changes{margin:8px 16px}.changes button{margin:6px 8px 0 0;color:var(--accent);background:var(--surface);border:1px solid var(--line);border-radius:4px;padding:5px;cursor:pointer}
</style>
