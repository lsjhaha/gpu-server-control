// TensorBoard owns the widgets and data. Localize the chrome at the embedding boundary.
const labels: Record<string, string> = {
  'Time Series':'时间序列', scalars:'标量', Scalars:'标量', Image:'图像', Images:'图像', images:'图像',
  Histogram:'直方图', Histograms:'直方图', histograms:'直方图', distributions:'分布', graphs:'计算图',
  text:'文本', audio:'音频', mesh:'三维网格', hparams:'超参数', projector:'嵌入投影',
  'Custom Scalars':'自定义标量', 'PR Curves':'精确率－召回率曲线', Profile:'性能分析',
  'Debugger V2':'调试器 V2', 'What-If Tool':'假设分析工具', Inactive:'未启用的插件',
  All:'全部', Settings:'设置', Pinned:'已固定', 'Clear all pins':'清除所有固定图表', 'Pin cards for a quick view and comparison':'固定图表后，可以在这里快速查看和比较。',
  Run:'运行', Runs:'运行列表', Smoothed:'平滑值', Value:'原始值', Step:'步数', Relative:'相对时间', Wall:'实际时间',
  'Relative Step':'相对步数', 'Relative Time':'相对时间', Single:'单点', Range:'区间', Close:'关闭', Time:'时间', Cancel:'取消', Save:'保存', Change:'应用', min:'最小值', max:'最大值',
  'Reload data':'自动刷新数据','Reload Period (seconds)':'刷新间隔（秒）','Pagination Limit':'每页显示数量',
  General:'常规', 'Horizontal Axis':'横轴', 'Card Width':'图表宽度', Smoothing:'平滑系数', Brightness:'亮度', Contrast:'对比度', Mode:'显示方式',
  'Enable step selection and data table':'选择步数并显示数据表', '(Scalars only)':'（仅标量）', 'Enable Range Selection':'启用区间选择',
  'Enable saving pins (Scalars only)':'跨实验保留固定的图表（仅标量）',
  'When saving pins are enabled, pinned cards will be visible across multiple experiments.':'启用后，在其他实验中也能看到已固定的图表。',
  'Tooltip sorting method':'悬浮提示排序', 'Nearest Pixel':'距鼠标最近', 'Nearest Y':'纵轴值最接近',
  Alphabetical:'按名称', Ascending:'升序', Descending:'降序', 'Ignore outliers in chart scaling':'缩放图表时忽略离群值',
  'Limit tooltip rows to':'限制悬浮提示的行数', 'Tooltip rows limit':'悬浮提示的最大行数',
  'Partition non-monotonic X axis':'横轴数值回退时分段绘图', 'Show actual image size':'按原始尺寸显示图像',
  Offset:'错位排列', Overlay:'叠加显示', 'Reset card width':'重置图表宽度', 'Reset brightness':'重置亮度', 'Reset contrast':'重置对比度',
  'Filter runs (regex)':'筛选运行（支持正则表达式）', 'Filter tags (regex)':'筛选标签（支持正则表达式）',
  'Tags matching filter':'符合筛选条件的标签', 'No matches for tag filter':'没有标签匹配', 'Color runs by...':'设置运行配色',
  'Color runs by':'运行配色依据', Regex:'正则表达式', '(none set)':'（尚未设置）',
  'Toggle settings side pane':'打开或收起设置', 'Close side pane':'收起设置', 'Close column editor':'关闭列设置',
  'Expand group':'展开分组', 'Collapse group':'收起分组', 'Expand Table':'展开数据表', 'Collapse Table':'收起数据表',
  'Fit line chart domains to data':'让坐标轴适配数据范围', 'Pin card':'固定图表', 'Unpin card':'取消固定图表',
  'Toggle full size mode':'展开或还原图表', 'More line chart options':'更多曲线图选项',
  'Click to manually set min & max values':'手动设置坐标轴上下限', 'Edit step':'编辑步数', 'Deselect fob':'取消选中标记',
  'Alt + Scroll to Zoom':'按住 Alt 并滚动以缩放', 'Toggle Y-axis log scale':'切换纵轴对数刻度',
  'Toggle Y-axis log scale on line chart':'切换曲线图纵轴的对数刻度', 'Download data':'下载数据', 'Open dialog to download data':'打开数据下载窗口',
  Download:'下载', scalar:'标量', 'data for':'数据：', 'Select a run to download a data for a series':'选择要下载数据的运行',
  'Download as…':'下载格式', Help:'帮助', 'Menu for changing light or dark theme':'选择显示主题',
  'Browser default':'跟随浏览器', Light:'浅色', Dark:'深色', 'Force light TensorBoard theme.':'使用浅色主题',
  'Force dark TensorBoard theme.':'使用深色主题', 'Set the theme to match the default mode in the browser.':'使用浏览器的默认主题',
  'Show data download links':'显示数据下载链接', 'Tooltip sorting method:':'悬浮提示排序', default:'默认', nearest:'最接近', descending:'降序', ascending:'升序',
  step:'步数', relative:'相对时间', wall:'实际时间', weight:'平滑权重', 'Toggle All Runs':'全选或取消全选运行',
  'Data Location':'数据位置', 'Write a regex to filter runs':'按正则表达式筛选运行', 'Filter tags (regular expressions supported)':'筛选标签（支持正则表达式）',
  'Color runs by regex':'按正则表达式为运行配色', 'Regex type':'匹配字段', 'Run Name':'运行名称',
  'Color Runs by Regex Query':'输入用于配色的正则表达式', 'Enter a regex with capturing groups to match against run names:':'输入含捕获组的正则表达式以匹配运行名称：',
  'Each matching run will be assigned a color based on the "key" formed by its matches to the capturing groups.':'捕获组匹配到相同内容的运行会使用同一种颜色。',
  Try:'试用', 'to assign all runs containing':'，所有包含', 'to one color and all runs containing':'的运行使用一种颜色，包含', 'to another color.':'的运行使用另一种颜色。',
  'tag:':'标签：','Fit domain to data':'让坐标轴适配数据范围', 'Toggle y-axis log scale':'切换纵轴对数刻度',
}

