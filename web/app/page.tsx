import Link from "next/link";
import { ArrowRight, ArrowUpRight, Check, CheckCheck, Code2, FileCode2, GitBranch, Github, Network, ScanLine, ShieldCheck, Workflow, MessageSquare, Layers3 } from "lucide-react";
import ProductPreview from "../components/product-preview";

const features = [
  { icon: Layers3, number: "01", title: "Know the stack. See the system.", copy: "Discover the languages and tools in a project, then explore an AI component map backed by source files and connections.", tags: ["Tech stack", "Hybrid architecture"] },
  { icon: MessageSquare, number: "02", title: "Ask. Follow up. Pick up later.", copy: "Get source-grounded answers, continue with context, and reopen your saved conversations whenever you return.", tags: ["Saved chats", "Source citations"] },
  { icon: FileCode2, number: "03", title: "See the evidence and the limits.", copy: "Inspect source lines, trace change impact, and read dependency reports that say when versions or files are missing.", tags: ["Honest reports", "Impact & flows"] },
];

export default function LandingPage() {
  return (
    <main className="landing">
      <nav className="landing-nav" aria-label="Main navigation">
        <Link href="/" className="landing-brand"><img src="/icon.svg" width="32" height="32" alt="" /><span>Repo Intelligence<span className="brand-period">.</span></span></Link>
        <div className="landing-nav-links"><a href="#product">Product</a><a href="#how-it-works">How it works</a><a href="#questions">FAQs</a></div>
        <div className="landing-nav-actions"><Link href="/app" className="nav-signin">Sign in</Link><Link href="/app" className="landing-button small">Open app <ArrowUpRight size={14} /></Link></div>
      </nav>

      <section className="landing-hero">
        <div className="hero-eyebrow"><span className="eyebrow-dot" /> A clearer way to understand your code <ArrowUpRight size={13} /></div>
        <h1>Know your code.<br /><span>Ask what’s next.</span></h1>
        <p>Import a public GitHub repository. See its tech stack and architecture.<br className="desktop-break" /> Ask questions, follow the evidence, and continue the conversation later.</p>
        <div className="hero-actions"><Link href="/app/projects?new=1" className="landing-button">Import a repository <ArrowRight size={17} /></Link><a href="#preview" className="landing-button secondary"><ScanLine size={17} /> Explore the preview</a></div>
        <div className="hero-scope"><Github size={14} /> Public GitHub repositories <span>·</span><Code2 size={14} /> Python · JavaScript · TypeScript · C++ · C#</div>
      </section>

      <section className="landing-preview-wrap" aria-label="Interactive product preview"><div className="preview-halo" /><ProductPreview /><div className="preview-under"><span><CheckCheck size={14} /> Structure from your code. Context for your decisions.</span><span>Built for developers who want the full picture.</span></div></section>

      <section className="landing-features landing-section" id="product">
        <div className="section-heading"><span className="section-eyebrow"><span className="eyebrow-line" /> CONNECT THE DOTS</span><h2>Less searching.<br />More understanding.</h2><p>Your repository already holds the answers.<br />Bring its structure, relationships, and evidence into view.</p></div>
        <div className="landing-feature-grid">{features.map((feature) => <article className="landing-feature" key={feature.number}><div className="feature-top"><span className="feature-icon"><feature.icon size={22} strokeWidth={1.5} /></span><span>{feature.number} /</span></div><h3>{feature.title}</h3><p>{feature.copy}</p><div className="feature-tags">{feature.tags.map((tag) => <span key={tag}>{tag}</span>)}</div></article>)}</div>
      </section>

      <section className="landing-workflow landing-section" id="how-it-works">
        <div className="workflow-intro"><span className="section-eyebrow"><span className="eyebrow-line" /> FROM REPO TO CLARITY</span><h2>Bring the repository.<br />We’ll make the connections.</h2><p>A straightforward workflow that keeps source evidence close at every step.</p><Link href="/app" className="text-link">Open your workspace <ArrowUpRight size={16} /></Link></div>
        <div className="workflow-steps">{[
          { icon: Github, title: "Paste your repository URL", text: "Sign in and import a public GitHub repository. Your source is analyzed without running its code." },
          { icon: Workflow, title: "Explore the stack and architecture", text: "See detected technologies and source connections. Generate an AI architecture map or inspect the original files." },
          { icon: ShieldCheck, title: "Ask questions and keep going", text: "Search by intent, inspect cited source lines, and continue a saved chat with follow-up questions." },
        ].map((step, index) => <article key={step.title}><div className="step-rail"><span><step.icon size={19} strokeWidth={1.6} /></span>{index < 2 && <i />}</div><div><small>STEP 0{index + 1}</small><h3>{step.title}</h3><p>{step.text}</p></div></article>)}</div>
      </section>

      <section className="landing-trust"><div><ShieldCheck size={24} strokeWidth={1.5} /><h3>Evidence first.<br />Limits made clear.</h3></div><p>AI explains retrieved source evidence. Reports identify missing dependency files and unknown versions. If NVIDIA semantic search is unavailable, the app shows its graph and keyword fallback with a retry option.</p><span><Check size={14} /> Source code is analyzed, never executed.</span></section>

      <section className="landing-faq landing-section" id="questions"><div className="section-heading"><span className="section-eyebrow"><span className="eyebrow-line" /> GOOD QUESTIONS</span><h2>A little more clarity.</h2></div><div className="faq-list">{[
        ["What can I import?", "Start with any public GitHub repository URL. Repo Intelligence currently analyzes Python, JavaScript, TypeScript, C++, and C# source on the repository’s default branch."],
        ["Does the app run my repository’s code?", "No. The backend clones the repository into temporary storage and analyzes its source. It saves the extracted graph and source evidence, then removes the checkout."],
        ["Can I continue a previous chat?", "Yes. Conversations are saved to your account within each project. Reopen one and ask a follow-up; the assistant uses recent conversation context and checks source evidence for the new reply."],
        ["What if dependency files are missing?", "The report says which requirements files, manifests, or lockfiles were captured. When it uses source imports instead, package names are marked as inferred and installed versions remain unknown."],
        ["Which AI services are used?", "Source and query embeddings use NVIDIA. Explanations use your selected text model. Retrieved code or package evidence is sent to that provider for the answer. Source files remain inspectable when AI or semantic retrieval is unavailable."],
        ["How does team access work?", "The first account becomes the workspace administrator. Later accounts join as members. Admins can assign admin, member, or read-only viewer roles in Settings."],
        ["Can I connect a private repository?", "Public repositories are supported today. Private GitHub repository connections are not available yet."],
      ].map(([question, answer]) => <details key={question}><summary>{question}<span>+</span></summary><p>{answer}</p></details>)}</div></section>

      <section className="landing-cta"><div className="cta-decoration" aria-hidden="true"><GitBranch size={160} strokeWidth={.7} /></div><span className="section-eyebrow">YOUR NEXT CODEBASE DEEP DIVE</span><h2>See the connections.<br />Make your next move.</h2><p>One repository. A clearer perspective.</p><Link href="/app/projects?new=1" className="landing-button">Import a repository <ArrowRight size={17} /></Link></section>
      <footer className="landing-footer"><Link href="/" className="landing-brand"><img src="/icon.svg" width="25" height="25" alt="" /><span>Repo Intelligence<span className="brand-period">.</span></span></Link><span>A little more context. A lot more clarity.</span><Link href="/app">Open app <ArrowUpRight size={14} /></Link></footer>
    </main>
  );
}
