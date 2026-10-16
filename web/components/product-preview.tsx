"use client";

import { useState } from "react";
import { ArrowUpRight, Check, Code2, FileCode2, GitBranch, Layers3, Network, Search, ShieldCheck } from "lucide-react";

const nodes = [
  { id: "api", x: 72, y: 135, label: "api.py", sub: "Create ingestion job", code: "@app.post(\"/jobs\")\ndef create_job(request, background_tasks):\n    job = jobs.create(request.repo_url)\n    background_tasks.add_task(process_job, job[\"id\"])\n    return job" },
  { id: "worker", x: 338, y: 135, label: "worker.py", sub: "Process repository", code: "def process_job(job_id):\n    job = jobs.get(job_id)\n    artifact = analyze_repository(job[\"repo_path\"])\n    ArtifactStore().save(artifact)" },
  { id: "analyzer", x: 606, y: 47, label: "analyzer.py", sub: "Build code graph", code: "class RepositoryAnalyzer:\n    def analyze(self, repo_path):\n        # Extract Python AST facts\n        # Build typed nodes and edges\n        return artifact" },
  { id: "storage", x: 606, y: 223, label: "storage.py", sub: "Save source evidence", code: "class ArtifactStore:\n    def save(self, artifact):\n        # Persist files, symbols, and graph\n        # Preserve source spans\n        session.commit()" },
];

export default function ProductPreview() {
  const [tab, setTab] = useState("architecture");
  const [selected, setSelected] = useState("worker");
  const node = nodes.find((item) => item.id === selected)!;
  return (
    <div className="product-preview" id="preview">
      <div className="preview-chrome"><div className="window-dots"><i /><i /><i /></div><span><ShieldCheck size={12} /> Repository workbench</span><span className="preview-example">Interactive preview</span></div>
      <div className="preview-shell">
        <aside className="preview-sidebar">
          <div className="preview-workspace"><img src="/icon.svg" width="27" height="27" alt="" /><strong>Engineering</strong><span>⌄</span></div>
          <div className="preview-search"><Search size={13} /> Find a connection <kbd>⌘ K</kbd></div>
          <span className="preview-label">WORKSPACE</span>
          <div className="preview-nav-item active"><Network size={15} /> Architecture <span>4</span></div>
          <div className="preview-nav-item"><FileCode2 size={15} /> Source explorer</div>
          <div className="preview-nav-item"><GitBranch size={15} /> Change impact</div>
          <div className="preview-nav-item"><Layers3 size={15} /> Quality insights</div>
          <div className="preview-sidebar-note"><span className="green-dot" /> Every connection has a source.</div>
        </aside>
        <div className="preview-main">
          <div className="preview-breadcrumb">Workspace <span>/</span> repo-intelligence <span>/</span> <strong>Overview</strong></div>
          <div className="preview-title"><div><h3>The big picture, in focus.</h3><p>Explore how an ingestion request moves through the code.</p></div><span className="preview-indexed"><Check size={12} /> Example · Python</span></div>
          <div className="preview-tabs" role="tablist" aria-label="Product preview views">
            {[{ id: "architecture", icon: Network, label: "Architecture" }, { id: "impact", icon: GitBranch, label: "Impact analysis" }, { id: "source", icon: Code2, label: "Source evidence" }].map((item) => <button key={item.id} type="button" role="tab" aria-selected={tab === item.id} aria-controls="preview-panel" onClick={() => setTab(item.id)}><item.icon size={14} />{item.label}</button>)}
          </div>
          <div id="preview-panel" role="tabpanel" className="preview-panel">
            {tab !== "source" ? <div className="preview-graph">
              <div className="graph-context"><span className={tab === "impact" ? "amber-dot" : "green-dot"} />{tab === "impact" ? "Change worker.py → review connected files" : "Request → processing → graph & storage"}</div>
              <svg viewBox="0 0 870 330" aria-label="Example ingestion workflow. Select a file to inspect its role.">
                <defs><marker id="graph-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="5" markerHeight="5" orient="auto-start-reverse"><path d="M0 0 L10 5 L0 10" fill={tab === "impact" ? "#b88939" : "#9baba6"} /></marker></defs>
                <g fill="none" stroke={tab === "impact" ? "#b88939" : "#c1d0cb"} strokeWidth="1.8" markerEnd="url(#graph-arrow)">
                  <path d="M264 167H337" /><path d="M530 167H554Q574 167 574 147V100Q574 79 595 79H605" /><path d="M530 167H554Q574 167 574 187V233Q574 255 595 255H605" />
                </g>
                <text x="287" y="153" className="graph-edge-label">calls</text><text x="574" y="38" className="graph-edge-label">analyzes</text><text x="575" y="293" className="graph-edge-label">persists</text>
                {nodes.map((item) => <g key={item.id} tabIndex={0} role="button" aria-label={`Inspect ${item.label}`} aria-pressed={selected === item.id} onClick={() => setSelected(item.id)} onKeyDown={(event) => { if (event.key === "Enter" || event.key === " ") { event.preventDefault(); setSelected(item.id); } }} className={`graph-file ${selected === item.id ? "selected" : ""}`}>
                  <rect x={item.x} y={item.y} width="192" height="64" rx="9" />
                  <rect x={item.x + 12} y={item.y + 13} width="27" height="27" rx="6" className="graph-file-icon" />
                  <text x={item.x + 19} y={item.y + 31} className="graph-code-icon">⌘</text>
                  <text x={item.x + 48} y={item.y + 26} className="graph-file-name">{item.label}</text>
                  <text x={item.x + 48} y={item.y + 43} className="graph-file-description">{item.sub}</text>
                </g>)}
              </svg>
              <div className="graph-inspector"><span><FileCode2 size={14} /><strong>{node.label}</strong><span>{node.sub}</span></span><button type="button" onClick={() => setTab("source")}>View source <ArrowUpRight size={13} /></button></div>
            </div> : <div className="preview-source"><div className="preview-source-tabs">{nodes.map((item) => <button type="button" key={item.id} className={selected === item.id ? "active" : ""} onClick={() => setSelected(item.id)}>{item.label}</button>)}</div><pre><code>{node.code}</code></pre><div className="source-caption"><ShieldCheck size={13} /> Illustrative code preview. Import a repository to explore its actual source.</div></div>}
          </div>
          <div className="preview-footer"><span><span className="green-dot" /> Deterministic analysis. Traceable evidence.</span><a href="/app">Explore your repository <ArrowUpRight size={13} /></a></div>
        </div>
      </div>
    </div>
  );
}
