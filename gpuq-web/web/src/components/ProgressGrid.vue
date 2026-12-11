<template>
  <div v-if="sheet" class="progress-grid">
    <header>
      <div><strong>{{ run.experiment }}</strong><small>{{ grid.row_is_dimension === false ? uiText('实验') : grid.row }} × {{ grid.column_is_dimension === false ? uiText('阶段') : grid.column }}</small></div>
      <label v-if="grid.sheets.length>1">{{ uiText('切片') }}
        <select v-model.number="sheetIndex"><option v-for="(s,i) in grid.sheets" :key="i" :value="i">{{ sliceLabel(s) }}</option></select>
      </label>
    </header>
    <p v-if="run.snapshot" class="snapshot-note" :title="run.snapshot.source">{{ uiText('来源数据时间 ·') }} {{ run.snapshot.as_of }}</p>
    <p v-if="lineage" class="snapshot-note">{{ uiText('格子显示最近一次评测，横线表示暂无评测。点设置名看训练配置，点分数看各 step 和评测来源。') }}</p>
    <div v-if="run.snapshot && run.stages.length && run.stages.every((s:any)=>s.state==='observed')" class="totals">{{ uiText('已采集') }} {{ run.stages.length }} {{ uiText('项观测') }}</div>
    <div v-else class="totals"><b>{{ uiText('完整行') }} {{ sheet.complete_rows }} / {{ sheet.applicable_rows }}</b><span>{{ uiText('完成分支') }} {{ sheet.complete_cells }} / {{ sheet.applicable }}</span><span v-if="sheet.excluded">{{ uiText('不适用') }} {{ sheet.excluded }} {{ uiText('项') }}</span></div>
    <div class="scroll-grid" tabindex="0" :aria-label="uiText('实验进度矩阵，可水平滚动')">
      <table><thead><tr><th scope="col">{{ grid.row_is_dimension === false ? uiText('实验') : grid.row }}</th><th v-for="(c,i) in sheet.columns" :key="i" scope="col">{{ c }}</th><th scope="col">{{ uiText('完成分支') }}</th></tr></thead>
        <tbody><tr v-for="(r,i) in sheet.rows" :key="i"><th scope="row"><button v-if="lineage" class="setting-name" @click="openSetting(r.label)">{{ lineage.settings[r.label]?.label || r.label }}</button><template v-else>{{ r.label }}</template></th>
          <td v-for="(id,j) in r.cells" :key="j"><button v-if="byId.get(id)" type="button"
            :data-stage-id="id" :data-state="byId.get(id).state" :class="{dim:filter && byId.get(id).state!==filter}"
            :title="describe(byId.get(id))" :aria-label="r.label+' / '+sheet.columns[j]+', '+describe(byId.get(id))"
            @click="openCell(r.label,id)">{{ cellText(byId.get(id)) }}<small v-if="lineage" class="checkpoint-step">step {{ lastStep(r.label,sheet.columns[j]) }}</small></button><span v-else>—</span></td>
          <td class="count">{{ r.applicable ? r.done+' / '+r.applicable : '—' }}</td>
        </tr></tbody></table>
    </div>
    <CheckpointDetails v-if="selectedSetting" :setting="selectedSetting" :unit="detail?.progress?.unit" :task="detail?.params[lineage.task_axis]"/>
    <div v-else-if="detail" class="cell-detail" aria-live="polite"><strong>{{ detail.identity?.setting }} · {{ detail.name }}</strong>
      <span v-if="detail.identity?.config">{{ uiText('配置') }} {{ detail.identity.config }}</span>
      <span v-for="(ref,key) in detail.input_refs" :key="key">{{ uiText('输入') }} {{ key }} ← {{ ref }}</span>
      <span v-for="(source,key) in detail.attempts?.at(-1)?.inputs" :key="key">{{ uiText('实际输入') }} {{ key }} · {{ source.server }} · {{ source.path }}</span>
      <span v-for="(value,key) in detail.params" :key="key">{{ key }}={{ value }}</span>
      <span v-if="run.snapshot">{{ uiText('提交方 ·') }} {{ run.snapshot.owner || uiText('外部调度器') }} <router-link v-if="detail.receipt" :to="'/jobs/'+detail.receipt.job_id">{{ uiText('提交回执 #') }}{{ detail.receipt.job_id }}</router-link></span><span>{{ describe(detail) }}</span><span v-if="detail.server">{{ detail.server }}</span>
      <router-link v-if="detail.job_id" :to="'/jobs/'+detail.job_id">{{ uiText('作业 #') }}{{ detail.job_id }}</router-link>
      <span v-if="detail.attempts?.length>1">{{ uiText('Attempt {0}', detail.attempts.length) }}</span><span>{{ systemMessage(detail.message) }}</span>
    </div>
  </div>
