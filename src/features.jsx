import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Bell, Check, ClipboardCheck, Copy, FileDown, ListChecks, Monitor, Moon, ScanSearch, Sun, WandSparkles, X } from 'lucide-react';
import { api } from './api.js';
import { CoverLetterPanel, InterviewPrepPanel } from './kit.jsx';

/* ---------- Theme: light / dark / follow system ---------- */

const THEME_KEY = 'pathway-theme';
const THEMES = ['light', 'dark', 'system'];

function resolveTheme(choice) {
  if (choice === 'system') return window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
  return choice === 'dark' ? 'dark' : 'light';
}

/** Apply the saved theme before React renders, so the page never flashes the wrong colours. */
export function applyStoredTheme() {
  const choice = localStorage.getItem(THEME_KEY) || 'system';
  document.documentElement.dataset.theme = resolveTheme(choice);
  window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change', () => {
    if ((localStorage.getItem(THEME_KEY) || 'system') === 'system') {
      document.documentElement.dataset.theme = resolveTheme('system');
    }
  });
}

export function ThemeToggle() {
  const [choice, setChoice] = useState(() => localStorage.getItem(THEME_KEY) || 'system');
  const next = THEMES[(THEMES.indexOf(choice) + 1) % THEMES.length];
  const Icon = choice === 'dark' ? Moon : choice === 'light' ? Sun : Monitor;
  const label = { light: 'Light', dark: 'Dark', system: 'System' }[choice];
  const change = () => {
    localStorage.setItem(THEME_KEY, next);
    document.documentElement.dataset.theme = resolveTheme(next);
    setChoice(next);
  };
  return (
    <button className="icon-button theme-toggle" onClick={change}
      aria-label={`Theme: ${label}. Switch to ${next}`} title={`Theme: ${label} (click for ${next})`}>
      <Icon size={18} />
    </button>
  );
}

/* ---------- Application tracker: each application is a metro line ---------- */

const STAGES = [
  { key: 'applied', label: 'Applied' },
  { key: 'review', label: 'Under review' },
  { key: 'interview', label: 'Interview' },
  { key: 'offer', label: 'Offer' },
];
const STATUS_KEY = { Applied: 'applied', 'Under review': 'review', Interview: 'interview', Offer: 'offer', Rejected: 'rejected' };

function shortDate(value) {
  const d = new Date(value);
  return Number.isNaN(d.getTime()) ? '' : d.toLocaleDateString(undefined, { day: 'numeric', month: 'short' });
}

export function ApplicationLine({ app }) {
  const [history, setHistory] = useState([]);
  useEffect(() => {
    if (app.source !== 'api') return undefined;
    let cancelled = false;
    api(`/applications/${encodeURIComponent(app.id)}/history`)
      .then((rows) => { if (!cancelled) setHistory(Array.isArray(rows) ? rows : []); })
      .catch(() => {});
    return () => { cancelled = true; };
  }, [app.id, app.source, app.status]);

  const status = STATUS_KEY[app.status] || 'applied';
  const rejected = status === 'rejected';
  // The furthest stage reached: the current one, or for a rejection the last stage before it.
  let reached = STAGES.findIndex((s) => s.key === status);
  if (rejected) {
    const before = [...history].reverse().find((h) => h.new_status === 'rejected')?.old_status;
    reached = Math.max(0, STAGES.findIndex((s) => s.key === before));
  }
  const dates = { applied: app.date };
  history.forEach((h) => { dates[h.new_status] = h.created_at; });

  return (
    <ol className={`metro-line ${rejected ? 'is-rejected' : ''}`} aria-label={`${app.title}: ${app.status}`}>
      {(rejected ? STAGES.slice(0, reached + 1) : STAGES).map((stage, index) => {
        const done = index <= reached;
        const current = !rejected && index === reached;
        return (
          <li key={stage.key} className={`metro-stop ${done ? 'done' : ''} ${current ? 'current' : ''}`}
            aria-current={current ? 'step' : undefined}>
            <span className="metro-dot" aria-hidden="true" />
            <span className="metro-name">{stage.label}</span>
            <span className="metro-date">{done && dates[stage.key] ? shortDate(dates[stage.key]) : ''}</span>
          </li>
        );
      })}
      {rejected && (
        <li className="metro-stop done terminus" aria-current="step">
          <span className="metro-dot" aria-hidden="true" />
          <span className="metro-name">Not selected</span>
          <span className="metro-date">{dates.rejected ? shortDate(dates.rejected) : ''}</span>
        </li>
      )}
    </ol>
  );
}

