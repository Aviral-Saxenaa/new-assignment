import { useEffect, useState, type FormEvent } from 'react';
import {
    Activity, ArrowDownToLine, ArrowUpRight, BadgeCheck, BookOpenText, BriefcaseBusiness,
    Check, ChevronDown, CircleAlert, Clock3, FileCheck2, FilePlus2, FileText,
    LayoutDashboard, LoaderCircle, MessageSquareText, Plus, RotateCw, Search, Sparkles, X,
} from 'lucide-react';

type Session = {
    id: string; title: string; client_name: string; industry: string; status: string;
    current_version: number; created_at: string; updated_at: string;
};
type BudgetOption = {
    option_name: string; target_summary: string; total_cost_usd: number; ongoing_support_monthly_usd: number;
    line_items: { item: string; cost_usd: number; notes: string }[]; what_is_included: string[]; tradeoffs: string;
};
type Proposal = {
    title: string; client_name: string; date_str: string; executive_summary: string;
    understanding_and_tensions: string[]; proposed_solution: string[]; technical_approach: string[];
    integrations: string[]; timeline: { phase: string; window: string; deliverables: string[] }[];
    budget_options: BudgetOption[]; assumptions_and_constraints: string[]; out_of_scope: string[];
    next_steps: string[]; references_used: string[];
};
type Draft = { id: string; version: number; proposal: Proposal; markdown_summary: string; review_notes: string; created_at: string };
type Artifact = { id: string; filename: string; version: number; created_at: string };
type Bundle = { session: Session; latest_draft: Draft | null; artifacts: Artifact[]; messages: { metadata: Record<string, unknown> }[] };
type Health = { status: string; llm_provider: string; llm_configured: boolean; slack_configured: boolean; rag: { total_chunks?: number; error?: string } };

const industries = ['retail', 'construction', 'consulting', 'distribution', 'fintech', 'fleet', 'healthcare', 'logistics', 'manufacturing'];

async function request<T>(path: string, init?: RequestInit): Promise<T> {
    const response = await fetch(path, { ...init, headers: { 'Content-Type': 'application/json', ...init?.headers } });
    if (!response.ok) {
        const body = await response.json().catch(() => null) as { detail?: string } | null;
        throw new Error(body?.detail || `Request failed (${response.status})`);
    }
    return response.json() as Promise<T>;
}

function formatDate(value?: string) {
    if (!value) return 'Just now';
    const date = new Date(value);
    return Number.isNaN(date.getTime()) ? value : new Intl.DateTimeFormat('en', { month: 'short', day: 'numeric', year: 'numeric' }).format(date);
}

function formatMoney(value: number) {
    return new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 0 }).format(value);
}

function statusLabel(status: string) { return status.replaceAll('_', ' '); }