</template>
<script setup lang="ts">
import {systemMessage,uiText,localeTag} from '@/stores/i18n'
import {computed,ref,watch,nextTick} from 'vue'
import CheckpointDetails from './CheckpointDetails.vue'
const props=defineProps<{run:any;filter:string;label:(state:string)=>string}>()
const sheetIndex=ref(0),chosen=ref<number|null>(null)
const grid=computed(()=>props.run.grid),sheet=computed(()=>grid.value.sheets[sheetIndex.value])
const byId=computed(()=>new Map<number,any>(props.run.stages.map((s:any)=>[s.id,s])))
const detail=computed(()=>chosen.value==null?null:byId.value.get(chosen.value))
watch(()=>grid.value.sheets.length,n=>{if(sheetIndex.value>=n)sheetIndex.value=0})
watch(sheetIndex,()=>{chosen.value=null;settingKey.value=''})
const lineage=computed(()=>props.run.snapshot?.lineage)
const settingKey=ref('')
watch(()=>props.run.id,()=>{
  if(chosen.value!=null && !byId.value.has(chosen.value)){chosen.value=null;settingKey.value=''}
})
const selectedSetting=computed(()=>lineage.value?.settings?.[settingKey.value])
function openSetting(key:string){settingKey.value=key;chosen.value=null}
function openCell(key:string,id:number){settingKey.value=key;chosen.value=id}
async function locate(id:number){
  const i=grid.value.sheets.findIndex((s:any)=>s.rows.some((r:any)=>r.cells.includes(id)))
  if(i<0)return
  sheetIndex.value=i;await nextTick()
  const row=sheet.value.rows.find((r:any)=>r.cells.includes(id))
  openCell(row.label,id)
  document.querySelector<HTMLButtonElement>('[data-stage-id="'+id+'"]')?.focus()
}
defineExpose({locate})
function lastStep(key:string,task:string){
  const obs=lineage.value?.settings?.[key]?.observations?.[task]
  return obs?.length ? obs[obs.length-1].step.toLocaleString(localeTag.value) : '—'
}
const sliceLabel=(s:any)=>[s.stage,s.repeat?uiText('重复组合 ')+s.repeat:null,...Object.entries(s.slice).map(([k,v])=>k+'='+v)].filter(Boolean).join(' · ')
function amount(s:any){
  const p=s.progress
  if(p?.current==null || ['pending','awaiting_run','not_applicable','queued','manual','paused'].includes(s.state))return ''
  const number=(n:number)=>n.toLocaleString(localeTag.value,{maximumFractionDigits:4})
  if(p.unit==='%')return number(p.current)+'%'
  return number(p.current)+(p.total!=null?' / '+number(p.total):'')+(p.unit?' '+p.unit:'')
}
function cellText(s:any){
  const n=amount(s)
  if(s.state==='completed')return n ? n+' ✓' : uiText('✓ 已完成')
  if(s.state==='running')return '▶ '+(n||uiText('运行中'))
  return [props.label(s.state),n].filter(Boolean).join(' · ')
}
function describe(s:any){
  if(s.state==='not_applicable')return /0-target AOI/i.test(s.message||'')
    ? uiText('不适用 · 该 AOI 的目标数为 0，按实验设计跳过此项') : uiText('不适用 · 此项不计入完成分支')
  return [props.label(s.state),amount(s)].filter(Boolean).join(' · ')
}
</script>
<style scoped>
.snapshot-note{font-size:12px;color:var(--mute);overflow-wrap:anywhere}.progress-grid{padding:0 16px 16px}.progress-grid header,.totals,.cell-detail{display:flex;align-items:center;flex-wrap:wrap;gap:8px 16px}.progress-grid header{justify-content:space-between;padding:8px 0}.progress-grid header strong{font-size:16px}.progress-grid small{margin-left:12px;color:var(--mute)}select{background:var(--el-fill-color-blank);color:var(--ink);border:1px solid var(--line);padding:4px;border-radius:4px}.totals{margin:3px 0 12px;color:var(--mute)}.totals b{color:var(--ink)}.scroll-grid{overflow:auto;max-height:62vh;border:1px solid var(--line)}table{border-spacing:0;width:100%;font-variant-numeric:tabular-nums}td,th{padding:7px 8px;border-bottom:1px solid var(--line);text-align:center;white-space:nowrap}th{background:var(--el-fill-color-light);font-size:13px}thead th{position:sticky;top:0;z-index:1}tr>:first-child{position:sticky;left:0;text-align:left;z-index:1}thead th:first-child{z-index:2}.count{font-family:var(--mono)}td button{border:1px solid transparent;background:var(--el-fill-color-light);color:var(--mute);border-radius:4px;padding:4px 7px;white-space:nowrap;cursor:pointer}button[data-state=completed]{background:var(--el-color-success-light-9);color:var(--green)}button[data-state=running]{background:var(--el-color-primary-light-9);color:var(--accent)}button:is([data-state=failed],[data-state=lost],[data-state=invalid]){background:var(--el-color-danger-light-9);color:var(--el-color-danger)}td button:hover{border-color:currentColor}.dim{opacity:.5}.cell-detail{margin-top:10px}.cell-detail a{color:var(--accent)}
.setting-name{background:none;color:var(--accent);border:0;cursor:pointer;text-align:left;font:inherit;padding:0;max-width:min(30vw,300px);white-space:normal}.progress-grid .checkpoint-step{display:block;margin:2px 0 0;font:10px var(--mono);color:inherit}
</style>
