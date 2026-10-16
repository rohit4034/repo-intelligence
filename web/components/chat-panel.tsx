"use client";
import { useEffect, useRef, useState } from 'react';
import { Plus, Sparkles, X } from 'lucide-react';
import { api, Account, ChatMessage, ChatResponse, Conversation } from '../lib/api';
import { ModelPicker } from './ai-settings';
import FormattedText from './formatted-text';
import { EvidenceCards } from './search-panel';

export default function ChatPanel({projectId,account,onClose}:{projectId:string;account:Account;onClose:()=>void}){
 const [sessions,setSessions]=useState<Conversation[]>([]),[session,setSession]=useState('');
 const [messages,setMessages]=useState<ChatMessage[]>([]),[question,setQuestion]=useState('');
 const [model,setModel]=useState(''),[busy,setBusy]=useState(false),[loading,setLoading]=useState(true),[error,setError]=useState('');
 const [before,setBefore]=useState<number|null>(null),[batch,setBatch]=useState(false);
 const [batchResults,setBatchResults]=useState<{question:string;response?:ChatResponse;error?:string}[]>([]);
 const pending=useRef<{session:string;text:string;model:string;id:string}|null>(null);
 const storageKey=`repo-chat:${account.id}:${projectId}`;
 async function open(id:string){
  setLoading(true);setError('');setBatchResults([]);setBatch(false);
  try{const value=await api.conversation(projectId,id);setSession(id);setMessages(value.messages);setBefore(value.next_before);localStorage.setItem(storageKey,id);}
  catch(e){setError((e as Error).message);}finally{setLoading(false);}
 }
 useEffect(()=>{let active=true;
  api.conversations(projectId).then(async rows=>{if(!active)return;setSessions(rows);const saved=localStorage.getItem(storageKey);const id=rows.find(r=>r.id===saved)?.id||rows[0]?.id;
   if(id){const value=await api.conversation(projectId,id);if(active){setSession(id);setMessages(value.messages);setBefore(value.next_before);}}
  }).catch(e=>{if(active)setError((e as Error).message);}).finally(()=>{if(active)setLoading(false);});
  return()=>{active=false;};
 },[projectId,storageKey]);
 async function start(){
  setBusy(true);setError('');
  try{const row=await api.newConversation(projectId);setSessions(rows=>[row,...rows]);setSession(row.id);setMessages([]);setBefore(null);setBatchResults([]);localStorage.setItem(storageKey,row.id);}
  catch(e){setError((e as Error).message);}finally{setBusy(false);}
 }
 async function send(){
  if(!question.trim()||busy)return;const text=question.trim();setBusy(true);setError('');
  try{
   if(batch){
    const questions=text.split('\n').map(q=>q.trim()).filter(Boolean);
    if(questions.some(q=>q.length>2000))throw new Error('Keep each question under 2,000 characters.');
    if(questions.length>8)throw new Error('Use up to 8 questions per batch, one per line.');
    const value=await api.batchChat(projectId,questions,model||undefined);
    setBatchResults(value.results.map(r=>({question:questions[r.index],response:r.response,error:r.error})));setQuestion('');
   }else{
    let id=session;if(!id){const row=await api.newConversation(projectId);id=row.id;setSession(id);localStorage.setItem(storageKey,id);}
    const previous=pending.current;const requestId=previous&&previous.session===id&&previous.text===text&&previous.model===model?previous.id:crypto.randomUUID();
    pending.current={session:id,text,model,id:requestId};
    const response=await api.chat(projectId,text,model||undefined,id,requestId);pending.current=null;
    setMessages(rows=>[...rows,{id:requestId,sequence:rows.length,role:'user',text,created_at:new Date().toISOString()},
     {id:'reply-'+requestId,sequence:rows.length+1,role:'assistant',text:response.answer,created_at:new Date().toISOString(),response}]);
    setQuestion('');
   }
   setSessions(await api.conversations(projectId));
  }catch(e){setError((e as Error).message);}finally{setBusy(false);}
 }
 function reply(value:ChatResponse){return <><small className="answer-model">{value.model?[value.provider,value.model].filter(Boolean).join(' / '):'Source evidence'}{value.cache_hit?' · cached reply':''}</small><FormattedText>{value.answer}</FormattedText>{value.warnings?.map(w=><p className="notice" key={w}>{w}</p>)}{value.evidence?.length>0&&<details className="chat-sources"><summary>Inspect {value.evidence.length} sources</summary><EvidenceCards items={value.evidence}/></details>}</>;}
 return <aside className="repo-chat conversation-panel"><div className="card-heading"><div><small>SAVED CONVERSATIONS · SOURCE EVIDENCE</small><h2><Sparkles size={19}/>Ask this repository</h2></div><button className="icon-button" aria-label="Close assistant" onClick={onClose}><X size={19}/></button></div>
  <div className="conversation-select"><label>Conversation<select aria-label="Saved conversations" value={session} disabled={busy||loading} onChange={e=>void open(e.target.value)}><option value="">Start a conversation</option>{sessions.map(row=><option key={row.id} value={row.id}>{row.title} · {row.turns} replies</option>)}</select></label><button className="button" disabled={busy||loading||account.role==='viewer'} onClick={start}><Plus size={14}/>New chat</button></div>
  <p className="chat-history-note">Saved privately to your account for this project. Follow-ups use up to 12 recent messages; every new reply checks current source evidence.</p>
  <div className="chat-thread" aria-label="Conversation messages" aria-live="polite">
   {before!==null&&<button className="button" disabled={loading} onClick={async()=>{setLoading(true);try{const value=await api.conversation(projectId,session,before);setMessages(rows=>[...value.messages,...rows]);setBefore(value.next_before);}catch(e){setError((e as Error).message);}finally{setLoading(false);}}}>Load earlier messages</button>}
   {loading?<p>Loading saved messages…</p>:!messages.length&&!batchResults.length?<div className="chat-welcome"><strong>Start with a question about the code.</strong><p>Try “Where does AI inference happen?” Then ask follow-ups or reopen this conversation later.</p></div>:messages.map(message=><article className={'chat-message '+message.role} key={message.id}><small>{message.role==='user'?'You':'Repository assistant'}</small>{message.role==='assistant'&&message.response?reply(message.response):<p>{message.text}</p>}</article>)}
   {batchResults.map((item,i)=><article className="chat-message assistant" key={i}><strong>{item.question}</strong>{item.response?<>{reply(item.response)}<button className="button" onClick={()=>{setBatch(false);if(item.response?.conversation_id)void open(item.response.conversation_id);}}>Continue this conversation</button></>:<p className="notice">{item.error}</p>}</article>)}
   {busy&&<p role="status">{batch?'Answering independent questions concurrently…':'Reading evidence and conversation context…'}</p>}
  </div>
  {error&&<p className="notice" role="alert">{error} Retry the question or reopen the saved conversation.</p>}
  <form className="chat-composer" onSubmit={e=>{e.preventDefault();void send();}}><ModelPicker purpose="questions" value={model} onChange={setModel} disabled={busy}/><label className="checkbox-label"><input type="checkbox" checked={batch} disabled={busy} onChange={e=>setBatch(e.target.checked)}/>Batch questions</label>{batch&&<small>Up to 8 questions, one per line. Each starts a separate saved conversation.</small>}<textarea aria-label="Question about repository" value={question} onChange={e=>setQuestion(e.target.value)} placeholder={batch?'One question per line':'Ask a question or continue the conversation…'} maxLength={batch?16000:2000} required disabled={busy}/><button className="button primary" disabled={busy||loading||account.role==='viewer'}>{busy?'Working…':batch?'Answer batch':'Ask repository'}</button></form>
 </aside>;
}
