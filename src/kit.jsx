import React, { useEffect, useState } from 'react';
import { Check, ClipboardCheck, Copy, Download, RotateCcw, Search, Send, WandSparkles } from 'lucide-react';
import { api } from './api.js';

/* ---------- Application kit: cover letter, interview prep, skills in demand ---------- */

function useCopy() {
  const [done, setDone] = useState(false);
  const copy = async (text) => {
    try { await navigator.clipboard.writeText(text); setDone(true); setTimeout(() => setDone(false), 1600); } catch { /* clipboard blocked */ }
  };
  return [done, copy];
}

function fileSafe(value) {
  return (value || 'job').replace(/[^\w-]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 60) || 'job';
}

/** A cover letter drafted from resume facts, editable, with an optional fact-checked AI polish. */
export function CoverLetterPanel({ body, jobTitle, onApply }) {
  const [result, setResult] = useState(null);
  const [letter, setLetter] = useState('');
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const [needConsent, setNeedConsent] = useState(false);
  const [applied, setApplied] = useState(false);
  const [copied, copy] = useCopy();

  const request = async (useAi, consent = false) => {
    setBusy(useAi ? 'ai' : 'draft'); setError('');
    try {
      const data = await api('/resume/cover-letter', { method: 'POST', body: JSON.stringify({ ...body, use_ai: useAi, external_ai_consent: consent }) });
      setResult(data);
      if (!useAi || data.ai_status === 'ok') setLetter(data.letter);
      setNeedConsent(false);
    } catch (err) {
      if (/Confirm before sending/i.test(err.message)) setNeedConsent(true);
      else setError(err.message || 'Could not write a cover letter for this job.');
    } finally { setBusy(''); }
  };
  useEffect(() => { request(false); }, [body.job_id, body.title]);

  const download = () => {
    const url = URL.createObjectURL(new Blob([letter], { type: 'text/plain;charset=utf-8' }));
    const a = Object.assign(document.createElement('a'), { href: url, download: `cover-letter-${fileSafe(jobTitle)}.txt` });
    a.click(); URL.revokeObjectURL(url);
  };
  const apply = async () => {
    setBusy('apply');
    try { await onApply(letter); setApplied(true); } catch { /* the app shows the error */ } finally { setBusy(''); }
  };

  if (!result) return busy ? <div className="local-review-loading" role="status"><span className="review-spinner" />Writing a draft from your resume…</div>
    : error ? <p className="tailor-error" role="alert">{error}</p> : null;
  const facts = result.facts_used;
  return (
    <div className="kit-panel">
      <p className="tailor-note">
        This draft uses only what your resume says{facts.skills.length ? <>: <b>{facts.skills.join(', ')}</b></> : ''}
        {facts.lines.length ? ` and ${facts.lines.length} of your closest lines` : ''}. Edit it so it sounds like you.
      </p>
      <label className="kit-letter-label" htmlFor="kit-letter">Cover letter</label>
      <textarea id="kit-letter" className="kit-letter" rows={15} value={letter} onChange={(e) => setLetter(e.target.value)} maxLength={4000} />
      <div className="kit-letter-meta"><span>{letter.trim().split(/\s+/).filter(Boolean).length} words</span>{letter !== result.draft && <button type="button" className="text-link" onClick={() => setLetter(result.draft)}><RotateCcw size={13} /> Back to plain draft</button>}</div>
      {result.ai_message && <p className={`tailor-note kit-ai-note ${result.ai_status}`}>{result.ai_message}</p>}
      {needConsent && <p className="tailor-note">This server uses NVIDIA hosted AI, so your resume text would leave this computer.</p>}
      {error && <p className="tailor-error" role="alert">{error}</p>}
      <div className="kit-actions">
        <button type="button" className="button button-outline" onClick={() => copy(letter)}>{copied ? <><ClipboardCheck size={15} /> Copied</> : <><Copy size={15} /> Copy</>}</button>
        <button type="button" className="button button-outline" onClick={download}><Download size={15} /> Download .txt</button>
        <button type="button" className="button button-outline" onClick={() => request(true, needConsent)} disabled={busy !== ''}>
          <WandSparkles size={15} /> {busy === 'ai' ? 'Polishing…' : needConsent ? 'Send to NVIDIA AI and polish' : 'Polish with AI'}
        </button>
        {onApply && (applied
          ? <span className="kit-applied"><Check size={15} /> Applied with this letter</span>
          : <button type="button" className="button button-dark" onClick={apply} disabled={busy !== '' || !letter.trim()}><Send size={15} /> {busy === 'apply' ? 'Applying…' : 'Apply with this letter'}</button>)}
      </div>
    </div>
  );
}

