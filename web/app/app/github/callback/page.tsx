"use client";
import { useEffect, useRef, useState } from 'react';
import Link from 'next/link';
import { api } from '../../../../lib/api';

export default function GitHubCallback(){
 const started=useRef(false),[error,setError]=useState('');
 useEffect(()=>{
  if(started.current)return;started.current=true;
  const params=new URLSearchParams(window.location.search),code=params.get('code'),state=params.get('state');
  window.history.replaceState(null,'','/app/github/callback');
  if(params.has('error')||!code||!state){setError('GitHub authorization was cancelled or incomplete. Connect again from Settings.');return;}
  api.completeGitHub(code,state).then(()=>window.location.replace('/app/settings?github=connected')).catch(e=>setError(e.message));
 },[]);
 return <main className="auth-page"><section className="auth-card"><h1>{error?'GitHub needs attention':'Connecting GitHub…'}</h1><p role={error?'alert':'status'}>{error||'Finishing authorization for your signed-in account.'}</p>{error&&<Link className="button" href="/app/settings">Return to Settings</Link>}</section></main>;
}