const partitionHint = 'Non-monotonic steps can occur when reusing a logdir with multiple summary writers and overlapping steps. Line charts, without this option enabled, can appear zig zagged. This is common when restarting from a checkpoint. When enabled, a non-monotonic time series composed of N monotonic pieces will be shown as N monotonic lines.'
function chinese(raw:string):string | undefined {
  const key=raw.trim().replace(/\s+/g,' ')
  let value=Object.prototype.hasOwnProperty.call(labels,key) ? labels[key] : undefined
  if(!value){
    if(/^\d+ cards?$/.test(key)) value=key.split(' ')[0]+' 张图表'
    else if(key===partitionHint) value='从检查点恢复训练，或多个 writer 向同一目录写入重叠步数时，横轴可能回退。启用后，每段递增的步数会单独连线。'
    else if(key.startsWith('Link by step ')) value='按步数联动：'+key.slice(13)
    else if(/^out of \d+ tags?\.$/.test(key)) value='（共 '+key.split(' ')[2]+' 个标签）'
    else if(key.startsWith('Current mode: [')){
      const mode=key.match(/^Current mode: \[(Browser default|Light|Dark)\]/i)?.[1]
      if(mode) value='当前主题：'+labels[mode.charAt(0).toUpperCase()+mode.slice(1).toLowerCase()]
    }else if(key.startsWith('Last Updated: ')){
      const stamp=key.slice(14)
      const date=new Date(stamp)
      value='上次刷新：'+(Number.isNaN(date.getTime()) ? stamp : date.toLocaleString('zh-CN',{hour12:false}))
    }
    else if(key.startsWith(': ') && Object.prototype.hasOwnProperty.call(labels,key.slice(2))) value=labels[key.slice(2)]
  }
  return value ? raw.replace(/\S[\s\S]*\S|\S/,value) : undefined
}

// Select only interface text nodes. A run, tag, regex or download option may itself be called “Step”.
const textTargets=[
  'settings-dialog-component :is(h3,.mdc-label,mat-label)',
  'app-header .plugin-name','app-header mat-label','app-header mat-option .mdc-list-item__primary-text',
  '.filter-view-button .mdc-button__label','.settings-button .mdc-button__label',
  'metrics-pinned-view-component .group-toolbar :is(button,span,.mdc-button__label)','metrics-pinned-view-component :is(.group-title,.empty-message)','metrics-filtered-view-component .group-toolbar .group-title',
  'metrics-empty-tag-match-component','.instruction-content','metrics-main-view-component .sidebar .header h2',
  'metrics-dashboard-settings-component :is(.section-title,.control-name,.mdc-label,.indent,.mat-mdc-select-min-line,.option-content)',
  'metrics-scalar-column-editor-component :is(.mdc-tab__text-label,.mdc-button__label)',
  'scalar-card-component tb-data-table-header .header-container>span','metrics-scalar-column-editor-component tb-data-table-header .header-container>span',
  'runs-data-table .table-column-run tb-data-table-header .header-container>span',
  '.mat-mdc-menu-item[aria-label] .mat-mdc-menu-item-text>span,.mat-mdc-menu-item[title] .mat-mdc-menu-item-text>label',
  '.mat-mdc-menu-item:is([data-value="run"],[data-value="regex"]) .mat-mdc-menu-item-text>span,.mat-mdc-menu-item-text>.none-set-string,.mat-mdc-menu-content>.label',
  '.extent-edit-input>label,.extent-edit-control .mdc-button__label,table.tooltip thead th',
  'regex-edit-dialog-component :is(h1,p,button,.mdc-button__label,mat-label,.mat-mdc-select-min-line,.mdc-list-item__primary-text)',
  'data_download_dialog_component mat-dialog-actions .mdc-button__label','data_download_dialog_component h2>span','data_download_dialog_component mat-label','data_download_dialog_component .download-controls>span',
].join(',')
const attributeTargets='app-header :is(button,a),regex-edit-dialog-component input,tb-filter-input,input[placeholder],metrics-main-view-component :is(button,mat-icon,[aria-label]),runs-group-menu-button-component button,.mat-mdc-menu-item,metrics-dashboard-settings-component .option-content'
const attributes=['aria-label','title','placeholder'] as const
// Polymer's older Scalars dashboard nests its controls inside open shadow roots.
const legacyText:Record<string,string>={
  'tf-scalar-dashboard':'#show-download-links,#ignore-y-outlier,div,paper-item,#step,#relative,#wall_time',
  'tf-card-heading':'.heading-label:not(.name)',
  'tf-smoothing-input':'h3','tf-option-selector':'h3','tf-runs-selector':'h2,h3,#toggle-all',
  'paper-input':'label',
}
const shadowHosts=[...Object.keys(legacyText),'tf-category-paginated-view','tf-scalar-card','tf-tag-filterer','tf-multi-checkbox'].join(',')
const observed={subtree:true,childList:true,characterData:true,attributes:true,attributeFilter:[...attributes]}

