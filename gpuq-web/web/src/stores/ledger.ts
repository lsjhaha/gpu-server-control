// A repeat at the same coordinates gets its own slice. Missing intersections
// stay empty, including when two separately submitted sweeps form a sparse grid.
type Axis = {key:string,label:any}
function positions(labels:any[]):Axis[]{
  const seen=new Map<string,number>()
  return labels.map(label=>{
    const value=JSON.stringify(label), ordinal=seen.get(value)||0
    seen.set(value,ordinal+1)
    return {key:JSON.stringify([label,ordinal]),label}
  })
}
export function combineRuns(records:any[]){
  if(records.length<=1)return records[0]
  const stages=records.flatMap(r=>r.stages)
  const completed=new Set(stages.filter(s=>s.state==='completed').map(s=>s.id))
  const excluded=new Set(stages.filter(s=>s.applicable===false).map(s=>s.id))
  const groups=new Map<string,any[]>()
  for(const run of [...records].reverse())for(const sheet of run.grid.sheets){
    const key=JSON.stringify([sheet.stage,Object.entries(sheet.slice).sort()])
    const layers=groups.get(key)||[]
    groups.set(key,layers)
    const columns=positions(sheet.columns), rows=positions(sheet.rows.map((r:any)=>r.label))
    const points:{r:string;c:string;id:number}[]=[]
    sheet.rows.forEach((row:any,i:number)=>row.cells.forEach((id:number|null,j:number)=>{
      if(id!=null)points.push({r:rows[i].key,c:columns[j].key,id})
    }))
    let layer=layers.find(l=>points.every(p=>!l.cells.get(p.r)?.has(p.c)))
    if(!layer){
      layer={stage:sheet.stage,slice:sheet.slice,rows:new Map(),columns:new Map(),cells:new Map()}
      layers.push(layer)
    }
    for(const axis of rows)layer.rows.set(axis.key,axis.label)
    for(const axis of columns)layer.columns.set(axis.key,axis.label)
    for(const p of points){
      if(!layer.cells.has(p.r))layer.cells.set(p.r,new Map())
      layer.cells.get(p.r).set(p.c,p.id)
    }
  }
  const sheets=[...groups.values()].flatMap(layers=>layers.map((layer,index)=>{
    const columns=[...layer.columns.values()]
    const rows=[...layer.rows.entries()].map(([key,label])=>{
      const cells=[...layer.columns.keys()].map(col=>layer.cells.get(key)?.get(col)??null)
      return {label,cells,applicable:cells.filter(id=>!excluded.has(id)).length,done:cells.filter(id=>completed.has(id)).length}
    })
    return {stage:layer.stage,slice:layer.slice,repeat:layers.length>1?index+1:null,rows,columns,
      applicable:rows.reduce((n,r)=>n+r.applicable,0),excluded:rows.reduce((n,r)=>n+columns.length-r.applicable,0),
      applicable_rows:rows.filter(r=>r.applicable>0).length,complete_rows:rows.filter(r=>r.applicable>0 && r.done===r.applicable).length,complete_cells:rows.reduce((n,r)=>n+r.done,0)}
  }))
  return {...records[0],stages,grid:{...records[0].grid,sheets}}
}
