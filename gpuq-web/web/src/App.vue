<template>
  <a class="skip-link" href="#main-content" @click.prevent="content?.focus()">跳到页面内容</a>
  <aside class="shell">
    <router-link class="wordmark" to="/" aria-label="GPUQ 首页"><span class="brand-glyph" aria-hidden="true"><i></i><i></i><i></i></span>GPUQ</router-link>
    <nav aria-label="主导航">
      <router-link v-for="item in menu" :key="item.path" :to="item.path" :title="item.label" :aria-label="item.label"
        :class="{current: item.path === '/jobs' && $route.path.startsWith('/jobs/')}">
        <el-icon aria-hidden="true"><component :is="item.icon"/></el-icon><span>{{ item.label }}</span>
      </router-link>
    </nav>
    <div class="theme-switch" role="group" aria-label="外观模式">
      <button v-for="option in themeOptions" :key="option.value" type="button" :title="option.label+'模式'"
        :aria-label="option.label+'模式'" :aria-pressed="theme === option.value" @click="selectTheme(option.value)">
        <el-icon aria-hidden="true"><component :is="option.icon"/></el-icon><span>{{ option.label }}</span>
      </button>
    </div>
    <div class="env"><el-icon aria-hidden="true"><Connection/></el-icon><span>{{ mode }}</span><b>v2</b></div>
  </aside>
  <main ref="content" id="main-content" class="workspace" tabindex="-1"><router-view :key="$route.fullPath"/></main>
</template>
<script setup lang="ts">
import {ref,onMounted} from 'vue'
import api from 'axios'
import {Connection, DataAnalysis, Monitor, List, Coin, Box, Setting, Sunny, Moon} from '@element-plus/icons-vue'
import {theme,selectTheme} from './stores/theme'
const themeOptions = [
  {value:'light', label:'白天', icon:Sunny},
  {value:'dark', label:'夜晚', icon:Moon},
] as const
const content=ref<HTMLElement>()
const menu=[
  {path:'/',label:'调度总览',icon:Monitor},
  {path:'/jobs',label:'作业池',icon:List},
  {path:'/experiments',label:'实验与结果',icon:DataAnalysis},
  {path:'/servers',label:'服务器',icon:Coin},
  {path:'/conda',label:'Conda',icon:Box},
  {path:'/settings',label:'设置',icon:Setting},
]
const mode=ref('连接中')
onMounted(async()=>{try{mode.value=(await api.get('/api/v2/capabilities')).data.mode==='sandbox'?'隔离沙箱':'SSH 执行'}catch{mode.value='API 未连接'}})
</script>
<style src="./workspace.css"></style>
<style src="./night.css"></style>
