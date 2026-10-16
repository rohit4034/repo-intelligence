"use client";
import { useEffect, useState } from 'react';
import { Github, ExternalLink, Lock, RefreshCw } from 'lucide-react';
import { api, GitHubStatus, GitHubRepository } from '../lib/api';

export default function GitHubConnection({admin=false,onSelect}:{admin?:boolean;onSelect?:(repo:GitHubRepository)=>void}){
 const [status,setStatus]=useState<GitHubStatus|null>(null),[repos,setRepos]=useState<GitHubRepository[]>([]),[next,setNext]=useState<number|null>(null),[error,setError]=useState(''),[busy,setBusy]=useState(false),[filter,setFilter]=useState('');
 useEffect(()=>{let stopped=false;api.githubStatus().then(value=>{if(!stopped)setStatus(value);}).catch(e=>{if(!stopped)setError(e.message);});return()=>{stopped=true;};},[]);
 async function connect(){setBusy(true);setError('');try{window.location.assign((await api.connectGitHub()).authorization_url);}catch(e){setError((e as Error).message);setBusy(false);}}
 async function load(page=1){setBusy(true);setError('');try{const result=await api.githubRepositories(page);setRepos(rows=>page===1?result.repositories:[...rows,...result.repositories]);setNext(result.next_page);}catch(e){setError((e as Error).message);}finally{setBusy(false);}}
 async function disconnect(){setBusy(true);setError('');try{await api.disconnectGitHub();setRepos([]);setStatus(await api.githubStatus());}catch(e){setError((e as Error).message);}finally{setBusy(false);}}
 return <section className={onSelect?'github-picker':'product-card'} aria-label="GitHub connection"><div className="card-heading"><div><h2><Github size={20}/> GitHub connection</h2><p>{status?.connected?'Connected as @'+status.login:'Connect GitHub to browse repositories available to this app.'}</p></div>{status?.connected&&<span className="badge">Connected</span>}</div>
 {!status&&!error&&<p role="status">Checking GitHub connection…</p>}
 {status&&!status.configured&&<p className="notice">{admin?'Configure the GitHub App on the server to enable connections. See the GitHub setup guide in the repository.':'A workspace administrator needs to configure the GitHub App.'}</p>}
 {status?.configured&&<div className="toolbar"><button type="button" className="button" onClick={connect} disabled={busy}><Github size={16}/>{status.connected?'Reconnect GitHub':'Connect GitHub'}</button>{status.install_url&&<a className="button" href={status.install_url} target="_blank" rel="noreferrer">Choose repositories<ExternalLink size={14}/></a>}{status.connected&&!onSelect&&<button type="button" className="button" disabled={busy} onClick={disconnect}>Disconnect</button>}{status.connected&&onSelect&&<button type="button" className="button" disabled={busy} onClick={()=>load()}><RefreshCw size={14}/>Browse repositories</button>}</div>}
 {!onSelect&&<p className="github-note">The app reads repositories selected in GitHub. Disconnecting removes saved credentials; imported projects remain available to your workspace. Revoke app authorization in GitHub Settings to remove its access there.</p>}
 {onSelect&&repos.length>0&&<><label className="filter-input"><input aria-label="Filter GitHub repositories" value={filter} onChange={e=>setFilter(e.target.value)} placeholder="Find a repository…"/></label><div className="github-repository-list">{repos.filter(repo=>repo.full_name.toLowerCase().includes(filter.toLowerCase())).map(repo=><button type="button" className="plain-list-row" key={repo.id} onClick={()=>onSelect(repo)}><div><strong>{repo.full_name}</strong><small>{repo.description}</small></div>{repo.private&&<span className="badge"><Lock size={12}/>Private</span>}</button>)}</div>{next&&<button type="button" className="button" disabled={busy} onClick={()=>load(next)}>Load more repositories</button>}</>}
 {error&&<p className="notice" role="alert">{error}</p>}
 </section>;
}