/* ---------- In-app alerts behind the bell ---------- */

const WEEK = 7 * 24 * 60 * 60 * 1000;

function readAlertState(userId, apps) {
  try {
    const saved = JSON.parse(localStorage.getItem(`pathway-alerts-${userId}`) || 'null');
    if (saved && typeof saved.lastSeen === 'number') return saved;
  } catch { /* fall through to a fresh state */ }
  // First visit: show the last week of jobs, and treat today's statuses as already seen.
  return { lastSeen: Date.now() - WEEK, statuses: Object.fromEntries(apps.map((a) => [a.id, a.status])), threshold: 60 };
}

function timeOf(value) {
  const t = Date.parse(value || '');
  return Number.isNaN(t) ? 0 : t;
}

export function AlertsMenu({ userId, role, jobs, apps, onNavigate }) {
  const [open, setOpen] = useState(false);
  const [state, setState] = useState(() => readAlertState(userId, apps));
  const wrapRef = useRef(null);

  useEffect(() => { setState(readAlertState(userId, apps)); }, [userId]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { localStorage.setItem(`pathway-alerts-${userId}`, JSON.stringify(state)); }, [userId, state]);
  useEffect(() => {
    if (!open) return undefined;
    const close = (e) => { if (e.key === 'Escape' || (e.type === 'mousedown' && !wrapRef.current?.contains(e.target))) setOpen(false); };
    document.addEventListener('mousedown', close);
    document.addEventListener('keydown', close);
    return () => { document.removeEventListener('mousedown', close); document.removeEventListener('keydown', close); };
  }, [open]);

  const alerts = useMemo(() => {
    const items = [];
    if (role === 'Candidate') {
      apps.forEach((a) => {
        const before = state.statuses?.[a.id];
        if (before && before !== a.status) {
          items.push({ id: `s-${a.id}-${a.status}`, kind: 'status', page: 'My applications',
            title: `${a.title} moved to ${a.status}`, detail: `${a.company}, was ${before}` });
        }
      });
      jobs.filter((j) => timeOf(j.createdAt || j.postedAt) > state.lastSeen && (j.match ?? 0) >= state.threshold)
        .slice(0, 12)
        .forEach((j) => items.push({ id: `j-${j.id}`, kind: j.isGovernment ? 'gov' : 'private', page: 'Job feed',
          title: `${j.match}% match: ${j.title}`, detail: j.company }));
    } else {
      apps.filter((a) => timeOf(a.date) > state.lastSeen).slice(0, 12)
        .forEach((a) => items.push({ id: `a-${a.id}`, kind: 'status', page: role === 'Admin' ? 'Admin dashboard' : 'Recruiter dashboard',
          title: `New applicant: ${a.candidateName}`, detail: a.title }));
    }
    return items;
  }, [role, jobs, apps, state]);

  const markRead = () => setState((s) => ({ ...s, lastSeen: Date.now(), statuses: Object.fromEntries(apps.map((a) => [a.id, a.status])) }));
  const go = (alert) => { setOpen(false); onNavigate(alert.page); };

  return (
    <div className="alerts" ref={wrapRef}>
      <button className="icon-button notification" aria-label={`Alerts${alerts.length ? `, ${alerts.length} new` : ''}`}
        aria-expanded={open} aria-haspopup="dialog" onClick={() => setOpen((v) => !v)}>
        <Bell size={18} />
        {alerts.length > 0 && <span className="alerts-count">{alerts.length > 9 ? '9+' : alerts.length}</span>}
      </button>
      {open && (
        <div className="alerts-panel" role="dialog" aria-label="Alerts">
          <div className="alerts-head">
            <strong>Alerts</strong>
            <button className="icon-button" onClick={() => setOpen(false)} aria-label="Close alerts"><X size={16} /></button>
          </div>
          {alerts.length ? (
            <ul className="alerts-list">
              {alerts.map((a) => (
                <li key={a.id}>
                  <button className={`alert-item on-${a.kind}`} onClick={() => go(a)}>
                    <span className="alert-title">{a.title}</span>
                    <span className="alert-detail">{a.detail}</span>
                  </button>
                </li>
              ))}
            </ul>
          ) : (
            <p className="alerts-empty">
              {role === 'Candidate'
                ? `No new jobs at ${state.threshold}% match or above, and no status changes since you last checked.`
                : 'No new applicants since you last checked.'}
            </p>
          )}
          <div className="alerts-foot">
            {role === 'Candidate' && (
              <label>Alert me at
                <select value={state.threshold} onChange={(e) => setState((s) => ({ ...s, threshold: Number(e.target.value) }))}>
                  {[40, 50, 60, 70, 80].map((v) => <option key={v} value={v}>{v}% match</option>)}
                </select>
              </label>
            )}
            <button className="text-link" onClick={markRead} disabled={!alerts.length}><Check size={14} /> Mark all as read</button>
          </div>
        </div>
      )}
    </div>
  );
}

