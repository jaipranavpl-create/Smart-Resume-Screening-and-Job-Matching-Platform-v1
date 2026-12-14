import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Bell, Check, FileDown, Monitor, Moon, Sun, X } from 'lucide-react';
import { api } from './api.js';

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
