"use client";
import { useEffect, useState } from 'react';
import { api, IngestionJob } from '../lib/api';
export default function ImportHistory({readonly,activeJobId,onRetry}:{readonly:boolean;activeJobId:string;onRetry:(id:string)=>void}){
 const [jobs,setJobs]=useState<IngestionJob[]>([]),[error,setError]=useState('');
 useEffect(()=>{let stopped=false;api.jobs().then(rows=>{if(!stopped)setJobs(rows);}).catch(e=>{if(!stopped)setError(e.message);});return()=>{stopped=true;};},[activeJobId]);
 const failed=jobs.filter(job=>job.status==='failed').slice(0,5);
 if(!failed.length&&!error)return null;
 return <section className="product-card import-history" aria-label="Imports needing attention"><h2>Imports needing attention</h2>{error&&<p role="alert">{error}</p>}{failed.map(job=><div className="plain-list-row" key={job.id}><div><strong>{job.repo_path.replace('https://github.com/','')}</strong><small>{job.error||job.message}</small></div>{!readonly&&<button className="button" disabled={!!activeJobId} onClick={()=>onRetry(job.id)}>Retry import</button>}</div>)}</section>;
}