/* ---------- Resume report as PDF (through the browser's print dialog) ---------- */

export function SavePdfButton({ name }) {
  const save = () => {
    const root = document.documentElement;
    const theme = root.dataset.theme;
    const title = document.title;
    root.dataset.theme = 'light'; // print on white paper whatever the screen theme
    document.title = `Pathway resume report - ${name || 'candidate'}`; // becomes the PDF file name
    document.body.classList.add('printing-report');
    window.print();
    document.body.classList.remove('printing-report');
    document.title = title;
    root.dataset.theme = theme;
  };
  return (
    <button className="button button-outline" onClick={save}>
      <FileDown size={15} /> Save report as PDF
    </button>
  );
}

/* ---------- Tailor my resume to one job ---------- */

function CopyButton({ text }) {
  const [done, setDone] = useState(false);
  const copy = async () => {
    try { await navigator.clipboard.writeText(text); setDone(true); setTimeout(() => setDone(false), 1600); } catch { /* clipboard blocked */ }
  };
  return (
    <button type="button" className="tailor-copy" onClick={copy} aria-label="Copy the suggested line">
      {done ? <><ClipboardCheck size={13} /> Copied</> : <><Copy size={13} /> Copy</>}
    </button>
  );
}

function RewriteList({ items }) {
  return (
    <ul className="tailor-rewrites">
      {items.map((item) => (
        <li key={item.original}>
          <p className="tailor-before"><span>Now</span>{item.original}</p>
          <p className="tailor-after"><span>Try</span>{item.rewrite}</p>
          <div className="tailor-rewrite-foot"><small>{item.why}</small><CopyButton text={item.rewrite} /></div>
        </li>
      ))}
    </ul>
  );
}

/**
 * Shows how to aim the candidate's latest resume at one job. `job` is a job object, or null to
 * let the candidate paste any job ad. Every suggestion reuses facts already on the resume.
 */
function jobBody(target) {
  return { job_id: target.id || null, title: target.title || '', company: target.company || '',
    description: (target.description || '').slice(0, 8000), skills: (target.skills || []).slice(0, 60) };
}

const KIT_TABS = [['tailor', 'Tailor resume'], ['letter', 'Cover letter'], ['prep', 'Interview prep']];

