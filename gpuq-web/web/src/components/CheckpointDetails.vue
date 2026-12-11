<template>
  <section class="checkpoint-details" aria-live="polite">
    <h3>{{ setting.label }}</h3>
    <p v-for="c in setting.continuations" :key="c.folder">{{ uiText('{0} resumed from {1} at step {2}', c.folder, c.parent, fmt(c.step)) }} · <router-link :to="'/jobs/'+c.job">{{ uiText('训练作业 #') }}{{ c.job }}</router-link></p>
    <div v-for="(config,folder) in setting.configs" :key="folder" class="setting-config">
      <strong>{{ folder }}</strong> {{ uiText('· 已保存的 checkpoint') }}
      <span>{{ (setting.saved?.[folder] || []).map(fmt).join('、') || uiText('暂无记录') }}</span>
      <details><summary>{{ uiText('训练配置 ·') }} {{ config.path?.split('/').pop() || folder }}</summary>
        <code>{{ config.path || uiText('未找到配置文件') }}</code>
        <pre>{{ JSON.stringify(config.values,null,2) }}</pre>
      </details>
    </div>
    <template v-if="task">
      <h4>{{ task }} {{ uiText('· 各 checkpoint 的评测') }}</h4>
      <div v-for="o in observations" :key="o.step" class="observation">
        <span>step <b>{{ fmt(o.step) }}</b></span><strong>{{ Number(o.score).toLocaleString(localeTag,{maximumFractionDigits:4}) }}{{ o.unit ?? unit }}</strong>
        <span>{{ o.protocol }} · {{ o.split }}</span>
        <details><summary>{{ uiText('评测来源') }}</summary><dl>
          <dt>{{ uiText('训练目录') }}</dt><dd>{{ o.config }}</dd><dt>{{ uiText('评测 arm') }}</dt><dd>{{ o.report_arm }}</dd>
          <dt>Checkpoint</dt><dd>{{ o.checkpoint }}</dd><dt>SHA256</dt><dd>{{ o.sha256 }}</dd>
          <dt>{{ uiText('评测文件') }}</dt><dd>{{ o.source }}</dd><dt>{{ uiText('划分 SHA256') }}</dt><dd>{{ o.split_sha256 }}</dd>
        </dl></details>
      </div>
      <p v-if="!observations.length">{{ uiText('该任务暂无评测记录。') }}</p>
    </template>
  </section>
</template>
<script setup lang="ts">
import {uiText,localeTag} from '@/stores/i18n'
import {computed} from 'vue'
const props=defineProps<{setting:any; task?:string; unit?:string}>()
const observations=computed(()=>props.setting.observations?.[props.task || ''] || [])
const fmt=(n:number)=>n.toLocaleString(localeTag.value)
</script>
<style scoped>
.checkpoint-details{margin-top:14px;padding:14px;background:var(--surface);border:1px solid var(--line);border-radius:6px;overflow-wrap:anywhere;font-size:13px}.checkpoint-details h3,.checkpoint-details h4{margin:0 0 8px}.checkpoint-details h4{margin-top:14px}.setting-config,.observation{padding:7px 0;border-top:1px solid var(--line)}.observation{display:flex;gap:6px 14px;align-items:baseline;flex-wrap:wrap}.observation details[open]{flex-basis:100%}summary{cursor:pointer;color:var(--accent)}code,pre,dd{font:12px/1.55 var(--mono);white-space:pre-wrap;overflow-wrap:anywhere}dd{margin:0 0 5px}.checkpoint-details a{color:var(--accent)}
</style>
