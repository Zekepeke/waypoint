import { INTRO_WORD, type IntroPhase } from "@/components/landing/intro";

interface PreloaderProps {
  phase: IntroPhase;
  typed: number;
  cursor: boolean;
  onSkip: () => void;
}

/** Ink overlay that types the wordmark, then lifts away. Hidden by CSS unless the intro is playing. */
export default function Preloader({ phase, typed, cursor, onSkip }: PreloaderProps) {
  const letters = Array.from(INTRO_WORD);

  return (
    <div className="lp-preloader" data-phase={phase} onClick={onSkip} aria-hidden="true">
      <div className="lp-preloader-word">
        {letters.map((ch, i) => (
          <span key={i} className={ch === "." ? "lp-preloader-dot" : undefined} data-on={i < typed}>
            {ch}
          </span>
        ))}
        {cursor && <span className="lp-preloader-cursor" />}
      </div>
    </div>
  );
}
