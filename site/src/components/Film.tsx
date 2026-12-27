import { useEffect, useRef } from 'react';
import SectionHeading from '../ui/SectionHeading';

export default function Film() {
  const section = useRef<HTMLElement>(null);

  // akf.dev/#film is linked from the README; ScrollToTop runs on load, so scroll after it.
  useEffect(() => {
    if (window.location.hash !== '#film') return;
    const id = window.setTimeout(() => section.current?.scrollIntoView(), 50);
    return () => window.clearTimeout(id);
  }, []);

  return (
    <section id="film" ref={section} className="py-20 px-6">
      <div className="max-w-4xl mx-auto">
        <SectionHeading
          title="Receipts, in one zoom out"
          subtitle="“Tests pass” can hide a failure. Start at one “exit 0” and watch what receipts reveal."
        />
        <video
          className="mx-auto w-full max-w-[340px] aspect-[9/16] rounded-2xl border border-border-subtle bg-black"
          poster="/film-poster.jpg"
          controls
          playsInline
          preload="none"
          aria-label="Receipts deep dive, 32 seconds: a zoom out from a hidden test failure to the AI native file format"
        >
          <source src="/film.mp4" type="video/mp4" />
          <track kind="captions" src="/film.vtt" srcLang="en" label="English" />
        </video>
        <p className="mt-4 text-sm text-text-secondary text-center">
          Numbers are from the maker’s own logs on 23 December 2026: 1,454 runs, 233 printed failures but exited 0.
          Terminal and file details are examples.
        </p>
      </div>
    </section>
  );
}
