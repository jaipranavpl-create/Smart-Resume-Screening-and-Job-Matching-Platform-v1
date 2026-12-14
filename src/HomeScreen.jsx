import React, { useEffect, useState } from 'react';
import { Activity, ArrowRight, ArrowUpRight, BriefcaseBusiness, Check, FileText, GraduationCap, LogIn, MapPin, ShieldCheck, Sparkles, Users } from 'lucide-react';
import { api } from './api.js';

const steps = [
  { number: '01', title: 'Add your resume', text: 'Upload a PDF, DOCX, or TXT resume. Pathway extracts your experience and skills.', icon: FileText },
  { number: '02', title: 'See your fit', text: 'Compare your profile with a selected vacancy and understand the skills behind the score.', icon: Activity },
  { number: '03', title: 'Take your next step', text: 'Get practical resume feedback, explore learning resources, and follow your applications.', icon: ArrowRight },
];
const qualifications = ['SSLC', 'Plus Two', 'ITI', 'Diploma', 'B.Com', 'B.Sc', 'B.Tech', 'MBA', 'M.Tech'];

function postedDate(value) {
  if (!value) return '';
  const numeric = typeof value === 'string' && /^\d{9,16}$/.test(value) ? Number(value) : value;
  const timestamp = typeof numeric === 'number' ? (numeric < 100000000000 ? numeric * 1000 : numeric) : numeric;
  const date = new Date(timestamp);
  return Number.isNaN(date.getTime()) ? '' : date.toLocaleDateString(undefined, { month: 'short', day: 'numeric' });
}