function App() {
    const [health, setHealth] = useState<Health | null>(null);
    const [sessions, setSessions] = useState<Session[]>([]);
    const [bundle, setBundle] = useState<Bundle | null>(null);
    const [selectedId, setSelectedId] = useState('');
    const [filter, setFilter] = useState('');
    const [createOpen, setCreateOpen] = useState(false);
    const [clientName, setClientName] = useState('');
    const [industry, setIndustry] = useState('retail');
    const [transcript, setTranscript] = useState('');
    const [useSample, setUseSample] = useState(true);
    const [feedback, setFeedback] = useState('');
    const [busy, setBusy] = useState('');
    const [error, setError] = useState('');
    const [notice, setNotice] = useState('');

    async function loadWorkspace(preferredId?: string) {
        try {
            const [healthData, sessionData] = await Promise.all([
                request<Health>('/health'), request<{ sessions: Session[] }>('/api/sessions?limit=100'),
            ]);
            setHealth(healthData);
            setSessions(sessionData.sessions);
            const nextId = preferredId || selectedId || sessionData.sessions[0]?.id || '';
            if (nextId) {
                setBundle(await request<Bundle>(`/api/sessions/${nextId}`));
                setSelectedId(nextId);
            } else {
                setBundle(null);
                setSelectedId('');
            }
            setError('');
        } catch (cause) {
            setError(cause instanceof Error ? cause.message : 'Could not connect to the Proposal Copilot API.');
        }
    }

    useEffect(() => { void loadWorkspace(); }, []);

    async function openSession(id: string) {
        setSelectedId(id);
        setNotice('');
        try {
            setBundle(await request<Bundle>(`/api/sessions/${id}`));
            setError('');
        } catch (cause) {
            setError(cause instanceof Error ? cause.message : 'Could not load this proposal.');
        }
    }

    async function createProposal(event: FormEvent<HTMLFormElement>) {
        event.preventDefault();
        setBusy('Creating proposal'); setError(''); setNotice('');
        try {
            const session = await request<Session>('/api/sessions', {
                method: 'POST',
                body: JSON.stringify({
                    title: `${clientName.trim()} Proposal`, client_name: clientName.trim(), industry,
                    transcript_text: useSample ? null : transcript, use_sample_transcript: useSample,
                }),
            });
            setSelectedId(session.id);
            setBusy('Running discovery, architecture, writing and quality review');
            await request(`/api/sessions/${session.id}/run`, { method: 'POST', body: JSON.stringify({ post_to_slack: false }) });
            await loadWorkspace(session.id);
            setCreateOpen(false); setClientName(''); setTranscript(''); setUseSample(true);
            setNotice('Draft ready for your review.');
        } catch (cause) {
            setError(cause instanceof Error ? cause.message : 'Could not create the proposal.');
        } finally { setBusy(''); }
    }

    async function reviewProposal(action: 'approve' | 'request_changes') {
        if (!selectedId) return;
        setBusy(action === 'approve' ? 'Generating approved DOCX' : 'Preparing requested revision');
        setError(''); setNotice('');
        try {
            await request(`/api/sessions/${selectedId}/review`, {
                method: 'POST',
                body: JSON.stringify({
                    reviewer: 'consultant', action, feedback: action === 'request_changes' ? feedback : '',
                    source: 'api', deliver_to_slack: false, post_back_to_slack: false,
                }),
            });
            await loadWorkspace(selectedId);
            setFeedback('');
            setNotice(action === 'approve' ? 'Proposal approved. Your DOCX is ready to download.' : 'Revised draft is ready for another review.');
        } catch (cause) {
            setError(cause instanceof Error ? cause.message : 'Could not submit your review.');
        } finally { setBusy(''); }
    }

    async function refresh() {
        setBusy('Refreshing workspace');
        await loadWorkspace(selectedId);
        setBusy('');
    }

    const visibleSessions = sessions.filter((session) => `${session.client_name} ${session.title} ${session.industry}`.toLowerCase().includes(filter.toLowerCase()));
    const draft = bundle?.latest_draft;
    const proposal = draft?.proposal;
    const lastQaMessage = [...(bundle?.messages || [])].reverse().find((message) => typeof message.metadata?.qa_score === 'number');
    const qaScore = lastQaMessage?.metadata.qa_score as number | undefined;
    const isReviewable = bundle?.session.status === 'awaiting_review' && Boolean(draft);
    const latestArtifact = bundle?.artifacts?.[0];

    return (
        <div className="app-shell">
            <aside className="sidebar">
                <a className="brand" href="#workspace" aria-label="Empowrd Proposal Copilot workspace">
                    <span className="brand-mark"><BriefcaseBusiness size={19} strokeWidth={2.2} /></span>
                    <span><strong>empowrd.ai</strong><small>PROPOSAL COPILOT</small></span>
                </a>
                <div className="workspace-switcher"><span className="workspace-avatar">E</span><span className="workspace-name">Empowrd Studio<small>Proposal team</small></span><ChevronDown size={15} /></div>
                <div className="nav-caption">WORKSPACE</div>
                <nav className="side-nav" aria-label="Main navigation">
                    <a className="nav-link active" href="#workspace"><LayoutDashboard size={17} /> Overview</a>
                    <a className="nav-link" href="#sessions"><FileText size={17} /> Proposals <span className="nav-count">{sessions.length}</span></a>
                    <a className="nav-link" href="#knowledge"><BookOpenText size={17} /> Knowledge base</a>
                </nav>
                <div className="sidebar-bottom" id="knowledge">
                    <div className="connection-label"><span className={`connection-dot ${health?.status === 'ok' ? 'online' : ''}`} />{health?.status === 'ok' ? 'API connected' : 'Connecting to API'}</div>
                    <p>{health?.rag?.total_chunks ?? 0} reference passages indexed</p>
                    <div className="sidebar-user"><span className="user-avatar">A</span><span>Aviral Saxena<small>Workspace owner</small></span><ChevronDown size={15} /></div>
                </div>
            </aside>

            <div className="main-shell" id="workspace">
                <header className="topbar">
                    <div className="breadcrumbs"><span>Workspace</span><span className="crumb-slash">/</span><strong>Overview</strong></div>
                    <div className="topbar-actions">
                        <span className="provider-label"><span className="provider-dot" />{health?.llm_provider || 'AI'}{health?.llm_configured ? ' connected' : ' key needed'}</span>
                        <button className="icon-button" onClick={() => void refresh()} title="Refresh workspace" aria-label="Refresh workspace"><RotateCw size={17} /></button>
                        <button className="button button-primary button-top" onClick={() => setCreateOpen(true)}><Plus size={16} /> New proposal</button>
                    </div>
                </header>

                <main className="workspace-content">
                    <section className="page-heading">
                        <div><div className="eyebrow"><span className="eyebrow-line" /> PROPOSAL OPERATIONS</div><h1>Proposal workspace</h1><p>Build, review and deliver client proposals with your team of AI agents.</p></div>
                        <div className="heading-date"><Clock3 size={15} /> {formatDate(new Date().toISOString())}</div>
                    </section>
                    {error && <div className="notice notice-error" role="alert"><CircleAlert size={17} /><span>{error}</span><button onClick={() => setError('')} aria-label="Dismiss error"><X size={16} /></button></div>}
                    {notice && <div className="notice notice-success" role="status"><Check size={17} /><span>{notice}</span><button onClick={() => setNotice('')} aria-label="Dismiss message"><X size={16} /></button></div>}
                    {busy && <div className="activity-banner" role="status"><LoaderCircle size={17} className="spin" /><span>{busy}…</span></div>}

                    <section className="metric-row" aria-label="Proposal metrics">
                        <div className="metric"><span className="metric-icon metric-icon-green"><FileText size={17} /></span><div><strong>{sessions.length}</strong><span>Total proposals</span></div></div>
                        <div className="metric"><span className="metric-icon metric-icon-orange"><MessageSquareText size={17} /></span><div><strong>{sessions.filter((session) => session.status === 'awaiting_review').length}</strong><span>Awaiting review</span></div></div>
                        <div className="metric"><span className="metric-icon metric-icon-blue"><BadgeCheck size={17} /></span><div><strong>{sessions.filter((session) => ['approved', 'delivered'].includes(session.status)).length}</strong><span>Approved</span></div></div>
                        <div className="metric metric-service"><span className="metric-icon metric-icon-dark"><Activity size={17} /></span><div><strong>{health?.llm_configured ? 'Ready' : 'Setup needed'}</strong><span>Generation service</span></div></div>
                    </section>

                    <section className="work-grid" id="sessions">
                        <aside className="session-list-panel">
                            <div className="panel-heading"><div><span className="section-kicker">YOUR PIPELINE</span><h2>Proposals <span>{sessions.length}</span></h2></div><button className="small-icon-button" onClick={() => setCreateOpen(true)} title="Create proposal" aria-label="Create proposal"><Plus size={18} /></button></div>
                            <label className="search-box"><Search size={15} /><input value={filter} onChange={(event) => setFilter(event.target.value)} placeholder="Find a proposal" /></label>
                            <div className="session-list">
                                {visibleSessions.map((session) => <button className={`session-item ${selectedId === session.id ? 'selected' : ''}`} key={session.id} onClick={() => void openSession(session.id)}>
                                    <span className="session-icon"><FileText size={17} /></span><span className="session-copy"><strong>{session.client_name}</strong><small>{session.industry} · {formatDate(session.updated_at)}</small></span><span className={`status-dot status-${session.status}`} title={statusLabel(session.status)} />
                                </button>)}
                                {visibleSessions.length === 0 && <div className="list-empty">{filter ? 'No matching proposals.' : 'No proposals yet.'}</div>}
                            </div>
                            <button className="new-list-button" onClick={() => setCreateOpen(true)}><FilePlus2 size={16} /> Start a proposal</button>
                        </aside>

                        <section className="draft-panel" aria-live="polite">
                            {bundle && proposal ? <>
                                <div className="draft-header">
                                    <div className="draft-clientline"><span>{bundle.session.industry}</span><span className="bullet">·</span><span>Updated {formatDate(bundle.session.updated_at)}</span></div>
                                    <div className="draft-title-row"><div><h2>{proposal.title || bundle.session.title}</h2><p>{bundle.session.client_name} <span className="bullet">·</span> Version {draft.version}</p></div><span className={`status-badge status-badge-${bundle.session.status}`}><span />{statusLabel(bundle.session.status)}</span></div>
                                    {latestArtifact && <a className="button button-outline download-button" href={`/api/artifacts/${latestArtifact.id}/download`} download><ArrowDownToLine size={16} /> Download DOCX</a>}
                                </div>
                                <div className="draft-columns">
                                    <div className="proposal-content">
                                        <article className="proposal-section summary-section"><div className="section-title"><span className="section-number">01</span><h3>Executive summary</h3></div><p className="summary-copy">{proposal.executive_summary || 'No executive summary was included in this draft.'}</p></article>
                                        {proposal.budget_options?.length > 0 && <article className="proposal-section"><div className="section-title"><span className="section-number">02</span><h3>Investment options</h3></div><div className="budget-grid">{proposal.budget_options.map((option) => <div className="budget-option" key={option.option_name}>
                                            <div className="budget-option-head"><span>{option.option_name}</span><strong>{formatMoney(option.total_cost_usd)}</strong></div><p>{option.target_summary}</p>
                                            <ul>{option.line_items?.slice(0, 4).map((item) => <li key={item.item}><span>{item.item}</span><strong>{formatMoney(item.cost_usd)}</strong></li>)}</ul>
                                            {option.ongoing_support_monthly_usd > 0 && <small className="support-cost">+ {formatMoney(option.ongoing_support_monthly_usd)} monthly support</small>}
                                        </div>)}</div></article>}
                                        <article className="proposal-section"><div className="section-title"><span className="section-number">03</span><h3>Proposed approach</h3></div><BulletList items={proposal.proposed_solution} /></article>
                                        {proposal.timeline?.length > 0 && <article className="proposal-section"><div className="section-title"><span className="section-number">04</span><h3>Delivery timeline</h3></div><div className="timeline-list">{proposal.timeline.map((phase, index) => <div className="timeline-item" key={`${phase.phase}-${index}`}>
                                            <span className="timeline-index">{String(index + 1).padStart(2, '0')}</span><div><strong>{phase.phase}</strong><small>{phase.window}</small><BulletList items={phase.deliverables} /></div>
                                        </div>)}</div></article>}
                                        {proposal.technical_approach?.length > 0 && <article className="proposal-section"><div className="section-title"><span className="section-number">05</span><h3>Technical approach</h3></div><BulletList items={proposal.technical_approach} /></article>}
                                        {proposal.integrations?.length > 0 && <article className="proposal-section"><div className="section-title"><span className="section-number">06</span><h3>Integrations</h3></div><BulletList items={proposal.integrations} /></article>}
                                        {proposal.assumptions_and_constraints?.length > 0 && <article className="proposal-section"><div className="section-title"><span className="section-number">07</span><h3>Assumptions & constraints</h3></div><BulletList items={proposal.assumptions_and_constraints} /></article>}
                                        {proposal.next_steps?.length > 0 && <article className="proposal-section"><div className="section-title"><span className="section-number">08</span><h3>Next steps</h3></div><BulletList items={proposal.next_steps} /></article>}
                                    </div>
                                    <aside className="review-rail">
                                        <div className="qa-panel"><div className="rail-heading"><span className="qa-icon"><Sparkles size={16} /></span><h3>Quality review</h3></div>
                                            <div className="qa-score-row"><strong>{qaScore ?? '—'}<small>{qaScore === undefined ? '' : '/100'}</small></strong><span className="qa-score-label">{qaScore === undefined ? 'Review score' : qaScore >= 80 ? 'Strong draft' : 'Needs attention'}</span></div>
                                            <div className="qa-meter"><span style={{ width: `${Math.min(100, qaScore ?? 0)}%` }} /></div><p className="qa-notes">{draft.review_notes || 'The quality reviewer checks budget arithmetic, constraints and proposal completeness.'}</p>
                                            {proposal.understanding_and_tensions?.length > 0 && <div className="qa-detail"><strong>Discovery notes</strong><BulletList items={proposal.understanding_and_tensions.slice(0, 3)} /></div>}
                                        </div>
                                        {isReviewable ? <div className="decision-panel"><div className="rail-heading"><span className="decision-icon"><FileCheck2 size={16} /></span><h3>Your decision</h3></div>
                                            <p>Review the draft, then approve it or send it back with specific changes.</p><label className="field-label" htmlFor="review-feedback">Reviewer feedback</label>
                                            <textarea id="review-feedback" value={feedback} onChange={(event) => setFeedback(event.target.value)} placeholder="What should be changed in the next version?" rows={4} />
                                            <button className="button button-primary decision-button" disabled={Boolean(busy)} onClick={() => void reviewProposal('approve')}><Check size={16} /> Approve & create DOCX</button>
                                            <button className="button button-text" disabled={Boolean(busy) || !feedback.trim()} onClick={() => void reviewProposal('request_changes')}><MessageSquareText size={15} /> Request changes</button>
                                            <span className="local-delivery-note">DOCX is created locally. Slack delivery is not triggered from this page.</span>
                                        </div> : <div className="decision-panel decision-complete"><div className="rail-heading"><span className="decision-icon"><BadgeCheck size={16} /></span><h3>{latestArtifact ? 'Proposal approved' : 'Review status'}</h3></div>
                                            <p>{latestArtifact ? `Version ${latestArtifact.version} is approved and ready to share.` : `This proposal is ${statusLabel(bundle.session.status)}.`}</p>
                                            {latestArtifact && <a className="button button-primary decision-button" href={`/api/artifacts/${latestArtifact.id}/download`} download><ArrowDownToLine size={16} /> Download DOCX</a>}
                                        </div>}
                                        {proposal.references_used?.length > 0 && <div className="reference-panel"><div className="rail-heading"><BookOpenText size={16} /><h3>Sources used</h3></div><BulletList items={proposal.references_used} /></div>}
                                        <div className="activity-foot"><Clock3 size={14} /> Draft created {formatDate(draft.created_at)}</div>
                                    </aside>
                                </div>
                            </> : bundle ? <div className="empty-detail"><span className="empty-icon"><LoaderCircle size={21} /></span><h2>{statusLabel(bundle.session.status)}</h2><p>This proposal does not have a draft yet.</p><button className="button button-primary" disabled={Boolean(busy)} onClick={async () => {
                                setBusy('Running proposal agents');
                                try {
                                    await request(`/api/sessions/${bundle.session.id}/run`, { method: 'POST', body: JSON.stringify({ post_to_slack: false }) });
                                    await loadWorkspace(bundle.session.id);
                                } catch (cause) { setError(cause instanceof Error ? cause.message : 'Could not run the proposal workflow.'); }
                                finally { setBusy(''); }
                            }}><Sparkles size={16} /> Generate draft</button></div> : <div className="welcome-panel">
                                <div className="welcome-art"><span className="art-paper"><FileText size={28} /><i /><i /><i /></span><span className="art-spark"><Sparkles size={17} /></span><span className="art-check"><Check size={15} /></span></div>
                                <span className="section-kicker">YOUR NEXT CLIENT PROPOSAL</span><h2>Start with the conversation.<br />Leave with a clear proposal.</h2>
                                <p>Create a draft grounded in your client transcript and past project work, then review it before sharing.</p><button className="button button-primary" onClick={() => setCreateOpen(true)}><Plus size={16} /> Create proposal <ArrowUpRight size={15} /></button>
                            </div>}
                        </section>
                    </section>
                    <footer className="workspace-footer"><span>empowrd.ai <span className="bullet">·</span> Proposal operations</span><span>Private workspace</span></footer>
                </main>
            </div>

            {createOpen && <div className="modal-backdrop" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget) setCreateOpen(false); }}>
                <section className="create-modal" role="dialog" aria-modal="true" aria-labelledby="create-title">
                    <div className="modal-heading"><div><span className="section-kicker">NEW WORKFLOW</span><h2 id="create-title">Create a proposal</h2></div><button className="icon-button" onClick={() => setCreateOpen(false)} aria-label="Close dialog"><X size={18} /></button></div>
                    <p className="modal-intro">Set up the client brief. The proposal team will prepare a draft for your review.</p>
                    <form onSubmit={(event) => void createProposal(event)}>
                        <label className="field-label" htmlFor="client-name">Client name</label><input id="client-name" className="form-input" required minLength={2} value={clientName} onChange={(event) => setClientName(event.target.value)} placeholder="e.g. Brightline Retail Group" />
                        <label className="field-label" htmlFor="industry">Industry</label><select id="industry" className="form-input" value={industry} onChange={(event) => setIndustry(event.target.value)}>{industries.map((item) => <option key={item} value={item}>{item[0].toUpperCase() + item.slice(1)}</option>)}</select>
                        <div className="transcript-choice">
                            <label className="radio-row"><input type="radio" checked={useSample} onChange={() => setUseSample(true)} /><span><strong>Use sample transcript</strong><small>Brightline discovery conversation</small></span></label>
                            <label className="radio-row"><input type="radio" checked={!useSample} onChange={() => setUseSample(false)} /><span><strong>Paste a transcript</strong><small>Use your own client discovery notes</small></span></label>
                        </div>
                        {!useSample && <textarea className="transcript-input" required minLength={20} value={transcript} onChange={(event) => setTranscript(event.target.value)} placeholder="Paste the client transcript or discovery notes…" rows={5} />}
                        {!health?.llm_configured && <div className="setup-warning"><CircleAlert size={16} /> Add a {health?.llm_provider === 'xai' ? 'XAI_API_KEY' : 'GROQ_API_KEY'} to the backend .env file to generate a proposal.</div>}
                        <div className="modal-actions"><button type="button" className="button button-outline" onClick={() => setCreateOpen(false)}>Cancel</button><button className="button button-primary" type="submit" disabled={Boolean(busy) || !health?.llm_configured}><Sparkles size={16} /> Create & generate</button></div>
                    </form>
                </section>
            </div>}
        </div>
    );
}

function BulletList({ items }: { items?: string[] }) {
    if (!items?.length) return null;
    return <ul className="bullet-list">{items.map((item, index) => <li key={`${index}-${item}`}>{item}</li>)}</ul>;
}

export default App;