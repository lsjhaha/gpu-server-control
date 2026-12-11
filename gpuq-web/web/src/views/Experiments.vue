<template>
  <div class="exp-head" :class="{'board-heading':layout==='board'}"><div><h1>{{ uiText('实验与结果') }}</h1><span class="muted">{{ uiText('Experiments: {0} · stages: {1}', loaded.length, rows.length) }}</span></div>
    <div class="actions"><el-button @click="openEditor('tb')">{{ uiText('导入 TensorBoard 日志') }}</el-button><el-button :icon="Upload" @click="openEditor('import')">{{ uiText('导入结果') }}</el-button><el-button :icon="Plus" type="primary" @click="openEditor('plan')">{{ uiText('提交实验') }}</el-button></div>
  </div>
  <el-alert v-if="error" type="error" :title="error" :closable="false"/>
  <div class="filters"><el-icon aria-hidden="true"><Filter/></el-icon><label>{{ uiText('比较范围') }} <select v-model="group"><option v-for="g in groups" :key="g" :value="g">{{ groupLabel(g) }}</option></select></label>
    <label>{{ uiText('实验') }} <select :value="selectedFamily?'live-'+selectedFamily:''" @change="runFilter=($event.target as HTMLSelectElement).value"><option value="">{{ uiText('该协议全部实验') }}</option><option v-for="r in families" :value="'live-'+r.family" :key="r.family">{{ r.experiment }} {{ uiText('· 跟随更新') }}</option></select></label>
    <details v-if="selectedFamily" :key="selectedFamily" class="versions" @toggle="historyOpen=($event.target as HTMLDetailsElement).open"><summary>{{ uiText('Versions ({0})', historyEntries.length) }}</summary><select v-if="historyOpen" :aria-label="uiText('历史版本')" v-model="runFilter"><option :value="'live-'+selectedFamily">{{ uiText('跟随最新') }}</option><option v-for="r in historyEntries" :value="String(r.id)" :key="r.id">{{ r.as_of || runLabel(r) }}</option></select></details>
    <span v-if="runFilter && !runFilter.startsWith('live-')">{{ uiText('正在查看历史版本') }} <button @click="runFilter='live-'+selectedFamily">{{ uiText('回到最新') }}</button></span></div>
  <div class="result-nav"><div class="result-tabs" role="group" :aria-label="uiText('实验视图')">
    <button v-for="tab in tabs" :key="tab.id" :aria-pressed="layout===tab.id" @click="layout=tab.id">{{ uiText(tab.label) }}</button>
  </div>
  <div id="board-controls"></div></div>
  <BoardPanel v-if="layout==='board' && boardUrl" :src="boardUrl"/>
  <el-empty v-else-if="layout==='board'" :description="uiText('提交实验或导入日志后可查看 TensorBoard')"/>
  <section v-else class="panel ledger"><div class="chart-head"><h2>{{ uiText('实验台账') }}</h2><div class="actions">
      <label v-if="layout==='matrix' && !runFilter && families.length>1">{{ uiText('矩阵实验') }}
        <select v-model="focusFamily"><option v-for="r in families" :value="r.family" :key="r.family">{{ r.experiment }}</option></select>
      </label>
      <el-button v-if="availableRows.some(s=>s.state==='manual')" size="small" @click="release">{{ uiText('只补就绪评测') }}</el-button>
      <select :aria-label="uiText('阶段状态')" v-model="status"><option value="">{{ uiText('全部状态') }}</option><option v-for="s in statuses" :key="s" :value="s">{{ label(s) }}</option></select>
      <el-button size="small" @click="exportCsv">{{ uiText('导出 CSV') }}</el-button></div></div>
    <template v-if="layout==='matrix'">
      <ExperimentChanges v-if="focusRecords.length && (!runFilter||runFilter.startsWith('live-'))" :records="focusRecords" :storage-key="group+viewKey" @locate="gridPanel?.locate($event)"/>
      <ProgressGrid ref="gridPanel" v-if="focusRun" :key="viewKey" :run="focusRun" :filter="status" :label="label"/>
      <el-empty v-else :description="uiText('暂无实验')"/>
    </template>
    <EvaluationAudit v-else-if="layout==='audit'" :records="loaded" :label="label" @release="releaseOne"/>
    <el-table v-else-if="layout==='summary'" :data="matrixRows" stripe><el-table-column :label="uiText('实验 / 参数')" min-width="185"><template #default="{row}"><strong>{{ row.identity?.setting || row.experiment }}</strong><small>{{ displayParams(row.params) }}</small></template></el-table-column>
      <el-table-column v-for="phase in phases" :key="phase" :label="phase" min-width="94"><template #default="{row}"><span v-if="row.byName[phase]"><span class="stage-state" :data-state="row.byName[phase].state">{{ label(row.byName[phase].state) }}</span> <router-link v-if="row.byName[phase].job_id" :to="'/jobs/'+row.byName[phase].job_id">#{{ row.byName[phase].job_id }}</router-link></span><span v-else>—</span></template></el-table-column>
      <el-table-column :label="uiText('指标')" min-width="160"><template #default="{row}">{{ formatMetrics(row.metrics) }}</template></el-table-column></el-table>
    <el-table v-else :data="visible" row-key="id" stripe>
      <el-table-column type="expand"><template #default="{row}"><div class="record"><p>{{ systemMessage(row.message) || uiText('无等待或错误信息') }}</p><p>{{ uiText('尝试') }} <router-link v-for="a in row.attempts" :key="a.job_id" :to="'/jobs/'+a.job_id">#{{ a.job_id }} </router-link></p><p v-for="(v,k) in row.artifacts" :key="k">{{ k }} · {{ v.server }} · {{ v.path }}</p></div></template></el-table-column>
      <el-table-column :label="uiText('实验 / 参数')" min-width="196"><template #default="{row}"><strong>{{ row.identity?.setting || row.experiment }}</strong><small>{{ displayParams(row.params) }}</small></template></el-table-column>
      <el-table-column prop="name" :label="uiText('阶段')" min-width="92"/>
      <el-table-column :label="uiText('状态')" min-width="95"><template #default="{row}"><el-tag :type="row.state==='completed'?'success':badStates.includes(row.state)?'danger':'info'">{{ label(row.state) }}</el-tag></template></el-table-column>
      <el-table-column :label="uiText('结果')" min-width="145"><template #default="{row}">{{ formatMetrics(row.results?.metrics) }}</template></el-table-column>
      <el-table-column :label="uiText('机器')" min-width="95"><template #default="{row}">{{ row.server || (row.state==='completed'?uiText('导入结果'):'—') }}</template></el-table-column>
      <el-table-column :label="uiText('操作')" min-width="110"><template #default="{row}"><router-link v-if="row.job_id" :to="'/jobs/'+row.job_id">#{{ row.job_id }}</router-link> <el-button v-if="!row.snapshot && badStates.includes(row.state)" link @click="retry(row)">{{ uiText('重试阶段') }}</el-button></template></el-table-column>
    </el-table>
  </section>
  <el-dialog v-model="dialog" :title="editor==='plan'?uiText('提交实验计划'):editor==='tb'?uiText('导入 TensorBoard 日志'):uiText('导入实验结果')" width="700px">
    <p v-if="editor==='tb'" class="muted">{{ uiText('选择 events.out.tfevents 文件，并填写项目、实验名和评测协议。') }}</p><p v-else class="muted">{{ editor==='import'?uiText('选择结果 JSON，或直接粘贴指标与 [step, value] 序列。'):uiText('填写工作目录、允许主机、阶段命令与输出，再检查资源。') }}</p>
    <input v-if="editor==='tb'" type="file" :aria-label="uiText('TensorBoard 文件')" @change="tbFile=($event.target as HTMLInputElement).files?.[0]"/>
    <input v-if="editor==='import'" type="file" accept=".json,application/json" @change="readFile"/>
    <template v-if="editor==='plan'">
      <label><input type="checkbox"  :checked="advanced" @change="switchEditor"> {{ uiText('编辑完整 JSON') }}</label>
      <div v-if="!advanced" class="starter">
        <label v-for="field in starterFields" :key="field[0]">{{ uiText(field[1]) }}<input v-model="starter[field[0]]" @input="updateStarter"></label>
        <label>{{ uiText('允许服务器') }} <select multiple v-model="starterHosts" @change="updateStarter"><option v-for="h in starterOptions" :key="h">{{ h }}</option></select></label>
        <label><input type="checkbox" v-model="manual" @change="updateStarter"> {{ uiText('训练结束后手动补评测') }}</label>
      </div>
    </template>
    <el-input v-if="editor!=='plan'||advanced" v-model="source" type="textarea" :rows="16" :aria-label="uiText('实验 JSON')" @input="checked=''"/>
    <div v-if="checked" class="receipt"><b>{{ checked.combinations }} {{ uiText('个组合 ·') }} {{ checked.total_stages }} {{ uiText('个阶段') }}</b>
      <div v-for="(stage,name) in checked.stages" :key="name">{{ name }} {{ uiText('· 允许') }} {{ stage.allowed.join('、') }} {{ uiText('· 当前资源就绪') }} {{ stage.resource_ready.join('、')||uiText('无') }} <span v-for="(v,k) in stage.inputs" :key="k"> {{ uiText('· 输入') }} {{ k }} ← {{ v }}</span></div>
      <small>{{ uiText('矩阵预览 ·') }} {{ checked.cells.map(displayParams).join(' / ') || uiText('单一设置') }}</small></div><el-alert v-if="editorError" type="error" :title="editorError" :closable="false"/>
    <template #footer><el-button v-if="editor==='plan'" @click="preview" :disabled="busy">{{ uiText('预演') }}</el-button><el-button type="primary" @click="submit" :disabled="busy || (editor==='plan' && !checked)">{{ editor==='plan'?uiText('加入待跑池'):uiText('导入') }}</el-button></template>
  </el-dialog>
