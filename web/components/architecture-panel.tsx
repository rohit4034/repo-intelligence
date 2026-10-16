"use client";
import FormattedText from './formatted-text';

import { useEffect, useMemo, useState } from 'react';
import { ReactFlow, Background, Controls, MiniMap, MarkerType, Position } from '@xyflow/react';
import dagre from '@dagrejs/dagre';
import { Download, RefreshCw, Sparkles } from 'lucide-react';
import { api, FunctionRecord, HybridArchitecture, RepoGraph } from '../lib/api';
import { ModelPicker } from './ai-settings';
import { EvidenceCards } from './search-panel';
import RepositoryGraph from './repository-graph';

const kinds:Record<string,string> = {
 interface:'Interface',service:'Service',storage:'Data storage',integration:'Integration',
 library:'Library',tooling:'Development tooling',tests:'Tests',
};

export default function ArchitecturePanel({projectId,graph,functions,readonly=false}:{
 projectId:string;graph:RepoGraph;functions:FunctionRecord[];readonly?:boolean;
}) {
 const [result,setResult]=useState<HybridArchitecture|null>(null);
 const [model,setModel]=useState('');
 const [view,setView]=useState<'system'|'dataflow'|'files'>('system');
 const [selected,setSelected]=useState('');
 const [error,setError]=useState('');
 const [loading,setLoading]=useState(true);
 const [busy,setBusy]=useState(false);
 useEffect(()=>{
  let active=true;setLoading(true);setResult(null);setSelected('');setError('');
  api.architecture(projectId,model||undefined).then(value=>{if(active)setResult(value);})
   .catch(e=>{if(active)setError((e as Error).message);}).finally(()=>{if(active)setLoading(false);});
  return()=>{active=false;};
 },[projectId,model]);
 async function generate(){
  setBusy(true);setError('');
  try{setResult(await api.generateArchitecture(projectId,model||undefined,!!result));setSelected('');}
  catch(e){setError((e as Error).message);}finally{setBusy(false);}
 }
 const diagram=useMemo(()=>{
  const edges=(result?.relationships||[]).filter(edge=>view!=='dataflow'||edge.type!=='IMPORTS');
  const included=new Set(edges.flatMap(edge=>[edge.source,edge.target]));
  const components=(result?.components||[]).filter(component=>view!=='dataflow'||included.has(component.id));
  const layout=new dagre.graphlib.Graph({multigraph:true});
  layout.setGraph({rankdir:'LR',nodesep:38,ranksep:160,marginx:35,marginy:35});
  layout.setDefaultEdgeLabel(()=>({}));
  components.forEach(c=>layout.setNode(c.id,{width:250,height:135}));
  edges.forEach(e=>layout.setEdge(e.source,e.target,{},e.id));dagre.layout(layout);
  return {
   nodes:components.map(c=>({id:c.id,position:{x:layout.node(c.id).x-125,y:layout.node(c.id).y-67},
    sourcePosition:Position.Right,targetPosition:Position.Left,
    data:{label:<div className="architecture-node"><small>{kinds[c.kind]||c.kind}</small><strong>{c.name}</strong><p><FormattedText inline>{c.responsibility}</FormattedText></p><span>{c.files.length} source files · inspect evidence</span></div>},
    style:{width:250,height:135,borderRadius:12,border:selected===c.id?'2px solid #157c70':'1px solid #c9ddd1',background:c.kind==='integration'||c.kind==='library'?'#f2f6fc':'#fff'},
    ariaLabel:c.name+': '+c.responsibility})),
   edges:edges.map(e=>({id:e.id,source:e.source,target:e.target,type:'smoothstep',label:e.label,
    markerEnd:{type:MarkerType.ArrowClosed,color:'#63988a'},style:{stroke:'#63988a'},labelStyle:{fontSize:11,fill:'#3f5a4d'}})),
  };
 },[result,view,selected]);
 const component=result?.components.find(c=>c.id===selected);
 const selectedEdge=result?.relationships.find(e=>e.id===selected);
 function download(){
  if(!result||view==='files')return;
  const url=URL.createObjectURL(new Blob([result.diagrams[view]],{type:'text/plain;charset=utf-8'}));
  const link=document.createElement('a');link.href=url;link.download=`architecture-${view}.mmd`;link.click();URL.revokeObjectURL(url);
 }
 return <section className="product-card graph-card hybrid-architecture">
  <div className="card-heading"><div><small>ARCHITECTURE · HYBRID AI</small><h2>Understand how the system fits together</h2><p>AI explains component responsibilities using the source code. Connections come from verified repository relationships.</p></div></div>
  <div className="architecture-controls"><ModelPicker purpose="documentation" value={model} onChange={setModel} disabled={busy||loading}/>
   <button className="button primary" onClick={generate} disabled={readonly||busy||loading}>{busy?<RefreshCw size={15} className="architecture-spinning"/>:<Sparkles size={15}/>}{busy?'Analyzing architecture…':result?'Regenerate architecture':'Generate architecture'}</button>
  </div>
  <div className="map-level architecture-views" role="group" aria-label="Architecture views">
   {([['system','System components'],['dataflow','Calls & data'],['files','Files & libraries']] as const).map(([id,label])=><button key={id} className={view===id?'selected':''} onClick={()=>{setView(id);setSelected('');}}>{label}</button>)}
  </div>
  {error&&<p className="notice" role="alert">{error}{result?' Your previous saved architecture is still shown.':''}</p>}
  {busy&&<p className="architecture-progress" role="status">Reading source responsibilities and compiling the component map. This can take up to a minute.</p>}
  {view==='files'?<RepositoryGraph graph={graph} functions={functions} filesOnly/>:loading?<div className="loading-surface">Loading saved architecture…</div>:!result?<div className="architecture-empty"><Sparkles size={26}/><h3>{readonly?'No saved architecture yet':'Build a source-backed architecture'}</h3><p>{readonly?'Ask a workspace member to generate the architecture for this snapshot.':'Generate a component map and explanation from the current repository snapshot. You can inspect every component’s supporting files.'}</p></div>:<>
   <div className="architecture-summary"><span className="badge">AI interpretation · source-verified connections</span><FormattedText>{result.summary}</FormattedText><small>{result.provider} / {result.model} · Generated {new Date(result.generated_at).toLocaleString()} · Snapshot {new Date(result.snapshot_at).toLocaleString()} · {result.cache_hit?'Saved result':'New result'}</small>
    <details><summary>Sources supporting this explanation</summary><EvidenceCards items={result.evidence.filter(e=>result.summary_sources.includes(e.evidence_id))}/></details>
   </div>
   {result.warnings.map(w=><p className="notice" key={w}>{w}</p>)}
   <div className="map-summary"><span className="status-dot"/>{diagram.nodes.length} components · {diagram.edges.length} verified relationships<button className="button ghost" onClick={download}><Download size={14}/>Export Mermaid</button></div>
   {diagram.nodes.length?<div className="graph-canvas" role="region" aria-label={view==='system'?'AI architecture component map':'Architecture calls and data map'}><ReactFlow key={view+result.generated_at} nodes={diagram.nodes} edges={diagram.edges} fitView fitViewOptions={{padding:.2,maxZoom:1}} minZoom={.1} maxZoom={1.8} nodesDraggable={false} nodesConnectable={false} onNodeClick={(_,node)=>setSelected(node.id)} onEdgeClick={(_,edge)=>setSelected(edge.id)} proOptions={{hideAttribution:true}}><Background color="#d5e1db" gap={22}/><Controls showInteractive={false}/><MiniMap pannable zoomable nodeColor="#c1dfd2" maskColor="#f6faf8bb"/></ReactFlow></div>:<div className="empty-state">No resolved calls or data connections between these components. Static imports alone do not establish a runtime flow.</div>}
   <p className="map-footnote">Select a component to inspect its responsibility and source. Select a connection to inspect its parsed graph evidence. Arrows show static dependencies, not execution order.</p>
   {component&&<section className="source-detail"><div className="card-heading"><div><small>{kinds[component.kind]}</small><h3>{component.name}</h3></div><button className="button ghost" onClick={()=>setSelected('')}>Close</button></div><FormattedText>{component.responsibility}</FormattedText><div className="area-files">{component.files.map(file=><span key={file}>{file}</span>)}</div><EvidenceCards items={result.evidence.filter(e=>component.source_ids.includes(e.evidence_id))}/></section>}
   {selectedEdge&&<section className="source-detail"><div className="card-heading"><h3>{result.components.find(c=>c.id===selectedEdge.source)?.name} → {result.components.find(c=>c.id===selectedEdge.target)?.name}</h3><button className="button ghost" onClick={()=>setSelected('')}>Close</button></div><p>{selectedEdge.label} · {selectedEdge.evidence_ids.length} parsed {selectedEdge.type.toLowerCase()} relationships</p><ul className="architecture-edge-evidence">{selectedEdge.evidence_ids.map(id=>{const edge=graph.edges.find(e=>e.id===id);const source=graph.nodes.find(n=>n.id===edge?.source);const target=graph.nodes.find(n=>n.id===edge?.target);const span=edge?.span||source?.span;return <li key={id}><strong>{source?.name||edge?.source||id} → {target?.name||edge?.target}</strong>{span&&<small>{span.file_path}:{span.line_start}–{span.line_end}</small>}</li>;})}</ul></section>}
   <details className="architecture-responsibilities"><summary>Component responsibilities and coverage</summary><p>{result.coverage.included} of {result.coverage.context} context nodes assigned · {result.coverage.files} files in the snapshot.</p>{result.components.map(c=><button className="plain-list-row" key={c.id} onClick={()=>setSelected(c.id)}><div><strong>{c.name}</strong><small><FormattedText inline>{c.responsibility}</FormattedText></small></div><span>{c.files.length} files</span></button>)}</details>
   {result.limitations.length>0&&<div className="architecture-limitations"><h3>What the source does not establish</h3><ul>{result.limitations.map((item,i)=><li key={i}>{item}</li>)}</ul></div>}
  </>}
 </section>;
}
