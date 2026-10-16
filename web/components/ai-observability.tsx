"use client";
import { useEffect, useState } from 'react';
import { api, AIMetrics } from '../lib/api';
export default function AIObservability(){
 const [value,setValue]=useState<AIMetrics|null>(null),[error,setError]=useState(''),[busy,setBusy]=useState(false);
 async function refresh(){setBusy(true);setError('');try{setValue(await api.aiMetrics());}catch(e){setError((e as Error).message);}finally{setBusy(false);}}
 useEffect(()=>{void refresh();},[]);
 return <section className="product-card ai-observability"><div className="card-heading"><div><small>LAST 24 HOURS</small><h2>AI request health</h2><p>Provider latency, errors, retries, cache reuse, and token usage.</p></div><button className="button" disabled={busy} onClick={refresh}>{busy?'Refreshing…':'Refresh metrics'}</button></div>{error&&<p className="notice">{error}</p>}{value&&<>
  <div className="ai-metrics-grid">{[['Requests',value.requests],['Cached responses',value.cache_hits],['Errors / paused',value.errors],['Tokens used',value.total_tokens],['95th percentile',value.p95_latency_ms+' ms'],['Estimated cost',value.estimated_cost===null?'Not available':'$'+value.estimated_cost.toFixed(4)]].map(([label,number])=><div key={label}><small>{label}</small><strong>{number}</strong></div>)}</div>
  {value.circuits.map((c,i)=><p className="notice" key={i}>{c.provider} / {c.model}: temporarily paused after repeated failures. Retry in {c.retry_in_seconds} seconds.</p>)}
  <div className="ai-request-table"><table><thead><tr><th>Provider / model</th><th>Status</th><th>Attempts</th><th>Latency</th><th>Tokens</th></tr></thead><tbody>{value.recent.map(e=><tr key={e.id}><td>{e.provider}<small>{e.model}</small></td><td>{e.status.replaceAll('_',' ')}</td><td>{e.attempts}</td><td>{e.latency_ms} ms</td><td>{e.usage?.total_tokens??'—'}</td></tr>)}</tbody></table></div>{!value.recent.length&&<p className="muted">New provider requests will appear here. Historical requests from before this feature are not backfilled.</p>}<p className="map-footnote">Up to {value.event_limit} recent events. Costs are shown only when the provider supplies an estimate; unavailable costs are not treated as zero. Prompt text and credentials are not displayed.</p>
 </>}</section>;
}