/** Likely interview questions for one job; each tip opens on request so the candidate can try first. */
export function InterviewPrepPanel({ body }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  const [ready, setReady] = useState({});
  const [copied, copy] = useCopy();
  useEffect(() => {
    let live = true;
    setData(null); setError('');
    api('/resume/interview-prep', { method: 'POST', body: JSON.stringify(body) })
      .then((d) => { if (live) setData(d); })
      .catch((err) => { if (live) setError(err.message || 'Could not prepare questions for this job.'); });
    return () => { live = false; };
  }, [body.job_id, body.title]);

  if (error) return <p className="tailor-error" role="alert">{error}</p>;
  if (!data) return <div className="local-review-loading" role="status"><span className="review-spinner" />Preparing questions…</div>;
  const groups = data.questions.reduce((acc, q) => { (acc[q.group] ||= []).push(q); return acc; }, {});
  const done = Object.values(ready).filter(Boolean).length;
  const asText = data.questions.map((q, i) => `${i + 1}. ${q.question}\n   Tip: ${q.tip}`).join('\n\n');
  return (
    <div className="kit-panel">
      <div className="kit-prep-head">
        <p className="tailor-note">Say your answer out loud first, then open the tip. Tips point to lines on your own resume.</p>
        <button type="button" className="button button-outline" onClick={() => copy(asText)}>{copied ? <><ClipboardCheck size={15} /> Copied</> : <><Copy size={15} /> Copy all</>}</button>
      </div>
      <div className="kit-progress" aria-live="polite"><span><i style={{ width: `${Math.round(100 * done / data.questions.length)}%` }} /></span>{done} of {data.questions.length} ready</div>
      {Object.entries(groups).map(([group, items]) => (
        <section key={group} className="kit-group">
          <h3>{group}</h3>
          {items.map((q) => (
            <details key={q.question} className={`kit-question ${ready[q.question] ? 'is-ready' : ''}`}>
              <summary>{q.question}</summary>
              <p>{q.tip}</p>
              <label className="kit-ready"><input type="checkbox" checked={!!ready[q.question]} onChange={(e) => setReady({ ...ready, [q.question]: e.target.checked })} /> I can answer this</label>
            </details>
          ))}
        </section>
      ))}
    </div>
  );
}

/** The skills live job ads ask for most, marked against the candidate's resume. */
export function SkillDemandPanel({ hasResume }) {
  const [role, setRole] = useState('');
  const [query, setQuery] = useState('');
  const [kind, setKind] = useState('technical');
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  useEffect(() => {
    let live = true;
    setError('');
    api(`/insights/skill-demand?limit=15&role=${encodeURIComponent(query)}`)
      .then((d) => { if (live) setData(d); })
      .catch((err) => { if (live) setError(err.message || 'Could not load skill demand.'); });
    return () => { live = false; };
  }, [query, hasResume]);

  const items = (data?.skills || []).filter((s) => s.kind === kind);
  const max = Math.max(1, ...items.map((s) => s.jobs));
  return (
    <article className="panel skill-demand">
      <div className="skill-demand-head">
        <div>
          <div className="section-kicker">From live job ads</div>
          <h2>Skills employers ask for</h2>
          <p>{data ? `Counted across ${data.jobs_with_skills.toLocaleString()} active ${query ? `“${query}” ` : ''}jobs on Pathway.` : 'Counting skills across active jobs…'}</p>
        </div>
        <form className="skill-demand-search" onSubmit={(e) => { e.preventDefault(); setQuery(role.trim()); }} role="search">
          <label className="sr-only" htmlFor="demand-role">Job title</label>
          <input id="demand-role" value={role} onChange={(e) => setRole(e.target.value)} placeholder="Job title, e.g. data analyst" maxLength={80} />
          <button className="button button-outline" type="submit"><Search size={14} /> Filter</button>
        </form>
      </div>
      <div className="kit-tabs small" role="tablist" aria-label="Skill type">
        {[['technical', 'Tools and technical'], ['general', 'Workplace and field']].map(([key, label]) => (
          <button key={key} type="button" role="tab" aria-selected={kind === key} className={kind === key ? 'selected' : ''} onClick={() => setKind(key)}>{label}</button>
        ))}
      </div>
      {error && <p className="tailor-error" role="alert">{error}</p>}
      {data && !items.length && <p className="tailor-note">No jobs with that title list skills right now. Try a broader title.</p>}
      <ol className="demand-list">
        {items.map((s) => (
          <li key={s.skill} title={`${s.skill}: ${s.jobs.toLocaleString()} jobs (${s.share}%)`} className={s.have ? 'have' : ''}>
            <span className="demand-name">{s.skill}</span>
            <span className="demand-bar" aria-hidden="true"><i style={{ width: `${Math.max(2, Math.round(100 * s.jobs / max))}%` }} /></span>
            <span className="demand-count">{s.jobs.toLocaleString()}</span>
            <span className="demand-have">{s.have ? <><Check size={13} /> On your resume</> : ''}</span>
          </li>
        ))}
      </ol>
      {data?.has_resume && kind === 'technical' && data.top_missing.length > 0 && (
        <div className="demand-missing">
          <h3>In demand, not on your resume</h3>
          <ul className="tailor-missing">{data.top_missing.slice(0, 3).map((m) => <li key={m.skill}><b>{m.skill}</b><span>{m.hint}</span></li>)}</ul>
        </div>
      )}
      {!hasResume && <p className="tailor-note">Upload a resume to see which of these you already have.</p>}
    </article>
  );
}
