/** Shared timing for the landing intro: the typewriter, the overlay lift, and the hero reveal. */
export const INTRO_WORD = "Waypoint.";
export const CHAR_INTERVAL = 140;
export const TYPE_START = 600;
export const LIFT_AT = TYPE_START + INTRO_WORD.length * CHAR_INTERVAL + 700;
export const REVEAL_AT = LIFT_AT + 1300;
export const DONE_AT = LIFT_AT + 2100;

/**
 * intro: typing on the overlay. lifting: overlay slides up, horizon rises.
 * revealed: hero text fades in. done: intro over, scroll choreography takes over.
 */
export type IntroPhase = "intro" | "lifting" | "revealed" | "done";

/**
 * Runs before the landing markup paints and decides whether the intro plays, so neither the overlay
 * nor hidden hero text ever flashes. Plays once per tab session, only on "/", never with reduced motion.
 */
export const INTRO_DECISION_SCRIPT = `(function(){var r=document.documentElement;try{if(r.dataset.wpIntro==="done")return;var m=window.matchMedia("(prefers-reduced-motion: reduce)").matches;var s=window.sessionStorage.getItem("wp-intro-seen");if(m||s||window.location.pathname!=="/"){r.dataset.wpIntro="skip";return;}window.sessionStorage.setItem("wp-intro-seen","1");r.dataset.wpIntro="play";}catch(e){r.dataset.wpIntro="skip";}})();`;
