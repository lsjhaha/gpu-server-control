<template>
  <section ref="panel" class="board-panel" :class="{expanded}">
    <Teleport to="#board-controls" :disabled="expanded"><div class="board-tools"><label v-if="expanded"><span class="sr-only">{{ uiText('界面语言') }}</span>
      <select v-model="language"><option value="zh">简体中文</option><option value="en">English</option></select>
    </label><button class="mobile-runs" :aria-pressed="showRuns" @click="showRuns=!showRuns">{{ showRuns?uiText('收起运行列表'):uiText('显示运行列表') }}</button><button ref="expandButton" @click="expanded=!expanded">{{ expanded?uiText('恢复布局'):uiText('展开视图') }}</button></div>
    </Teleport>
    <iframe ref="frame" :src="src" :title="uiText('TensorBoard 实验可视化')" class="native-board" allowfullscreen @load="setup"></iframe>
  </section>
</template>
<script setup lang="ts">
import {uiText,language} from '@/stores/i18n'
import {onBeforeUnmount,ref,watch} from 'vue'
import {boardLocale} from './boardLocale'
// TensorBoard reads its persisted settings when the iframe boots.
try {
  const key='_tb_global_settings'
  const current=JSON.parse(localStorage.getItem(key)||'{}')
  const legacy=JSON.parse(localStorage.getItem(key+'.timeseries')||'{}')
  if(typeof current.autoReload!=='boolean' && typeof legacy.autoReload!=='boolean')
    localStorage.setItem(key,JSON.stringify({...current,autoReload:true}))
} catch {}
defineProps<{src:string}>()
const frame=ref<HTMLIFrameElement>(),expandButton=ref<HTMLButtonElement>(),expanded=ref(false),showRuns=ref(false)
let locale:ReturnType<typeof boardLocale>|undefined
watch(language, value => locale?.setLanguage(value === 'zh'))
let inspector:MutationObserver|undefined,doc:Document|undefined
watch(showRuns,v=>doc?.documentElement.classList.toggle('gpuq-show-runs',v))
function escape(e:KeyboardEvent){if(expanded.value && e.key==='Escape'){expanded.value=false;expandButton.value?.focus()}}
function disconnect(){
  inspector?.disconnect();locale?.dispose()
  doc?.removeEventListener('keydown',escape);window.removeEventListener('keydown',escape)
}
function setup(){
  disconnect()
  doc=frame.value?.contentDocument||undefined
  if(!doc?.body)return
  const d=doc
  d.documentElement.classList.toggle('gpuq-show-runs',showRuns.value)
  const style=d.createElement('style')
  style.textContent=`
    app-header{flex:0 0 34px!important;--mat-toolbar-standard-height:34px;--mat-toolbar-mobile-height:34px;--mat-tab-header-container-height:34px}
    app-header,app-header .mat-toolbar,app-header .plugins,app-header .mat-mdc-tab,app-header .mat-mdc-tab-header{height:34px!important;min-height:0!important}
    app-header .mat-toolbar{padding:0 8px!important;gap:4px}
    app-header .brand{font-size:15px;line-height:26px}
    app-header .mat-mdc-icon-button{width:30px!important;height:30px!important;padding:4px!important}
    app-header .mat-mdc-form-field-infix{padding:0!important;min-height:28px!important}
    app-header .mat-mdc-text-field-wrapper,app-header .mat-mdc-form-field-flex{height:28px!important}
    app-header .mat-mdc-floating-label{top:14px!important}
    metrics-pinned-view-component:has(.empty-message){display:none}
    metrics-card-grid-component .card-grid>.card-space:only-child{grid-column:1/-1}
    @media(min-width:960px){
      metrics-pinned-view-component .card-grid:has(>.card-space:nth-child(2):last-child){grid-template-columns:repeat(2,minmax(0,1fr))!important}
    }
    html[lang="zh-CN"] .scalars-step-selector>span.indent{display:block;margin-inline:0;padding-inline:28px;white-space:nowrap}
    @media(max-width:720px){
      html:not(.gpuq-show-runs) tb-dashboard-layout>nav.sidebar{display:none}
    }`
  d.head.appendChild(style)
  function closeInitialInspector(){
    if(!d.querySelector('metrics-main-view-component .settings-button'))return
    d.querySelector<HTMLButtonElement>('button[aria-label="Close side pane"],button[aria-label="收起设置"]')?.click()
    inspector?.disconnect()
  }
  inspector=new MutationObserver(closeInitialInspector)
  inspector.observe(d.body,{subtree:true,childList:true});closeInitialInspector()
  locale=boardLocale(d,language.value==='zh')
  window.addEventListener('keydown',escape);d.addEventListener('keydown',escape)
}
onBeforeUnmount(disconnect)
</script>
<style scoped>
.mobile-runs{display:none}@container board (max-width:720px){.mobile-runs{display:inline-flex}}.board-panel{container:board / inline-size;background:var(--canvas);border:1px solid var(--line);border-radius:6px;overflow:hidden}.board-panel.expanded{position:fixed;inset:0;z-index:20;display:flex;flex-direction:column;border:0;border-radius:0}.board-tools{display:flex;align-items:center;gap:10px;padding:1px 4px;flex-wrap:wrap}.sr-only{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%)}.expanded .board-tools{justify-content:flex-end;padding:2px 6px}@media(max-width:720px){.mobile-runs{display:inline-flex}}.board-tools label{font-size:13px}.board-tools select,.board-tools button{background:var(--el-fill-color-blank);color:var(--ink);border:1px solid var(--line);padding:2px 7px;min-height:26px;border-radius:4px;cursor:pointer}.native-board{display:block;width:100%;height:max(560px,76vh);border:0;background:var(--canvas)}.expanded .native-board{flex:1;min-height:0}
</style>