export function boardLocale(doc:Document,initial:boolean){
  let enabled=initial
  const originals=new WeakMap<Text,{source:string,translation:string}>()
  const attrOriginals=new WeakMap<Element,Map<string,{source:string,translation:string}>>()
  const seen=new WeakSet<ShadowRoot>()
  const pending=new Set<Element>()
  let scheduled=0

  function apply(el:Element){
    const host=(el.getRootNode() as ShadowRoot).host?.localName
    const textSelector=host ? legacyText[host] : textTargets
    if(textSelector && el.matches(textSelector)){
      for(const node of el.childNodes){
        if(node.nodeType!==3)continue
        const t=node as Text, prior=originals.get(t)
        if(prior && t.data===prior.translation){
          if(!enabled){t.data=prior.source; originals.delete(t)}
        }else if(!enabled && el.matches('.x-axis-type .mat-mdc-select-min-line')){
          // Angular can copy the localized option into a fresh selection text node.
          for(const key of ['Step','Relative Step','Wall','Relative Time']){
            if(t.data.trim()===labels[key]){t.data=key;break}
          }
        }else if(enabled){
          const translation=chinese(t.data)
          if(translation){originals.set(t,{source:t.data,translation});t.data=translation}
        }
      }
    }
    if(el.matches(host ? 'paper-icon-button' : attributeTargets)){
      for(const attr of attributes){
        const raw=el.getAttribute(attr)
        if(!raw)continue
        const saved=attrOriginals.get(el), prior=saved?.get(attr)
        if(prior && raw===prior.translation){
          if(!enabled){el.setAttribute(attr,prior.source);saved?.delete(attr)}
        }else if(enabled){
          const translation=chinese(raw)
          if(translation){
            const values=saved || new Map()
            values.set(attr,{source:raw,translation});attrOriginals.set(el,values)
            el.setAttribute(attr,translation)
          }
        }
      }
    }
    if(el.shadowRoot && el.matches(shadowHosts))scanShadow(el.shadowRoot)
  }
  function scan(root:Element|ShadowRoot){
    if(root.nodeType===1)apply(root as Element)
    const host=(root.getRootNode() as ShadowRoot).host?.localName
    const selectors=host ? [legacyText[host],'paper-icon-button',shadowHosts].filter(Boolean).join(',') : [textTargets,attributeTargets,shadowHosts].join(',')
    for(const el of root.querySelectorAll(selectors))apply(el)
  }
  function scanShadow(root:ShadowRoot){
    if(!seen.has(root)){observer.observe(root,observed);seen.add(root)}
    scan(root)
  }
  const observer=new MutationObserver(records=>{
    for(const record of records){
      if(record.type==='childList'){
        for(const n of record.addedNodes){
          const el=n.nodeType===1 ? n as Element : n.parentElement
          if(el)pending.add(el)
        }
      }else{
        const el=record.target.nodeType===1 ? record.target as Element : record.target.parentElement
        if(el)pending.add(el)
      }
    }
    if(pending.size && !scheduled)scheduled=requestAnimationFrame(()=>{
      scheduled=0
      for(const el of pending)if(el.isConnected && !pending.has(el.parentElement!))scan(el)
      pending.clear()
    })
  })
  // Create the observer before walking shadow roots, including on an already rendered dashboard.
  observer.observe(doc.body,observed)
  const originalLang=doc.documentElement.lang
  function setLanguage(zh:boolean){
    enabled=zh;doc.documentElement.lang=zh?'zh-CN':originalLang || 'en';scan(doc.body)
  }
  setLanguage(initial)
  return {setLanguage,dispose(){observer.disconnect();cancelAnimationFrame(scheduled);pending.clear()}}
}
