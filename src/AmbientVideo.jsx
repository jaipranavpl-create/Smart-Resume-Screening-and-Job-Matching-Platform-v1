import React, { useEffect, useRef } from 'react';

export default function AmbientVideo({ className = '' }) {
  const videoRef = useRef(null);

  useEffect(() => {
    const video = videoRef.current;
    if (!video) return undefined;
    const preference = window.matchMedia('(prefers-reduced-motion: reduce)');
    const syncPlayback = () => {
      if (preference.matches) video.pause();
      else video.play().catch(() => {});
    };
    syncPlayback();
    preference.addEventListener?.('change', syncPlayback);
    return () => {
      preference.removeEventListener?.('change', syncPlayback);
      video.pause();
    };
  }, []);

  return <video ref={videoRef} className={className} muted loop playsInline preload="metadata" aria-hidden="true" tabIndex={-1}>
    <source src="/pathway-hero.mp4" type="video/mp4"/>
  </video>;
}
