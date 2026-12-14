import React, { useEffect, useRef, useState } from 'react';
import { ArrowDown, ArrowRight, ArrowUpRight, BriefcaseBusiness, FileCheck2, FileText, GraduationCap, Home, LogIn, Sparkles, Target, Users, Workflow } from 'lucide-react';
import { api } from './api.js';
import AmbientVideo from './AmbientVideo.jsx';

const processSteps = [
  ['Upload', 'Start with the resume you already have.', 'Upload a PDF, DOCX, or TXT file to create your candidate profile.'],
  ['Read', 'We turn it into a useful profile.', 'Review the sections, skills, and experience detected from your resume.'],
  ['Match', 'See how a role fits your skills.', 'Compare your resume with one vacancy and see matched skills and gaps.'],
  ['Explore', 'Choose your next step.', 'Browse current source listings and follow official government recruitment notices.'],
];
const qualifications = ['SSLC', 'Plus Two', 'ITI', 'Diploma', 'B.Com', 'B.Sc', 'B.Tech', 'MBA', 'M.Tech'];
const sampleRankings = [
  ['Candidate 01', 92], ['Candidate 02', 88], ['Candidate 03', 81], ['Candidate 04', 74], ['Candidate 05', 66],
];
const clamp = (value, min = 0, max = 1) => Math.min(max, Math.max(min, value));
const segment = (value, start, end) => clamp((value - start) / (end - start));
const easeOut = value => 1 - Math.pow(1 - value, 3);
function vacancyDate(value) {
  let stamp = value;
  if (typeof stamp === 'string' && /^\d{9,16}$/.test(stamp)) stamp = Number(stamp);
  if (typeof stamp === 'number') stamp = stamp < 100000000000 ? stamp * 1000 : stamp;
  const parsed = new Date(stamp || '');
  return Number.isNaN(parsed.getTime()) ? '' : new Intl.DateTimeFormat(undefined, { month: 'short', day: 'numeric' }).format(parsed);
}

