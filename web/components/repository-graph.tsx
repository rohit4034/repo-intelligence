"use client";
import { useEffect, useMemo, useState } from 'react';
import { ReactFlow, Background, Controls, MiniMap, MarkerType, Position } from '@xyflow/react';
import dagre from '@dagrejs/dagre';
import '@xyflow/react/dist/style.css';
import { api, FunctionRecord, RepoGraph } from '../lib/api';

export default function RepositoryGraph({ graph, functions, mode='architecture', filesOnly=false }: {graph:RepoGraph; functions:FunctionRecord[]; mode?:'architecture'|'flow'|'impact';filesOnly?:boolean}) {
 const [scale,setScale]=useState(filesOnly?'files':'areas');const [focus,setFocus]=useState('');const [selected,setSelected]=useState('');const [filter,setFilter]=useState('');
 const candidates=useMemo(()=>functions.filter(fn=>!fn.qualified_name.includes('callback@')).sort((a,b)=>a.file_path.localeCompare(b.file_path)),[functions]);
 useEffect(()=>{setFocus(candidates[0]?.id||'');setSelected('');},[candidates]);
 const view=useMemo(()=>{
  let nodes=graph.nodes;let edges=graph.edges;
  if(mode==='architecture') {
   nodes=nodes.filter(node=>['file','module','database','external_resource','route'].includes(node.type));
   const owner=new Map(graph.nodes.map(node=>[node.id,node.type==='file'?node.id:graph.nodes.find(n=>n.type==='file'&&n.span?.file_path===node.span?.file_path)?.id]));
   const mapped=edges.filter(e=>['IMPORTS','CALLS','READS','WRITES','USES','ROUTES_TO'].includes(e.type)).map(e=>({...e,source:owner.get(e.source)||e.source,target:owner.get(e.target)||e.target}));
   const ids=new Set(nodes.map(n=>n.id));const seen=new Set<string>();
   edges=mapped.filter(e=>{const key=e.source+e.target+e.type;if(e.source===e.target||!ids.has(e.source)||!ids.has(e.target)||seen.has(key))return false;seen.add(key);return true;});
  }else{
   const allowed=new Set(['CALLS','ROUTES_TO','READS','WRITES','USES',...(mode==='impact'?['REFERENCES','TESTS']:[])]);
   edges=edges.filter(e=>allowed.has(e.type));const reached=new Set([focus]);
   for(let depth=0;depth<(mode==='impact'?4:7);depth++) {const previous=new Set(reached);edges.forEach(e=>{if(previous.has(mode==='impact'?e.target:e.source))reached.add(mode==='impact'?e.source:e.target);});}
   nodes=nodes.filter(n=>reached.has(n.id));edges=edges.filter(e=>reached.has(e.source)&&reached.has(e.target));
  }
  if(mode==='architecture'&&scale==='areas'){
   const groups=new Map<string,RepoGraph['nodes'][number]>();const mapping=new Map<string,string>();
   nodes.forEach(n=>{const path=n.span?.file_path||n.name;const parts=path.split('/');const area=n.type==='file'?(parts.length===1?'Root files':parts.slice(0,parts[1]==='public'?2:1).join('/')):'Referenced components';const id='area:'+area;mapping.set(n.id,id);if(!groups.has(id))groups.set(id,{id,type:n.type==='file'?'area':'external_resource',name:area});});
   const seen=new Set<string>();edges=edges.map(e=>({...e,source:mapping.get(e.source)||e.source,target:mapping.get(e.target)||e.target})).filter(e=>{const key=e.source+'|'+e.target;if(e.source===e.target||seen.has(key))return false;seen.add(key);return true;});nodes=Array.from(groups.values());
  }
  if(filter.trim()){const matching=new Set(nodes.filter(n=>(n.name+' '+n.span?.file_path).toLowerCase().includes(filter.toLowerCase())).map(n=>n.id));nodes=nodes.filter(n=>matching.has(n.id));edges=edges.filter(e=>matching.has(e.source)&&matching.has(e.target));}
  const total=nodes.length;nodes=nodes.slice(0,90);const visible=new Set(nodes.map(n=>n.id));edges=edges.filter(e=>visible.has(e.source)&&visible.has(e.target)).slice(0,180);
  const layout=new dagre.graphlib.Graph();layout.setGraph({rankdir:'LR',nodesep:35,ranksep:100,marginx:35,marginy:35});layout.setDefaultEdgeLabel(()=>({}));nodes.forEach(n=>layout.setNode(n.id,{width:205,height:78}));edges.forEach(e=>layout.setEdge(e.source,e.target));dagre.layout(layout);
  return {total,originals:nodes,nodes:nodes.map(n=>({id:n.id,position:{x:layout.node(n.id).x-102,y:layout.node(n.id).y-39},sourcePosition:Position.Right,targetPosition:Position.Left,data:{label:<div className="map-node"><small>{n.type==='file'?'SOURCE FILE':n.type==='area'?'SOURCE AREA':n.id.startsWith('area:')?'REFERENCED COMPONENTS':n.type.replace('_',' ').toUpperCase()}</small><strong>{n.name||'External module'}</strong></div>},style:{width:205,borderRadius:12,border: n.id===focus&&mode!=='architecture'?'2px solid #157c70':'1px solid #cfdfd8',background:n.id===focus&&mode!=='architecture'?'#e3f3ec':'#fff',boxShadow:'0 3px 10px #172e2410'},ariaLabel:n.name})),edges:edges.map(e=>({id:e.id,source:e.source,target:e.target,type:'smoothstep',label:({IMPORTS:'depends on',CALLS:'calls',READS:'reads',WRITES:'writes',USES:'uses',ROUTES_TO:'routes to',REFERENCES:'references',TESTS:'tests'} as Record<string,string>)[e.type]||e.type.toLowerCase(),markerEnd:{type:MarkerType.ArrowClosed,color:'#63988a'},style:{stroke:'#63988a'},labelStyle:{fontSize:11,fill:'#52645e'}}))};
 },[graph,mode,focus,filter,scale]);
 const node=view.originals.find(n=>n.id===selected);const fn=functions.find(f=>f.id===selected);
 const connected=view.edges.length;
 return <div className="graph-section"><div className="graph-toolbar">{mode==='architecture'&&!filesOnly&&<div className="map-level" role="group" aria-label="Architecture detail"><button className={scale==='areas'?'selected':''} onClick={()=>{setScale('areas');setSelected('');}}>System view</button><button className={scale==='files'?'selected':''} onClick={()=>{setScale('files');setSelected('');}}>Files & libraries</button></div>}{mode!=='architecture'&&<label>{mode==='flow'?'Where does the flow start?':'What are you planning to change?'}<select value={focus} onChange={e=>{setFocus(e.target.value);setSelected('');}}>{candidates.map(fn=><option key={fn.id} value={fn.id}>{fn.qualified_name} · {fn.file_path}</option>)}</select></label>}<label className="graph-search">Find in this map<input value={filter} onChange={e=>setFilter(e.target.value)} placeholder="Search files or functions" /></label></div>
 <div className="map-summary"><span className="status-dot" />{mode==='architecture'?`${view.total} components · ${connected} visible connections`:mode==='impact'?`${Math.max(0,view.total-1)} upstream components could be affected`:`${view.total} components in this call flow`}<span>Scroll to zoom · drag to pan · select a node</span></div>
 {view.nodes.length?<div className="graph-canvas" role="region" aria-label={`${mode} graph`}><ReactFlow key={mode+focus+filter+scale+graph.nodes.length} nodes={view.nodes} edges={view.edges} fitView fitViewOptions={{padding:.24,maxZoom:1.05}} minZoom={.1} maxZoom={1.8} nodesDraggable={false} nodesConnectable={false} onNodeClick={(_,n)=>setSelected(n.id)} proOptions={{hideAttribution:true}}><Background color="#d5e1db" gap={22}/><Controls showInteractive={false}/><MiniMap pannable zoomable nodeColor="#c1dfd2" maskColor="#f6faf8bb"/></ReactFlow></div>:<div className="empty-state">No matching components. Try another starting point or clear the filter.</div>}
 {view.total>90&&<p className="muted">Showing 90 of {view.total} components. Use the search to narrow the map.</p>}
 {mode!=='architecture'&&connected===0&&<p className="notice">No resolved {mode==='impact'?'upstream callers':'outgoing calls'} in this snapshot. This does not prove there are no runtime connections.</p>}
 <p className="map-footnote">{mode==='architecture'?'Connections come from source imports and resolved calls.':'This map follows statically resolved relationships; dynamic calls can be missing.'} Select a component to inspect its evidence.</p>
 {node&&<section className="source-detail"><div className="card-heading"><div><small>SOURCE EVIDENCE</small><h3>{node.name}</h3></div><button className="button ghost" onClick={()=>setSelected('')}>Close</button></div><p>{node.type==='area'?'Source files grouped by folder':node.span?`${node.span.file_path}:${node.span.line_start}–${node.span.line_end}`:'External component identified from source references.'}</p>{node.type==='area'&&<div className="area-files">{graph.nodes.filter(n=>n.type==='file'&&(node.name==='Root files'?!n.name.includes('/'):n.name.startsWith(node.name+'/'))).map(n=><span key={n.id}>{n.name}</span>)}</div>}{node.name==='Referenced components'&&<div className="area-files">{graph.nodes.filter(n=>n.type==='module').map(n=><span key={n.id}>{n.name||'Unresolved module'}</span>)}</div>}{fn?.code?<pre>{fn.code}</pre>:<p className="muted">{node.type==='file'?'Select a function in Flows or Impact for the extracted source excerpt.':'This node has no extracted function body.'}</p>}</section>}
 </div>;
}
