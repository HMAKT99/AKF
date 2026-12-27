import { useRef, useState } from 'react';

export default function IntroFilm() {
  const video = useRef<HTMLVideoElement>(null);
  const [started, setStarted] = useState(false);

  return (
    <figure id="intro" className="mt-8 max-w-3xl mx-auto scroll-mt-24">
      <div className="relative">
        <video
          ref={video}
          className="block w-full aspect-video rounded-2xl border border-border-subtle bg-surface-raised shadow-xl"
          poster="/intro-poster.jpg"
          controls={started}
          playsInline
          preload="none"
          onPlay={() => setStarted(true)}
          aria-label="Introducing AKF, a 31-second film with music and on-screen text: who made a file, what it used and what was checked"
        >
          <source src="/intro.mp4" type="video/mp4" />
        </video>
        {!started && (
          <button
            type="button"
            onClick={() => {
              setStarted(true);
              video.current?.play().catch(() => {});
            }}
            className="group absolute inset-0 flex items-start justify-end p-2 sm:p-5 rounded-2xl cursor-pointer"
            aria-label="Play the film: Introducing AKF, 31 seconds"
          >
            <span className="inline-flex items-center gap-1.5 px-3 py-1.5 sm:gap-2 sm:px-5 sm:py-2.5 rounded-full bg-text-primary text-white text-xs sm:text-base font-medium shadow-lg group-hover:bg-accent transition-colors">
              <svg className="w-4 h-4" fill="currentColor" viewBox="0 0 24 24" aria-hidden="true">
                <path d="M8 5.14v13.72a1 1 0 001.5.86l11-6.86a1 1 0 000-1.72l-11-6.86a1 1 0 00-1.5.86z" />
              </svg>
              Watch the film · 0:31
            </span>
          </button>
        )}
      </div>
      <figcaption className="mt-3 text-xs text-text-secondary">
        Numbers in the film are from the maker’s own logs on 27 December 2026. File details are examples.
      </figcaption>
    </figure>
  );
}