</template>
<script setup lang="ts">
import {systemMessage,uiText} from '@/stores/i18n'
import {computed,onMounted,onBeforeUnmount,ref,watch} from 'vue'
import axios from 'axios'
import {useRoute} from 'vue-router'
import {ElMessage} from 'element-plus'
import {Filter,Plus,Upload} from '@element-plus/icons-vue'
import ProgressGrid from '@/components/ProgressGrid.vue'
import BoardPanel from '@/components/BoardPanel.vue'
import EvaluationAudit from '@/components/EvaluationAudit.vue'
import ExperimentChanges from '@/components/ExperimentChanges.vue'
import {combineRuns} from '@/stores/ledger'
import {theme} from '@/stores/theme'
const runs=ref<any[]>([]),group=ref(''),runFilter=ref(''),status=ref('')
const error=ref(''),dialog=ref(false),editor=ref('plan'),source=ref(''),checked=ref<any>(null),editorError=ref(''),busy=ref(false)
const tbFile=ref<File>()
const badStates=['failed','invalid','lost','canceled','blocked']
let token='',timer:ReturnType<typeof setInterval>,polling=false
const states:Record<string,string>={verifying:'等待产物校验',manual:'待评测',pending:'等待依赖',awaiting_run:'待运行',not_applicable:'不适用',queued:'待调度',running:'运行中',paused:'已暂停',completed:'已完成',invalid:'结果无效',failed:'失败',lost:'失联',canceled:'已取消',blocked:'受阻'}
const label=(v:string)=>v==='observed'?uiText('已采集'):uiText(states[v]||v)
const keyOf=(r:any)=>JSON.stringify([r.project,r.protocol])
const groupLabel=(g:string)=>JSON.parse(g).join(' / ')
const catalog=ref<any[]>([])
const groups=computed(()=>catalog.value.map(keyOf))
const tabs=[{id:'matrix',label:'实验矩阵'},{id:'stage',label:'阶段明细'},{id:'summary',label:'指标汇总'},{id:'audit',label:'评测对账'},{id:'board',label:'TensorBoard'}]
const gridPanel=ref<InstanceType<typeof ProgressGrid>>()
const layout=ref('matrix'),focusFamily=ref('')
const entries=ref<any[]>([])
const families=computed(()=>entries.value.filter(r=>r.current).filter((r,i,all)=>all.findIndex(v=>v.family===r.family)===i))
const historyOpen=ref(false)
const selectedFamily=computed(()=>runFilter.value.startsWith('live-')?runFilter.value.slice(5):entries.value.find(r=>String(r.id)===runFilter.value)?.family||'')
const historyEntries=computed(()=>entries.value.filter(r=>r.family===selectedFamily.value))
const loaded=computed(()=>runs.value.filter(r=>keyOf(r)===group.value && (!runFilter.value||runFilter.value===String(r.id)||runFilter.value==='live-'+r.family)))
const rows=computed(()=>loaded.value.flatMap(r=>r.stages.map((s:any)=>({...s,snapshot:r.snapshot,experiment:r.experiment,runId:r.id}))))
const viewKey=computed(()=>runFilter.value||focusFamily.value)
const focusRecords=computed(()=>runFilter.value ? loaded.value : loaded.value.filter(r=>r.family===focusFamily.value))
const focusRun=computed(()=>combineRuns(focusRecords.value))
const availableRows=computed(()=>layout.value==='matrix'?rows.value.filter(s=>focusRecords.value.some(r=>r.id===s.runId)):rows.value)
const statuses=computed(()=>[...new Set<string>(availableRows.value.map(s=>s.state))])
const visible=computed(()=>availableRows.value.filter(s=>!status.value||s.state===status.value))
const phases=computed(()=>[...new Set<string>(rows.value.map(s=>s.name))].sort((a,b)=>a==='train'?-1:b==='train'?1:a.localeCompare(b)))
const matrixRows=computed(()=>{
 const byVariant=new Map<string,any>()
 for(const s of rows.value){
   const key=s.runId+'/'+s.variant
   if(!byVariant.has(key))byVariant.set(key,{experiment:s.experiment,identity:s.identity,params:s.params,byName:{},metrics:{}})
   const row=byVariant.get(key);row.byName[s.name]=s
   for(const [k,v] of Object.entries(s.results?.metrics||{}))row.metrics[s.name+'/'+k]=v
 }
 return [...byVariant.values()].filter(v=>!status.value||Object.values<any>(v.byName).some(s=>s.state===status.value))
})
function runLabel(run:any){
 const matches=entries.value.filter(r=>r.experiment===run.experiment)
 if(matches.length<2)return run.experiment
 const stamp=run.as_of
 const peers=matches.filter(r=>r.as_of===stamp).sort((a,b)=>a.id-b.id)
 return [run.experiment,stamp,peers.length>1?uiText('Submission {0}', peers.findIndex(r=>r.id===run.id)+1):''].filter(Boolean).join(' · ')
}
const displayParams=(p:any)=>Object.entries(p||{}).map(([k,v])=>k+'='+v).join(' · ')
const boardUrl=computed(()=>{
  const prefix=catalog.value.find(item=>keyOf(item)===group.value)?.tensorboard
  // A new immutable publication has a fresh board; live workflow boards keep their zoom across polls.
  const selected=runFilter.value.startsWith('live-') && loaded.value[0]?.snapshot
    ? 'run-'+loaded.value[0].id : runFilter.value
  const scope=selected && (/^\d+$/.test(selected)?'run-'+selected:selected)+'/'
  return prefix ? prefix+scope+'?darkMode='+String(theme.value==='dark') : ''
})
const formatMetrics=(metrics:any)=>Object.entries(metrics||{}).map(([k,v])=>k+' '+Number(v).toPrecision(4)).join(' · ')||'—'
const initialGroup=keyOf(useRoute().query)
watch(groups,v=>{if(!v.includes(group.value)) group.value=v.includes(initialGroup)?initialGroup:v[0]||''})
let chooseDefault=true,generation=0
const immutable=new Map<number,any>()
watch(group,()=>{
  chooseDefault=true;runFilter.value='';status.value='';entries.value=[];focusFamily.value='';runs.value=[];immutable.clear()
  loadGroup().catch(e=>error.value=message(e))
})
watch(runFilter,()=>{status.value='';loadGroup().catch(e=>error.value=message(e))})
function message(e:any){return e.response?.data?.error||e.message}
async function loadGroup(){
 const selected=group.value;if(!selected)return
 const [project,protocol]=JSON.parse(selected),current=++generation
 const {data:index}=await axios.get('/api/v2/ledger',{params:{project,protocol}})
 if(current!==generation)return
 entries.value=index
 if(!families.value.some(r=>r.family===focusFamily.value))focusFamily.value=families.value[0]?.family||''
 if(chooseDefault){
   chooseDefault=false
   if(index[0]?.source){runFilter.value='live-'+index[0].family;return}
 }
 const filter=runFilter.value
 const wanted=index.filter((r:any)=>filter && !filter.startsWith('live-') ? String(r.id)===filter :
   (!filter || filter==='live-'+r.family) && (!r.source || families.value.some(f=>f.id===r.id)))
 const native=wanted.filter((r:any)=>!r.source)
 const batch=native.length>1 ? axios.get('/api/v2/runs',{params:{project,protocol,view:'ledger',native:1,family:filter.startsWith('live-')?filter.slice(5):undefined}}).then(({data})=>new Map<number,any>(data.map((r:any)=>[r.id,r]))) : undefined
 const records=await Promise.all(wanted.map(async(r:any)=>{
   let record=r.source?immutable.get(r.id):batch?(await batch).get(r.id):undefined
   if(!record){
     record=(await axios.get('/api/v2/runs/'+r.id,{params:{view:'ledger'}})).data
     if(record.snapshot)record={...record,stages:record.stages.map((s:any)=>({...s,state:s.execution_state||s.state}))}
     if(r.source && current===generation){
       if(immutable.size>=24)immutable.delete(immutable.keys().next().value!)
       immutable.set(r.id,record)
     }
   }
   return {...record,family:r.family}
 }))
 if(current===generation && filter===runFilter.value)runs.value=records
}
async function load(){if(polling)return;polling=true;try{catalog.value=(await axios.get('/api/v2/groups')).data;if(group.value)await loadGroup();error.value=''}catch(e){error.value=message(e)}finally{polling=false}}
const advanced=ref(false),manual=ref(false),starterHosts=ref<string[]>([]),starterOptions=ref<string[]>([])
const starter=ref<Record<string,string>>({}),templatePlan=ref<any>()
const starterFields=[['project','项目'],['experiment','实验设置'],['protocol','评测协议'],['workspace','工作目录'],['train','训练命令'],['checkpoint','训练产物（相对输出目录）'],['evaluate','评测命令']]
function updateStarter(){
 const f=starter.value,p=structuredClone(JSON.parse(JSON.stringify(templatePlan.value)))
 if(p.identity?.setting===p.experiment)p.identity.setting=f.experiment
 Object.assign(p,{project:f.project,experiment:f.experiment,protocol:f.protocol,workspace:f.workspace})
 p.scope.allowed_servers=starterHosts.value;p.stages.train.command=f.train;p.stages.train.outputs.checkpoint=f.checkpoint
 p.stages.evaluate.command=f.evaluate;p.stages.evaluate.when=manual.value?'manual':'auto'
 source.value=JSON.stringify(p,null,2);checked.value=null
}
function switchEditor(event:Event){
 const toggle=event.target as HTMLInputElement
 if(!toggle.checked){
   try{
     const p=JSON.parse(source.value),t=p.stages.train,e=p.stages.evaluate
     if(JSON.stringify(Object.keys(p.stages).sort())!==JSON.stringify(['evaluate','train']) || !t.outputs?.checkpoint || !e.inputs?.model)throw Error(uiText('此计划使用自定义阶段或输入，请继续编辑 JSON'))
     templatePlan.value=p
     starter.value={project:p.project,experiment:p.experiment,protocol:p.protocol,workspace:p.workspace,train:t.command,checkpoint:t.outputs.checkpoint,evaluate:e.command}
     starterHosts.value=[...p.scope.allowed_servers];manual.value=e.when==='manual'
   }catch(e){toggle.checked=true;editorError.value=message(e);return}
 }
 advanced.value=toggle.checked;editorError.value=''
}
async function openEditor(kind:string){
 tbFile.value=undefined;editor.value=kind;editorError.value='';checked.value='';token=globalThis.crypto?.randomUUID?.()||Date.now()+'-'+Math.random()
 try{const v=kind==='plan'?(await axios.get('/api/v2/example')).data:{project:'my-project',experiment:'baseline',protocol:'eval-v1',metrics:{accuracy:0.85},series:{loss:[[0,1.2],[1,0.7],[2,0.4]]}}
 if(kind==='plan'){
 const mode=(await axios.get('/api/v2/capabilities')).data.mode
 templatePlan.value=v;advanced.value=false;manual.value=false;starterHosts.value=[...v.scope.allowed_servers];starterOptions.value=[...starterHosts.value]
 starter.value={project:v.project,experiment:v.experiment,protocol:v.protocol,workspace:v.workspace,train:mode==='sandbox'?v.stages.train.command:'',checkpoint:v.stages.train.outputs.checkpoint,evaluate:mode==='sandbox'?v.stages.evaluate.command:''}
 updateStarter();dialog.value=true;return
 }
 source.value=JSON.stringify(kind==='tb'?{project:'my-project',experiment:'tensorboard-run',protocol:'eval-v1'}:v,null,2);dialog.value=true}catch(e){error.value=message(e)}
}
async function readFile(e:Event){const f=(e.target as HTMLInputElement).files?.[0];if(f)source.value=await f.text()}
async function preview(){try{busy.value=true;editorError.value='';checked.value=(await axios.post('/api/v2/plans/preview',JSON.parse(source.value))).data}catch(e){editorError.value=message(e);checked.value=''}finally{busy.value=false}}
async function submit(){try{busy.value=true;editorError.value='';let body=JSON.parse(source.value);if(editor.value==='tb'){if(!tbFile.value)throw new Error(uiText('请选择日志文件'));const f=new FormData();for(const k of ['project','experiment','protocol'])f.append(k,body[k]);f.append('file',tbFile.value);body=f};const r=(await axios.post('/api/v2/'+(editor.value==='tb'?'tensorboard':editor.value==='import'?'import':'runs'),body,{headers:{'Idempotency-Key':token}})).data
 await load();group.value=keyOf(r);if(group.value===keyOf(r)){const entry=entries.value.find(e=>e.id===r.id);if(entry)runFilter.value='live-'+entry.family;}layout.value='matrix';dialog.value=false;ElMessage.success(uiText('已保存实验 · ')+r.experiment)}catch(e){editorError.value=message(e)}finally{busy.value=false}}
