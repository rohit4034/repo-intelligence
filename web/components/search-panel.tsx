"use client";
import { useEffect, useRef, useState } from 'react';
import { api, Evidence, SearchResult } from '../lib/api';
import { ModelPicker } from './ai-settings';
import FormattedText from './formatted-text';

export function EvidenceCards({items}:{items:Evidence[]}){return <div className="evidence-list">{items.map(item=><details key={item.evidence_id+item.file_path}><summary><span className="badge">{item.evidence_id}</span><strong>{item.name}</strong><small>{item.file_path}:{item.line_start}–{item.line_end}</small></summary><pre>{item.text}</pre></details>)}</div>;}

const modeLabels:Record<string,string>={hybrid:'Graph + keywords + NVIDIA semantic retrieval',graph:'Graph relationships',keyword:'Source keywords',vector:'NVIDIA semantic retrieval'};

export default function SearchPanel({projectId,readonly=false}:{projectId:string;readonly?:boolean}) {
 const [query,setQuery]=useState('');
 const [mode,setMode]=useState('hybrid');
 const [model,setModel]=useState('');
 const [useAI,setUseAI]=useState(true);
 const [result,setResult]=useState<SearchResult|null>(null);
 const [busy,setBusy]=useState(false);
 const [error,setError]=useState('');
 const lastSearch=useRef<{query:string;mode:string;useAI:boolean;model:string}|null>(null);
 const retryAfterIndex=useRef(false);
 async function runSearch(input={query,mode,useAI,model}){
  lastSearch.current=input;setBusy(true);setError('');
  try{setResult(await api.search(projectId,input.query,input.mode,input.useAI,input.model||undefined));}
  catch(e){setError((e as Error).message);}finally{setBusy(false);}
 }
 async function retrySemantic(){
  if(!lastSearch.current)return;
  if(result?.semantic.status==='not_indexed'){
   setError('');retryAfterIndex.current=true;
   try{await api.index(projectId);setIndex({status:'indexing',indexed:0,total:0,error:''});}
   catch(e){retryAfterIndex.current=false;setError((e as Error).message);}
  }else await runSearch(lastSearch.current);
 }
 const rerunSearch=useRef(runSearch);rerunSearch.current=runSearch;

 const [index,setIndex]=useState<{status:string;indexed:number;total:number;error:string}|null>(null);
 useEffect(()=>{
  let stopped=false;setResult(null);setIndex(null);lastSearch.current=null;retryAfterIndex.current=false;
  const refresh=()=>api.searchStatus(projectId).then(r=>{if(!stopped){
   setIndex(r);
   if(retryAfterIndex.current&&r.status==='ready'&&lastSearch.current){retryAfterIndex.current=false;void rerunSearch.current(lastSearch.current);}
   else if(retryAfterIndex.current&&r.status==='error'){retryAfterIndex.current=false;setError(r.error);}
  }}).catch(()=>{});
  refresh();const timer=setInterval(refresh,4000);
  return()=>{stopped=true;retryAfterIndex.current=false;clearInterval(timer);};
 },[projectId]);
 const warnings=Array.from(new Set([...(result?.warnings||[]),...(result?.explanation?.warnings||[])]));
 return <>
  <div className="section-intro"><small>ASK, THEN INSPECT THE EVIDENCE</small><h2>Find and understand the code.</h2><p>Ask about a concept such as AI inference. Hybrid search combines graph relationships, source keywords, and NVIDIA embeddings, then explains the supporting evidence.</p></div>
  <div className="index-status"><div><strong>NVIDIA semantic index: {index?.status.replaceAll('_',' ')||'checking'}</strong><p>{index?.indexed||0} of {index?.total||0} source passages · New imports build this automatically.</p></div><button className="button" disabled={readonly||index?.status==='indexing'} onClick={async()=>{try{await api.index(projectId);setIndex({status:'indexing',indexed:0,total:0,error:''});}catch(e){setError((e as Error).message);}}}>{index?.status==='indexing'?'Building index…':index?.status==='error'?'Retry NVIDIA indexing':index?.status==='ready'?'Rebuild search index':'Build search index'}</button></div>
  {index?.error&&<p className="notice">{index.error}</p>}
  <div className="report-ai-options"><label className="checkbox-label"><input type="checkbox" checked={useAI} onChange={e=>setUseAI(e.target.checked)} disabled={busy}/>Explain the matches with AI</label>{useAI&&<ModelPicker purpose="questions" value={model} onChange={setModel} disabled={busy}/>}</div>
  <form className="search-form" onSubmit={e=>{e.preventDefault();retryAfterIndex.current=false;setResult(null);void runSearch();}}>
   <input aria-label="Search repository" placeholder="Where does AI inference happen, and how does it work?" value={query} onChange={e=>setQuery(e.target.value)} required/>
   <select aria-label="Search mode" value={mode} onChange={e=>setMode(e.target.value)} disabled={busy}><option value="hybrid">Hybrid</option><option value="graph">Graph</option><option value="keyword">Keyword</option><option value="vector">Semantic / vector</option></select>
   <button className="button primary" disabled={busy||readonly}>{busy?'Finding and explaining evidence…':useAI?'Search & explain':'Search'}</button>
  </form>
  {error&&<p className="notice" role="alert">{error}</p>}
  {result&&<>
   <p className="muted">{result.results.length} source matches · {result.fallback?'Graph + keyword fallback':modeLabels[result.mode]||result.mode}</p>
   {result.fallback&&<div className="semantic-fallback" role="status"><div><strong>NVIDIA embeddings unavailable · using graph and keyword retrieval</strong><p>Your source evidence and AI explanation can still use these matches.</p></div><button className="button" onClick={retrySemantic} disabled={readonly||busy||index?.status==='indexing'}>{index?.status==='indexing'?'Rebuilding NVIDIA index…':busy?'Retrying NVIDIA…':'Retry NVIDIA'}</button></div>}
   {warnings.map(w=><p className="notice" key={w}>{w}</p>)}
   {result.explanation&&<section className="ai-report-summary search-explanation"><span className="badge">{result.explanation.model?'AI explanation · '+[result.explanation.provider,result.explanation.model].filter(Boolean).join(' / '):'Source evidence'}</span><h3>What the code does</h3><FormattedText>{result.explanation.answer}</FormattedText>{result.explanation.mode!=='graph_first_hybrid_ai'&&<button className="button" disabled={readonly||busy} onClick={()=>{if(lastSearch.current)void runSearch(lastSearch.current);}}>Retry AI explanation</button>}</section>}
   <EvidenceCards items={result.explanation?.evidence||result.results}/>
   {!result.results.length&&<div className="empty-state">No supporting source matches for this query.{result.mode!=='hybrid'?' Select Hybrid to combine graph, keyword, and semantic retrieval.':' Try a responsibility, a function name, or a concrete example of the behavior.'}</div>}
  </>}
 </>;
}
