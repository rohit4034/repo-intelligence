"use client";
import { Layers3 } from 'lucide-react';
import { TechStack } from '../lib/api';

const categories:Record<string,string>={language:'Languages',framework:'Frameworks',runtime:'Runtime APIs',ai:'AI & model tooling',data:'Data access',tooling:'Developer tools',testing:'Testing',library:'Libraries'};
export default function TechStackPanel({stack}:{stack?:TechStack}){
 return <section className="product-card tech-stack-panel"><div className="card-heading"><div><small>DETECTED FROM YOUR REPOSITORY</small><h2>Tech stack</h2><p>The languages and tools present in this imported snapshot.</p></div><Layers3 size={23}/></div>
  {!stack?.items.length?<p className="muted">No recognized technology evidence is available in this snapshot. Dependency files and additional detection rules can improve coverage.</p>:<>
   <div className="tech-stack-groups">{Object.entries(categories).map(([id,label])=>{const items=stack.items.filter(item=>item.category===id);return items.length>0&&<div className="tech-stack-group" key={id}><h3>{label}</h3><div>{items.map(item=><details className="technology" key={item.id}><summary><strong>{item.name}</strong><span>{item.versions.length?item.versions.join(' / '):item.category==='language'?'Source language':item.basis==='imported'?'Observed import · version unknown':'Version not captured'}</span></summary><p>{item.basis==='declared'?'Declared in dependency files. This does not confirm the installed or deployed version.':item.basis==='imported'?'Identified from an import in the source. No installed version is established.':'Identified from analyzed source files.'}</p><ul>{item.evidence.map((e,index)=><li key={index}><code>{e.file_path}</code><small>{e.detail}</small></li>)}</ul></details>)}</div></div>;})}</div>
   <p className="map-footnote">{stack.note}</p>
  </>}
 </section>;
}
