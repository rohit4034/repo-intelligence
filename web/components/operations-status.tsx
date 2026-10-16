"use client";
import {useEffect,useState} from 'react';
import {api,OperationsStatus} from '../lib/api';
export default function OperationsStatusPanel(){
 const [status,setStatus]=useState<OperationsStatus|null>(null),[error,setError]=useState('');
 async function load(){setError('');try{setStatus(await api.operationsStatus());}catch(e){setError((e as Error).message);}}
 useEffect(()=>{load();},[]);
 return <section className="product-card" aria-label="Operational health"><div className="card-heading"><div><h2>Operational health</h2><p>Database, imports, and recent service failures.</p></div><button className="button" onClick={load}>Refresh</button></div>{error&&<p className="notice" role="alert">{error}</p>}{status&&<><dl className="account-details"><div><dt>Database</dt><dd>{status.database}</dd></div><div><dt>Imports</dt><dd>{status.jobs.queued} queued · {status.jobs.running} running · {status.jobs.failed} need attention</dd></div></dl>{status.events.length?<><h3>Recent failures</h3>{status.events.slice(0,8).map(event=><div className="plain-list-row" key={event.id}><div><strong>{event.kind==='ingestion_failed'?'Import failed':'Request failed'}</strong><small>{new Date(event.created_at*1000).toLocaleString()} · {event.error_type}</small><small>Reference: {event.reference}</small></div></div>)}</>:<p>No recorded service failures.</p>}<p className="github-note">{status.note}</p></>}</section>;
}