export default function MarketingLanding({ onLogin, onSignup, onRecruiterSignup }) {
  const trackRef = useRef(null);
  const stageRef = useRef(null);
  const ringRef = useRef(null);
  const percentRef = useRef(null);
  const scanRef = useRef(null);
  const [activeStep, setActiveStep] = useState(0);
  const [homeSection, setHomeSection] = useState('top');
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
    const track = trackRef.current;
    const stage = stageRef.current;
    if (!track || !stage) return undefined;
    const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    let target = 0;
    let current = 0;
    let frame = 0;
    let previousStep = -1;
    const captions = stage.querySelectorAll('.hm-caption');
    const railItems = stage.querySelectorAll('.hm-rail-step');
    const skills = stage.querySelectorAll('.hm-skill');

    const measure = () => {
      const rect = track.getBoundingClientRect();
      target = clamp(-rect.top / Math.max(1, track.offsetHeight - window.innerHeight));
      if (!frame) frame = requestAnimationFrame(render);
    };
    const render = () => {
      frame = 0;
      current = reduced ? target : current + (target - current) * .16;
      if (Math.abs(current - target) < .001) current = target;
      const p = current;
      const match = easeOut(segment(p, .48, .69));
      const revealJobs = easeOut(segment(p, .72, .89));
      const moveResume = easeOut(segment(p, .68, .87));
      const mobile = window.matchMedia('(max-width: 760px)').matches;
      const compactMobile = mobile && window.innerHeight < 700;
      const step = p < .18 ? 0 : p < .40 ? 1 : p < .70 ? 2 : 3;
      stage.style.setProperty('--scene-progress', p.toFixed(3));
      stage.style.setProperty('--resume-opacity', easeOut(segment(p, .015, .105)).toFixed(3));
      stage.style.setProperty('--resume-x', mobile ? '0px' : `${-window.innerWidth * .25 * moveResume}px`);
      stage.style.setProperty('--resume-y', mobile ? `${-window.innerHeight * (compactMobile ? .09 : .08) * moveResume}px` : `${-24 * moveResume}px`);
      stage.style.setProperty('--resume-scale', (1 - .035 * moveResume).toFixed(3));
      stage.style.setProperty('--jobs-opacity', revealJobs.toFixed(3));
      stage.style.setProperty('--jobs-x', mobile ? '0px' : `${window.innerWidth * (.35 - .10 * revealJobs)}px`);
      stage.style.setProperty('--scan-opacity', segment(p, .17, .26) * (1 - segment(p, .39, .45)));
      if (scanRef.current) {
        const scanDistance = Math.max(80, (scanRef.current.parentElement?.clientHeight || 340) - 48);
        scanRef.current.style.transform = `translateY(${Math.round(segment(p, .20, .39) * scanDistance)}px)`;
      }
      skills.forEach((skill, index) => skill.classList.toggle('is-hit', p >= .32 + index * .045));
      if (ringRef.current) ringRef.current.style.strokeDashoffset = String(251 - 251 * match);
      if (percentRef.current) percentRef.current.textContent = `${Math.round(match * 92)}%`;
      if (step !== previousStep) {
        previousStep = step;
        setActiveStep(step);
        captions.forEach((caption, index) => caption.classList.toggle('is-active', index === step));
        railItems.forEach((item, index) => item.classList.toggle('is-active', index === step));
      }
      if (!reduced && Math.abs(current - target) >= .001) frame = requestAnimationFrame(render);
    };

    measure();
    window.addEventListener('scroll', measure, { passive: true });
    window.addEventListener('resize', measure);
    window.visualViewport?.addEventListener('resize', measure);
    return () => {
      window.removeEventListener('scroll', measure);
      window.removeEventListener('resize', measure);
      window.visualViewport?.removeEventListener('resize', measure);
      if (frame) cancelAnimationFrame(frame);
    };
  }, []);

  useEffect(() => {
    const board = document.querySelector('.hm-board');
    if (!board || !('IntersectionObserver' in window)) {
      board?.classList.add('is-visible');
      return undefined;
    }
    const observer = new IntersectionObserver(entries => entries.forEach(entry => {
      if (entry.isIntersecting) {
        entry.target.classList.add('is-visible');
        observer.unobserve(entry.target);
      }
    }), { threshold: .22 });
    observer.observe(board);
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    const sections = [
      ['top', document.querySelector('.hm-hero')],
      ['process', document.getElementById('process')],
      ['qualifications', document.getElementById('qualifications')],
      ['recruiters', document.getElementById('recruiters')],
    ].filter(([, node]) => node);
    sections.forEach(([key, node]) => { node.dataset.dockSection = key; });
    const observer = new IntersectionObserver(entries => {
      const visible = entries.filter(entry => entry.isIntersecting).sort((a, b) => b.intersectionRatio - a.intersectionRatio)[0];
      if (visible) setHomeSection(visible.target.dataset.dockSection);
    }, { rootMargin: '-28% 0px -58% 0px', threshold: [0, .08, .18, .3] });
    sections.forEach(([, node]) => observer.observe(node));
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    const finePointer = window.matchMedia('(hover: hover) and (pointer: fine)').matches;
    if (reduced || !finePointer) return undefined;
    const board = document.querySelector('.hm-board-wrap');
    const tilt = event => {
      if (!board) return;
      const rect = board.getBoundingClientRect();
      const x = (event.clientX - rect.left) / rect.width - .5;
      const y = (event.clientY - rect.top) / rect.height - .5;
      board.style.setProperty('--board-tilt-x', `${(-y * 5).toFixed(2)}deg`);
      board.style.setProperty('--board-tilt-y', `${(x * 6).toFixed(2)}deg`);
    };
    const resetTilt = () => {
      if (!board) return;
      board.style.setProperty('--board-tilt-x', '0deg');
      board.style.setProperty('--board-tilt-y', '0deg');
    };
    const magnets = [...document.querySelectorAll('.hm-hero-actions .hm-btn, .hm-dock-join')];
    const bindMagnet = button => {
      const move = event => {
        const rect = button.getBoundingClientRect();
        button.style.setProperty('--magnet-x', `${((event.clientX - rect.left) / rect.width - .5) * 6}px`);
        button.style.setProperty('--magnet-y', `${((event.clientY - rect.top) / rect.height - .5) * 5}px`);
      };
      const reset = () => {
        button.style.setProperty('--magnet-x', '0px');
        button.style.setProperty('--magnet-y', '0px');
      };
      button.addEventListener('pointermove', move);
      button.addEventListener('pointerleave', reset);
      return () => {
        button.removeEventListener('pointermove', move);
        button.removeEventListener('pointerleave', reset);
      };
    };
    board?.addEventListener('pointermove', tilt);
    board?.addEventListener('pointerleave', resetTilt);
    const unbindMagnets = magnets.map(bindMagnet);
    return () => {
      board?.removeEventListener('pointermove', tilt);
      board?.removeEventListener('pointerleave', resetTilt);
      unbindMagnets.forEach(unbind => unbind());
    };
  }, []);

  const startResume = () => onSignup();
  return <div className="hm-page">
    <div className="hm-aurora" aria-hidden="true"/>
    <nav className="hm-nav">
      <a className="hm-logo" href="#top" aria-label="Pathway home"><span><i/></span>Pathway</a>
      <div className="hm-nav-links"><a href="#process">How it works</a><a href="#qualifications">Career stages</a><a href="#recruiters">For recruiters</a></div>
      <div className="hm-nav-actions"><button className="hm-login" onClick={onLogin}>Log in</button><button className="hm-btn hm-btn-gold" onClick={startResume}>Create account <ArrowRight size={15}/></button></div>
    </nav>

    <main id="top">
      <header className="hm-hero">
        <AmbientVideo className="hm-hero-video"/>
        <div className="hm-hero-glow" aria-hidden="true"/>
        <div className="hm-hero-copy">
          <span className="hm-eyebrow">SMART RESUME & JOB MATCHING</span>
          <h1 aria-label="Your resume already knows which jobs fit."><span style={{'--word-order':0}}>Your</span> <span style={{'--word-order':1}}>resume</span> <span style={{'--word-order':2}}>already</span> <span style={{'--word-order':3}}>knows</span> <span style={{'--word-order':4}}>which</span> <span style={{'--word-order':5}}>jobs</span> <span style={{'--word-order':6}}>fit.</span></h1>
          <p>Upload your resume once. Explore current vacancies, understand your fit, and get practical suggestions for your next application.</p>
          <div className="hm-hero-actions"><button className="hm-btn hm-btn-gold" onClick={startResume}>Get started <ArrowRight size={16}/></button><button className="hm-btn hm-btn-ghost" onClick={onRecruiterSignup}>I’m hiring <Users size={15}/></button></div>
        </div>
        <button className="hm-scroll-hint" onClick={() => document.getElementById('process')?.scrollIntoView({ behavior: window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' })}><i/><span>Scroll to see how it works</span><ArrowDown size={14}/></button>
        <div className="hm-hero-mark" aria-hidden="true">H<span>.</span></div>
      </header>

      <section className="hm-track" id="process" ref={trackRef} aria-label="How Pathway works">
        <div className="hm-stage" ref={stageRef}>
          <div className="hm-stage-bg" aria-hidden="true"/>
          <div className="hm-captions">{processSteps.map(([label, title, text], index) => <div className={`hm-caption ${index === activeStep ? 'is-active' : ''}`} key={label}><span className="hm-eyebrow">{label.toUpperCase()}</span><h2>{title}</h2><p>{text}</p></div>)}</div>
          <div className="hm-rail" aria-hidden="true">{processSteps.map(([label], index) => <span className={`hm-rail-step ${index === activeStep ? 'is-active' : ''}`} key={label}>{label}</span>)}</div>
          <article className="hm-resume-card" aria-label="Illustrative resume and match animation">
            <div className="hm-demo-tag"><FileText size={12}/> ILLUSTRATIVE RESUME PREVIEW</div>
            <div className="hm-resume-header"><span className="hm-avatar">A</span><div><b>Candidate profile</b><small>B.Com · 1 year internship</small></div><span className="hm-example-pill">DEMO</span></div>
            <div className="hm-resume-lines"><b/><i/><i/><i/><b/><i/><i/><b/><i/><i/></div>
            <div className="hm-skill-list"><span className="hm-skill">Tally</span><span className="hm-skill">GST</span><span className="hm-skill">Excel</span><span className="hm-skill">Accounting</span></div>
            <div className="hm-resume-foot"><div className="hm-match-ring"><svg viewBox="0 0 88 88"><circle className="hm-ring-track" cx="44" cy="44" r="40"/><circle ref={ringRef} className="hm-ring-progress" cx="44" cy="44" r="40"/></svg><strong ref={percentRef}>0%</strong></div><p><b>Illustrative match</b><span>Example Accounts Executive role</span></p></div>
            <div className="hm-scan-status" aria-hidden="true"><span className="hm-scan-dot"/><span>AI SCANNING…</span></div>
            <div className="hm-scan-line" ref={scanRef} aria-hidden="true"/>
          </article>
          <div className="hm-live-jobs">
            <div className="hm-jobs-column"><h3>Official India portals</h3>{governmentSources.slice(0, 3).map(source => <a className="hm-job-card hm-portal-card" href={source.url} target="_blank" rel="noreferrer" key={source.name}><span className="hm-job-tag">OFFICIAL PORTAL</span><b>{source.name}</b><small>{source.scope}</small><ArrowUpRight size={13}/></a>)}</div>
            <div className="hm-jobs-column"><h3>Current sourced vacancies</h3>{vacancies.slice(0, 3).map(job => <a className="hm-job-card" href={job.apply_url || '#'} target={job.apply_url ? '_blank' : undefined} rel={job.apply_url ? 'noreferrer' : undefined} key={job.id}><i>LIVE SOURCE</i><b>{job.title}</b><small>{job.company} · {job.location || 'Location not specified'}</small><span className="hm-job-date">{vacancyDate(job.posted_at) ? `Posted ${vacancyDate(job.posted_at)}` : job.source_credit}</span></a>)}{!vacancies.length && <div className="hm-job-card hm-job-empty">Live listings appear here when the job feed is available.</div>}</div>
          </div>
          <div className="hm-stage-foot"><span>RESUME · SKILLS · ROLE FIT · OPPORTUNITY</span><span>{String(activeStep + 1).padStart(2, '0')} / 04</span></div>
        </div>
      </section>

      <section className="hm-qualification-band" id="qualifications">
        <div className="hm-band-heading"><span className="hm-eyebrow">CAREER STAGES</span><h2>Every qualification counts.</h2><p>Explore opportunities at different stages of your career. Confirm qualification rules on the original vacancy or official notice.</p></div>
        <div className="hm-marquee" aria-label="Education and career stages"><div className="hm-marquee-run">{[...qualifications, ...qualifications].map((item, index) => <span key={`${item}-${index}`}>{item}</span>)}</div></div>
        <div className="hm-qualification-caption"><span>SSLC TO POST GRADUATE</span><span>OPPORTUNITY IS A JOURNEY →</span></div>
      </section>

      <section className="hm-recruiters" id="recruiters">
        <div className="hm-recruiter-copy"><span className="hm-eyebrow">RECRUITER WORKSPACE</span><h2>Put the strongest match first.</h2><p>Post a role, review applicants with skill-match explanations, add private notes, and track each application from one workspace.</p><button className="hm-btn hm-btn-gold" onClick={onRecruiterSignup}>Create a recruiter account <ArrowRight size={16}/></button></div>
        <div className="hm-board-wrap"><div className="hm-board-note"><span>ILLUSTRATIVE UI PREVIEW</span><span>DEMO SCORES · NOT REAL APPLICANTS</span></div><div className="hm-board">{sampleRankings.map(([name, score], index) => <div className="hm-rank-row" key={name}><span>{name}</span><div className="hm-rank-track"><i style={{'--rank-width':`${score}%`,'--rank-order':index}}/></div><strong>{score}</strong></div>)}</div></div>
      </section>

      <section className="hm-end" id="upload">
        <span className="hm-eyebrow">YOUR NEXT STEP STARTS HERE</span><h2>One resume.<br/>A clearer way forward.</h2><p>Create your account to upload a resume, explore current roles, and review your job fit.</p><div className="hm-hero-actions"><button className="hm-btn hm-btn-gold" onClick={startResume}>Create candidate account <ArrowRight size={16}/></button><button className="hm-btn hm-btn-ghost" onClick={onRecruiterSignup}>I’m hiring <Users size={15}/></button></div>
      </section>
      <footer className="hm-footer"><a className="hm-logo" href="#top"><span><i/></span>Pathway</a><span>© {new Date().getFullYear()} Pathway · Smart resume and job matching</span><button onClick={onLogin}>Sign in <ArrowRight size={14}/></button></footer>
      <nav className="hm-home-dock" aria-label="Pathway home dock">
        <a className="hm-dock-brand" href="#top" aria-label="Pathway home"><span><Sparkles size={16}/></span></a>
        <div className="hm-dock-links">
          <a href="#top" className={homeSection === 'top' ? 'is-active' : ''} aria-current={homeSection === 'top' ? 'page' : undefined} onClick={() => setHomeSection('top')}><Home size={16}/><span>Home</span></a>
          <a href="#process" className={homeSection === 'process' ? 'is-active' : ''} aria-current={homeSection === 'process' ? 'page' : undefined} onClick={() => setHomeSection('process')}><Workflow size={16}/><span>How it works</span></a>
          <a href="#qualifications" className={homeSection === 'qualifications' ? 'is-active' : ''} aria-current={homeSection === 'qualifications' ? 'page' : undefined} onClick={() => setHomeSection('qualifications')}><GraduationCap size={16}/><span>Career stages</span></a>
          <a href="#recruiters" className={homeSection === 'recruiters' ? 'is-active' : ''} aria-current={homeSection === 'recruiters' ? 'page' : undefined} onClick={() => setHomeSection('recruiters')}><Users size={16}/><span>Recruiters</span></a>
        </div>
        <button className="hm-dock-login" onClick={onLogin} aria-label="Sign in"><LogIn size={16}/><span>Sign in</span></button>
        <button className="hm-dock-join" onClick={startResume}>Create account <ArrowRight size={15}/></button>
      </nav>
    </main>
  </div>;
}