export default function HomeScreen({ onLogin, onSignup, onRecruiterSignup }) {
  const [vacancies, setVacancies] = useState([]);
  const [governmentSources, setGovernmentSources] = useState([]);

  useEffect(() => {
    let cancelled = false;
    Promise.allSettled([api('/jobs?limit=4'), api('/jobs/sources')]).then(results => {
      if (cancelled) return;
      if (results[0].status === 'fulfilled') setVacancies(results[0].value.items || []);
      if (results[1].status === 'fulfilled') setGovernmentSources(results[1].value.india_official_portals || []);
    });
    return () => { cancelled = true; };
  }, []);

  useEffect(() => {
    const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    const nodes = [...document.querySelectorAll('[data-home-reveal]')];
    const canObserve = 'IntersectionObserver' in window;
    let revealObserver;
    if (reduced || !canObserve) {
      nodes.forEach(node => node.classList.add('is-visible'));
    } else {
      revealObserver = new IntersectionObserver(entries => entries.forEach(entry => {
        if (entry.isIntersecting) {
          entry.target.classList.add('is-visible');
          revealObserver.unobserve(entry.target);
        }
      }), { threshold: .12 });
      nodes.forEach(node => revealObserver.observe(node));
    }

    return () => revealObserver?.disconnect();
  }, []);

  const goTo = id => document.getElementById(id)?.scrollIntoView({ behavior: window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' });
  return <div className="pathway-home" id="home">
    <header className="home-header">
      <a className="home-brand" href="#home" aria-label="Pathway home"><span><Sparkles size={18}/></span>pathway<i>.</i></a>
      <nav className="home-header-links" aria-label="Main navigation"><a href="#how">How it works</a><a href="#vacancies">Jobs</a><a href="#recruiters">For recruiters</a></nav>
      <div className="home-header-actions"><button className="home-login" onClick={onLogin}>Log in</button><button className="home-primary home-header-cta" onClick={onSignup}>Create account <ArrowRight size={15}/></button></div>
    </header>

    <main>
      <section className="home-hero home-section" data-home-section="home">
        <div className="home-hero-copy" data-home-reveal>
          <span className="home-eyebrow"><span/> SMART RESUME & JOB MATCHING</span>
          <h1>Find work that<br/><em>fits your future.</em></h1>
          <p>Turn your resume into a clearer path forward. Explore private-sector and government vacancies, see how your skills line up, and get useful next steps.</p>
          <div className="home-sector-chips" aria-label="Supported job sectors"><button type="button" onClick={() => goTo('vacancies')}>Private sector jobs</button><button type="button" onClick={() => goTo('gov-portals')}>Government jobs</button></div>
          <div className="home-hero-actions"><button className="home-primary" onClick={onSignup}>Build my profile <ArrowRight size={16}/></button><button className="home-secondary" onClick={() => goTo('vacancies')}>Explore vacancies <ArrowUpRight size={15}/></button></div>
          <div className="home-trust"><span><ShieldCheck size={14}/> Your resume stays in your Pathway account</span><i>·</i><span>Matching is guidance, not a hiring decision</span></div>
        </div>

        <div className="home-visual" data-home-reveal aria-label="Illustrative Pathway resume and job match preview">
          <div className="home-visual-orbit orbit-one"/><div className="home-visual-orbit orbit-two"/>
          <article className="home-resume-sheet">
            <div className="home-sheet-top"><span className="home-sheet-avatar">P</span><div><b>Your profile</b><small>Resume insights</small></div><span className="home-sheet-ready"><i/> READY</span></div>
            <div className="home-sheet-rule"/><div className="home-sheet-heading">CORE SKILLS</div>
            <div className="home-sheet-skills"><span>Python</span><span>Data analysis</span><span>SQL</span><span>Communication</span></div>
            <div className="home-sheet-heading">EXPERIENCE</div><div className="home-sheet-lines"><i/><i/><i/><i/></div>
            <div className="home-scan-beam"/>
          </article>
          <article className="home-match-card"><div className="home-match-top"><span className="home-match-icon"><BriefcaseBusiness size={15}/></span><span>ILLUSTRATIVE MATCH</span><Sparkles size={15}/></div><h2>Data Analyst</h2><p>Example role · Skill comparison preview</p><div className="home-match-meter"><div><span>Profile alignment</span><b>82%</b></div><i><span/></i></div><div className="home-match-chips"><span><Check size={11}/> SQL</span><span><Check size={11}/> Data analysis</span><span className="home-gap-chip">1 skill gap</span></div></article>
          <div className="home-visual-note"><Sparkles size={12}/> Example interface preview · not a real vacancy or score</div>
        </div>
        <a className="home-scroll-cue" href="#how"><span/> See how Pathway works</a>
      </section>

      <section className="home-proof-strip" aria-label="Pathway features"><span>ONE PROFILE</span><i/><span>SKILL-BY-SKILL MATCH</span><i/><span>TWO JOB LISTS</span><i/><span>USEFUL NEXT STEPS</span></section>

      <section className="home-how home-section" id="how" data-home-section="how">
        <div className="home-section-heading" data-home-reveal><div><span className="home-eyebrow"><span/> YOUR NEXT STEP, MADE CLEAR</span><h2>A better search starts<br/>with <em>your story.</em></h2></div><p>Pathway brings resume insights and job discovery together, so you can spend less time guessing what to do next.</p></div>
        <div className="home-step-grid">{steps.map(({ number, title, text, icon: Icon }) => <article className="home-step-card" data-home-reveal key={number}><div className="home-step-top"><span>{number}</span><Icon size={19}/></div><h3>{title}</h3><p>{text}</p><div className="home-step-line"/></article>)}</div>
      </section>

      <section className="home-jobs home-section" id="vacancies" data-home-section="vacancies">
        <div className="home-section-heading" data-home-reveal><div><span className="home-eyebrow"><span/> OPPORTUNITIES, WITH THEIR SOURCES</span><h2>See what’s <em>open.</em></h2></div><p>Listings show where they came from. Open the original posting to confirm details and apply.</p></div>
        {vacancies.length ? <div className="home-job-grid">{vacancies.slice(0, 4).map((job, index) => <article className="home-job-card" data-home-reveal key={job.id}>
          <div className="home-job-top"><span className={`home-company-mark mark-${index % 4}`}>{(job.company || '?').slice(0, 1).toUpperCase()}</span><span className="home-source-pill"><i/> {job.source_credit || job.source || 'Source unavailable'}</span>{job.apply_url&&<a className="home-job-open" href={job.apply_url} target="_blank" rel="noreferrer" aria-label={`Open original ${job.title} listing`}><ArrowUpRight size={15}/></a>}</div>
          <h3>{job.title}</h3><strong>{job.company}</strong><div className="home-job-meta"><span><MapPin size={12}/>{job.location || job.country || 'Location varies'}</span><span>{postedDate(job.posted_at) ? `Posted ${postedDate(job.posted_at)}` : 'Posting date unavailable'}</span></div>
        </article>)}</div> : <div className="home-empty-jobs" data-home-reveal><BriefcaseBusiness size={20}/><div><strong>Vacancies will appear here when sources are available.</strong><span>Refresh the job feed after signing in to check connected sources.</span></div><button onClick={onSignup}>Explore Pathway <ArrowRight size={14}/></button></div>}
        <div className="home-gov-row" id="gov-portals" data-home-reveal><div><span className="home-gov-icon"><GraduationCap size={16}/></span><div><strong>Looking for Indian government recruitment?</strong><span>Go straight to official notices and portals.</span></div></div>{governmentSources.slice(0, 3).map(source => <a key={source.name} href={source.url} target="_blank" rel="noreferrer">{source.name}<ArrowUpRight size={13}/></a>)}</div>
      </section>

      <section className="home-qualifications home-section" id="qualifications" data-home-section="qualifications">
        <div className="home-qualification-copy" data-home-reveal><span className="home-eyebrow"><span/> EVERY CAREER STAGE</span><h2>Every qualification<br/><em>counts.</em></h2><p>From SSLC and ITI to postgraduate study, find a starting point that reflects your experience. Always confirm eligibility in the original job notice.</p><button className="home-light-button" onClick={onSignup}>Find your next step <ArrowRight size={15}/></button></div>
        <div className="home-qualification-board" data-home-reveal>{qualifications.map((level, index) => <div key={level} className={`home-qualification-tile tile-${index % 3}`}><span>0{index + 1}</span><strong>{level}</strong><ArrowUpRight size={14}/></div>)}</div>
      </section>

      <section className="home-recruiters home-section" id="recruiters" data-home-section="recruiters">
        <div className="home-recruiter-board" data-home-reveal><div className="home-board-head"><span><Users size={15}/> RECRUITER WORKSPACE</span><span className="home-board-live"><i/> ORGANIZED</span></div><div className="home-board-role"><div><small>OPEN ROLE</small><strong>Senior Product Designer</strong></div><span>12 applicants</span></div>{[['Candidate A', 91], ['Candidate B', 84], ['Candidate C', 73]].map(([name, score], index) => <div className="home-rank-row" key={name}><span className="home-rank-number">0{index + 1}</span><span>{name}</span><i><b style={{ width: `${score}%` }}/></i><strong>{score}</strong></div>)}<p>Illustrative ranking preview · not real applicants</p></div>
        <div className="home-recruiter-copy" data-home-reveal><span className="home-eyebrow"><span/> FOR RECRUITERS</span><h2>Find the signal<br/>in every <em>application.</em></h2><p>Post a role, review skill-match explanations, and keep applicant decisions organized in one workspace.</p><button className="home-primary" onClick={onRecruiterSignup}>Create a recruiter account <ArrowRight size={15}/></button></div>
      </section>

      <section className="home-final-cta" data-home-reveal><span className="home-eyebrow"><span/> YOUR NEXT CHAPTER STARTS HERE</span><h2>Make your next move<br/><em>with clarity.</em></h2><p>Create your profile to explore jobs, understand your fit, and build a practical plan forward.</p><div><button className="home-primary" onClick={onSignup}>Get started <ArrowRight size={16}/></button><button className="home-secondary" onClick={onLogin}>I already have an account <LogIn size={15}/></button></div></section>
    </main>

    <footer className="home-footer"><a className="home-brand" href="#home"><span><Sparkles size={15}/></span>pathway<i>.</i></a><span>Resume insights and job discovery in one place.</span><button onClick={onLogin}>Sign in <ArrowRight size={14}/></button></footer>
  </div>;
}