async function release(){try{const ids=new Set(availableRows.value.filter(s=>s.state==='manual').map(s=>s.runId));let n=0;for(const id of ids)n+=(await axios.post('/api/v2/runs/'+id+'/evaluate')).data.released.length;await load();ElMessage.success(uiText('已释放 ')+n+uiText(' 个就绪阶段'))}catch(e){error.value=message(e)}}
async function releaseOne(run:number,stage:number){try{
 const {data}=await axios.post('/api/v2/runs/'+run+'/evaluate',{stage_id:stage})
 ElMessage.success(data.released.length?uiText('已释放该评测'):uiText('该评测当前不可释放'));await load()
}catch(e){error.value=message(e)}}
async function retry(s:any){try{await axios.post('/api/v2/stages/'+s.id+'/retry');await load()}catch(e){error.value=message(e)}}
function exportCsv(){
 const escape=(v:any)=>'"'+String(v??'').replace(/^[=+@-]/,"'$&").replace(/"/g,'""')+'"'
 const totals=new Map<number,any>()
 for(const r of loaded.value)for(const sh of r.grid.sheets)for(const line of sh.rows)for(const id of line.cells)if(id!=null)totals.set(id,sh)
 const csv=[[uiText('实验'),uiText('组合'),uiText('参数'),uiText('阶段'),uiText('状态'),uiText('指标'),uiText('适用'),uiText('来源说明'),uiText('切片完成分支'),uiText('切片适用分支'),uiText('切片不适用')],...visible.value.map(s=>[s.experiment,s.variant,displayParams(s.params),s.name,s.state,JSON.stringify(s.results.metrics||{}),s.applicable!==false,s.message,totals.get(s.id)?.complete_cells,totals.get(s.id)?.applicable,totals.get(s.id)?.excluded])]
 const url=URL.createObjectURL(new Blob(['\uFEFF'+csv.map(row=>row.map(escape).join(',')).join('\n')],{type:'text/csv;charset=utf-8'}))
 const a=document.createElement('a');a.href=url;a.download='gpuq-results.csv';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000)
}
onMounted(()=>{load();timer=setInterval(load,5000)});onBeforeUnmount(()=>clearInterval(timer))
</script>
<style scoped>
.starter{display:grid;gap:8px;margin:10px 0}.starter label{display:grid;gap:4px}.starter input:not([type=checkbox]){width:100%;padding:6px;color:var(--ink);background:var(--surface);border:1px solid var(--line)}.starter input[type=checkbox]{justify-self:start}.receipt{color:var(--ink);background:var(--surface)}.versions select{display:block;max-width:min(80vw,480px)}.versions summary{cursor:pointer;color:var(--accent)}
.filters,.chart-head{display:flex;gap:12px;align-items:center;flex-wrap:wrap}
.filters{padding:10px 0 14px;border-bottom:1px solid var(--line);margin-bottom:16px}
.filters .el-icon{color:var(--mute)}.filters label{display:flex;align-items:center;gap:8px;color:var(--mute);font-size:13px}
select{padding:5px 8px;color:var(--ink);border:1px solid #b7c3cf;border-radius:4px;background:white;max-width:100%;font-size:13px}
.chart-head{margin-bottom:10px;justify-content:space-between}.chart-head h2{font-size:17px;margin:0;letter-spacing:-.03em}
.ledger{padding:0;overflow:hidden}.ledger .chart-head{padding:14px 16px;margin:0}.ledger .actions>*{max-width:100%}.record,.receipt{padding:10px 18px;overflow:auto}.receipt{background:#eef2f6}.record p{margin:2px 0}
small{display:block;color:var(--mute);font:12px/1.6 var(--mono)}a{color:var(--accent)}
.stage-state{display:inline-flex;align-items:center;gap:6px;white-space:nowrap;font-size:12px;color:#455568}.stage-state::before{content:'';width:7px;height:7px;background:#8898a8;border-radius:50%}.stage-state[data-state=completed]::before{background:#238363}.stage-state[data-state=manual]{color:#86550e}.stage-state[data-state=manual]::before{background:#bd8021}.stage-state[data-state=running]::before{background:#2c6cb6}.stage-state:is([data-state=lost],[data-state=invalid],[data-state=failed],[data-state=blocked])::before{background:#b64343}
.result-nav{display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:2px 10px;border-bottom:1px solid var(--line);margin-bottom:6px}.result-nav .result-tabs{border:0;margin:0}.result-tabs{display:flex;gap:4px;border-bottom:1px solid var(--line);margin:0 0 14px}.result-tabs button{cursor:pointer;border:0;border-bottom:3px solid transparent;color:var(--mute);background:transparent;padding:8px 12px;font-weight:600}.result-tabs button[aria-pressed=true]{border-color:var(--accent);color:var(--accent)}
@media(max-width:840px){.filters label{max-width:100%;min-width:0}.filters label>select{min-width:0;max-width:calc(100vw - 112px)}.ledger .chart-head{padding:12px}}
</style>