export function TailorModal({ job, onClose, onApply, initialTab = 'tailor' }) {
  const [draft, setDraft] = useState({ title: '', company: '', description: '' });
  const [target, setTarget] = useState(job);
  const [tab, setTab] = useState(initialTab);
  const body = useMemo(() => (target ? jobBody(target) : null), [target]);
  const [result, setResult] = useState(null);
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const [needConsent, setNeedConsent] = useState(false);

  const request = async (useAi, consent = false) => {
    setBusy(useAi ? 'ai' : 'analysis'); setError('');
    try {
      const data = await api('/resume/tailor', { method: 'POST', body: JSON.stringify({ ...body, use_ai: useAi, external_ai_consent: consent }) });
      setResult((old) => (useAi && old ? { ...old, ...data } : data));
      setNeedConsent(false);
    } catch (err) {
      if (/Confirm before sending/i.test(err.message)) setNeedConsent(true);
      else setError(err.message || 'Could not analyse this job.');
    } finally { setBusy(''); }
  };

  useEffect(() => { if (target) request(false); }, [target]);
  useEffect(() => {
    const onKey = (e) => { if (e.key === 'Escape') onClose(); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);

  const submitPasted = (e) => {
    e.preventDefault();
    setTarget({ id: '', title: draft.title.trim(), company: draft.company.trim(), description: draft.description.trim(), skills: [] });
  };

  const r = result;
  const gain = r && r.projected_score != null ? r.projected_score - r.score : 0;
  return (
    <div className="modal-backdrop" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <section className="modal tailor-modal" role="dialog" aria-modal="true" aria-labelledby="tailor-title">
        <div className="modal-head">
          <div>
            <div className="section-kicker">Prepare for this job</div>
            <h2 id="tailor-title">{target ? target.title || 'Pasted job' : 'Tailor to any job ad'}</h2>
            {target?.company && <p className="tailor-company">{target.company}</p>}
          </div>
          <button className="icon-button" onClick={onClose} aria-label="Close"><X size={18} /></button>
        </div>

        {target && (
          <div className="kit-tabs" role="tablist" aria-label="Prepare for this job">
            {KIT_TABS.map(([key, label]) => (
              <button key={key} type="button" role="tab" aria-selected={tab === key} className={tab === key ? 'selected' : ''} onClick={() => setTab(key)}>{label}</button>
            ))}
          </div>
        )}
        {target && tab === 'letter' && <CoverLetterPanel body={body} jobTitle={target.title} onApply={onApply} />}
        {target && tab === 'prep' && <InterviewPrepPanel body={body} />}

        {!target && (
          <form onSubmit={submitPasted}>
            <p className="modal-copy">Paste a job ad from anywhere. Pathway compares it with your latest resume and shows what to change.</p>
            <div className="form-row">
              <label>Job title<input value={draft.title} onChange={(e) => setDraft({ ...draft, title: e.target.value })} maxLength={250} placeholder="Frontend Developer" /></label>
              <label>Company (optional)<input value={draft.company} onChange={(e) => setDraft({ ...draft, company: e.target.value })} maxLength={200} /></label>
            </div>
            <label>Job description<textarea rows={8} value={draft.description} onChange={(e) => setDraft({ ...draft, description: e.target.value })} maxLength={8000} placeholder="Paste the responsibilities and requirements" /></label>
            <button className="button button-dark modal-submit" disabled={!draft.title.trim() && draft.description.trim().length < 40}>Compare with my resume</button>
          </form>
        )}

        {tab === 'tailor' && <>
        {target && busy === 'analysis' && !r && <div className="local-review-loading" role="status"><span className="review-spinner" />Comparing your resume with this job…</div>}
        {error && <p className="tailor-error" role="alert">{error}</p>}

        {r && (
          <div className="tailor-body">
            <div className="tailor-score">
              <div><strong>{r.score}%</strong><span>match now</span></div>
              {gain > 0 && <div className="tailor-projected"><strong>up to {r.projected_score}%</strong><span>if you truly have the missing skills and add them</span></div>}
            </div>

            <h3><ListChecks size={16} /> What to change, in order</h3>
            <ol className="tailor-steps">{r.checklist.map((step) => <li key={step}>{step}</li>)}</ol>

            {r.name_explicitly.length > 0 && <>
              <h3>Say these skills by name</h3>
              <p className="tailor-note">Your resume shows them through related tools, but recruiters and screening software search for the exact word.</p>
              <div className="skill-chips tailor-chips">{r.name_explicitly.map((s) => <span key={s.skill}><b>{s.skill}</b> shown by {s.via}</span>)}</div>
            </>}

            {r.quick_rewrites.length > 0 && <>
              <h3>Ready-to-use edits</h3>
              <RewriteList items={r.quick_rewrites} />
            </>}

            {r.weak_phrasing.filter((w) => !r.quick_rewrites.some((q) => q.original === w.line)).length > 0 && <>
              <h3>Vague wording to reword</h3>
              <ul className="tailor-missing">{r.weak_phrasing.filter((w) => !r.quick_rewrites.some((q) => q.original === w.line)).map((w) => (
                <li key={w.line + w.phrase}><b>"{w.phrase}"</b><span>{w.reason} <em className="tailor-quote">{w.line}</em></span></li>
              ))}</ul>
            </>}

            {r.missing_skills.length > 0 && <>
              <h3>Skills this job lists that your resume doesn't</h3>
              <p className="tailor-note">Only add one if you have really used it. Otherwise, here's how to build it.</p>
              <ul className="tailor-missing">{r.missing_skills.map((s) => <li key={s.skill}><b>{s.skill}</b><span>{s.hint}</span></li>)}</ul>
            </>}

            {r.description_skills.length > 0 && <>
              <h3>Also mentioned in the ad</h3>
              <div className="skill-chips">{r.description_skills.map((s) => <span key={s}>{s}</span>)}</div>
            </>}

            {r.lead_with.length > 0 && <>
              <h3><ScanSearch size={16} /> Put these lines near the top</h3>
              <p className="tailor-note">The parts of your resume closest to this job, by meaning rather than exact words.</p>
              <ul className="tailor-lead">{r.lead_with.map((l) => (
                <li key={l.line}><span className="tailor-bar" title="Closeness to this job, compared with your closest line"><i style={{ width: `${Math.round(100 * l.relevance / Math.max(1, r.lead_with[0].relevance))}%` }} /></span>{l.line}</li>
              ))}</ul>
            </>}

            <div className="tailor-ai">
              <h3><WandSparkles size={16} /> AI rewrites</h3>
              {r.ai_status === 'not_requested' && <p className="tailor-note">The AI model rewrites your most relevant lines for this job. Pathway removes any suggestion that adds a skill, number or duty that isn't already on your resume.</p>}
              {r.rewrites.length > 0 && <RewriteList items={r.rewrites} />}
              {r.ai_message && <p className="tailor-note">{r.ai_message}</p>}
              {needConsent && <p className="tailor-note">This server uses NVIDIA hosted AI, so your resume text would leave this computer.</p>}
              <button className="button button-outline" onClick={() => request(true, needConsent)} disabled={busy !== ''}>
                {busy === 'ai' ? 'Writing suggestions…' : needConsent ? 'Send to NVIDIA AI and suggest rewrites' : r.ai_status === 'not_requested' ? 'Suggest rewrites with AI' : 'Try AI again'}
              </button>
              {r.rewrites.length > 0 && <p className="tailor-note">Read every line before you use it: it must still be true for you.</p>}
            </div>
            <p className="tailor-method">{r.explanation}</p>
          </div>
        )}
        </>}
      </section>
    </div>
  );
}

/* ---------- Live job feed status ---------- */

function timeAgo(iso, now = Date.now()) {
  if (!iso) return '';
  const seconds = Math.max(0, Math.round((now - new Date(iso).getTime()) / 1000));
  if (seconds < 45) return 'just now';
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours} h ago`;
  return `${Math.round(hours / 24)} d ago`;
}

const LIVE_POLL_MS = 60 * 1000;

// Polls the cheap /jobs/live endpoint so the feed knows when the background sync has
// added listings. New jobs are offered with a button instead of reshuffling the list
// under the reader, except when the feed is empty.
export function LiveStatus({ onRefresh, hasJobs, pulse }) {
  const [status, setStatus] = useState(null);
  const [since, setSince] = useState('');
  const [now, setNow] = useState(Date.now());
  const [loading, setLoading] = useState(false);
  const sinceRef = useRef('');

  useEffect(() => {
    let cancelled = false;
    const poll = async () => {
      if (document.hidden) return;
      try {
        const query = sinceRef.current ? `?since=${encodeURIComponent(sinceRef.current)}` : '';
        const result = await api(`/jobs/live${query}`);
        if (cancelled) return;
        if (!sinceRef.current) { sinceRef.current = result.server_time; setSince(result.server_time); }
        setStatus(result);
        setNow(Date.now());
      } catch { /* offline: keep the last known status */ }
    };
    poll();
    const timer = setInterval(poll, LIVE_POLL_MS);
    const onVisible = () => { if (!document.hidden) poll(); };
    document.addEventListener('visibilitychange', onVisible);
    return () => { cancelled = true; clearInterval(timer); document.removeEventListener('visibilitychange', onVisible); };
  }, [pulse]);

  const showNew = async () => {
    if (!status) return;
    setLoading(true);
    try {
      await onRefresh();
      sinceRef.current = status.server_time;
      setSince(status.server_time);
      setStatus(s => s && { ...s, new_since: 0 });
    } finally { setLoading(false); }
  };

  const newCount = status?.new_since || 0;
  useEffect(() => { if (newCount > 0 && !hasJobs) showNew(); }, [newCount, hasJobs]); // eslint-disable-line react-hooks/exhaustive-deps

  if (!status) return null;
  const boards = status.sources.filter(s => s.active_jobs > 0 || s.synced_at);
  const failing = status.sources.filter(s => s.last_error);
  const label = status.running ? 'Checking job boards…'
    : status.last_synced_at ? `Updated ${timeAgo(status.last_synced_at, now)} from ${boards.length} job board${boards.length === 1 ? '' : 's'}`
    : status.auto_sync ? 'Fetching the first listings…' : 'Live boards not fetched yet';

  return (
    <div className="live-status" data-since={since}>
      <span className={`live-dot ${status.auto_sync ? 'on' : 'off'} ${status.running ? 'busy' : ''}`} aria-hidden="true" />
      <strong>{status.auto_sync ? 'Live' : 'Manual'}</strong>
      <span className="live-label">{label}</span>
      <details className="live-sources">
        <summary>Sources</summary>
        <div className="live-sources-pop">
          <p>{status.auto_sync ? `Pathway checks these boards every ${status.refresh_minutes} minutes.` : 'Automatic refresh is off. Use Refresh live jobs to fetch listings.'}</p>
          <ul>
            {status.sources.map(s => (
              <li key={s.id} className={s.last_error ? 'has-error' : ''}>
                <span>{s.name}</span>
                <span>{s.last_error ? 'Could not reach' : s.synced_at ? `${s.active_jobs.toLocaleString()} jobs · ${timeAgo(s.synced_at, now)}` : 'Waiting'}</span>
              </li>
            ))}
          </ul>
          {failing.length > 0 && <p className="live-error">Pathway will retry {failing.map(s => s.name).join(', ')} automatically.</p>}
        </div>
      </details>
      {newCount > 0 && hasJobs && (
        <button type="button" className="live-new" onClick={showNew} disabled={loading}>
          {loading ? 'Loading…' : `Show ${newCount.toLocaleString()} new job${newCount === 1 ? '' : 's'}`}
        </button>
      )}
    </div>
  );
}
