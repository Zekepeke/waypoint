"use client";

import Image from "next/image";
import { useRef, useState } from "react";

import { ALL_PHOTOS, PLACES } from "@/components/landing/plannerDemo";
import { useScrollProgress } from "@/components/landing/useScrollProgress";
import { premadeContent } from "@/lib/premadeTrips";
import { tripPhotos } from "@/lib/tripPhotos";

const MEMBERS = [
  { initials: "AM", name: "Ana", status: "Planning" },
  { initials: "JK", name: "Jun", status: "Joined" },
  { initials: "LT", name: "Leo", status: "Joined" },
  { initials: "RS", name: "Rosa", status: "Invited" },
];

const OPTIONS = [
  { name: "LX Factory", voters: ["AM", "JK", "RS"] },
  { name: "Time Out Market", voters: ["LT"] },
  { name: "Bairro Alto", voters: [] as string[] },
];

const ALBUM = [
  { photo: tripPhotos.lisbon, by: "JK" },
  { photo: PLACES.pasteis.photo, by: "AM" },
  { photo: PLACES.padrao.photo, by: "RS" },
  { photo: PLACES.lxfactory.photo, by: "LT" },
];

const credits = [...premadeContent.map((c) => tripPhotos[c.slug]).filter((p) => p !== undefined), ...ALL_PHOTOS];

/** Group trips, shown as the three things a crew does in a shared plan. Cards rise in as the section arrives. */
export default function CrewScene() {
  const sectionRef = useRef<HTMLElement>(null);
  const [settled, setSettled] = useState(false);

  useScrollProgress(
    sectionRef,
    (p, el) => {
      const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      const e = reduce ? 1 : Math.max(0, Math.min(1, (p - 0.12) / 0.33));
      el.style.setProperty("--lp-enter", e.toFixed(3));
      const done = e > 0.9;
      setSettled((s) => (s === done ? s : done));
    },
    "pass",
  );

  const joined = settled ? MEMBERS.length : MEMBERS.length - 1;

  return (
    <section className="lp-crew" id="groups" ref={sectionRef} aria-labelledby="lp-groups-title">
      <div className="wp-container">
        <div className="lp-head-stack lp-crew-head">
          <span className="wp-eyebrow">Group trips</span>
          <h2 className="lp-title" id="lp-groups-title">
            Group trips without the <span className="wp-emphasis">group chat chaos</span>
          </h2>
        </div>

        <div className="lp-crew-grid">
          <article className="lp-crew-card" style={{ "--lp-rise": "3rem" } as React.CSSProperties} aria-labelledby="lp-crew-invite">
            <h3 className="wp-label lp-crew-label" id="lp-crew-invite">
              Invite your crew
            </h3>
            <div>
              <div className="lp-crew-trip">Five days in Lisbon</div>
              <div className="wp-meta">
                {joined} of {MEMBERS.length} going
              </div>
            </div>
            <ul className="lp-members">
              {MEMBERS.map((m, i) => {
                const pending = i >= joined;
                return (
                  <li key={m.initials} className="lp-member" data-pending={pending || undefined}>
                    <span className="wp-avatar">{m.initials}</span>
                    <span className="lp-member-name">{m.name}</span>
                    <span className="wp-meta">{pending ? "Invited" : i === MEMBERS.length - 1 ? "Joined" : m.status}</span>
                  </li>
                );
              })}
            </ul>
            <span className="wp-button wp-button--secondary wp-button--sm lp-crew-action" aria-hidden="true">
              Copy invite link
            </span>
          </article>

          <article className="lp-crew-card" style={{ "--lp-rise": "7rem" } as React.CSSProperties} aria-labelledby="lp-crew-vote">
            <h3 className="wp-label lp-crew-label" id="lp-crew-vote">
              Vote on stops
            </h3>
            <div>
              <div className="lp-crew-trip">Dinner on day 2</div>
              <div className="wp-meta">4 votes</div>
            </div>
            <ul className="lp-votes">
              {OPTIONS.map((o, i) => (
                <li key={o.name} className="lp-vote" data-winner={(settled && i === 0) || undefined}>
                  <div className="lp-vote-row">
                    <span className="lp-member-name">{o.name}</span>
                    <span className="lp-vote-who">
                      {o.voters.map((v) => (
                        <span key={v} className="wp-avatar">
                          {v}
                        </span>
                      ))}
                    </span>
                  </div>
                  <span className="lp-vote-track">
                    <span className="lp-vote-fill" style={{ "--lp-share": o.voters.length / 4 } as React.CSSProperties} />
                  </span>
                </li>
              ))}
            </ul>
            <span className="wp-tag lp-crew-result" data-shown={settled || undefined}>
              Added to day 2
            </span>
          </article>

          <article className="lp-crew-card" style={{ "--lp-rise": "11rem" } as React.CSSProperties} aria-labelledby="lp-crew-album">
            <h3 className="wp-label lp-crew-label" id="lp-crew-album">
              Shared photo album
            </h3>
            <div>
              <div className="lp-crew-trip">Lisbon, November</div>
              <div className="wp-meta">22 photos from 4 people</div>
            </div>
            <ul className="lp-album">
              {ALBUM.map((a, i) => (
                <li key={a.photo.src} className="lp-album-photo" style={{ "--lp-i": i } as React.CSSProperties}>
                  <Image src={a.photo.src} alt={a.photo.alt} fill sizes="(max-width: 1023px) 45vw, 12rem" />
                  <span className="wp-avatar lp-album-by">{a.by}</span>
                  {i === ALBUM.length - 1 && <span className="lp-album-more">+18</span>}
                </li>
              ))}
            </ul>
          </article>
        </div>

        <p className="wp-caption lp-credits">
          Photos from Wikimedia Commons:{" "}
          {credits.map((p, i) => (
            <span key={p.src}>
              <a href={p.source} target="_blank" rel="noopener noreferrer">
                {p.credit}
              </a>{" "}
              ({p.license}){i < credits.length - 1 ? ", " : ". "}
            </span>
          ))}
          Times, hours and forecasts in the planner above are sample values.
        </p>
      </div>
    </section>
  );
}
