const icon = { width: 20, height: 20, viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", strokeWidth: 1.8, strokeLinecap: "round", strokeLinejoin: "round", "aria-hidden": true } as const;

const FEATURES = [
  {
    title: "Invite your crew",
    body: "Share a link and everyone can see and shape the plan.",
    icon: (
      <svg {...icon}>
        <path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2" />
        <circle cx="9" cy="7" r="4" />
        <path d="M22 21v-2a4 4 0 0 0-3-3.9M16 3.1a4 4 0 0 1 0 7.8" />
      </svg>
    ),
  },
  {
    title: "Vote on stops",
    body: "Settle the dinner debate with a tap instead of forty messages.",
    icon: (
      <svg {...icon}>
        <path d="M9 11l3 3L22 4" />
        <path d="M21 12v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11" />
      </svg>
    ),
  },
  {
    title: "Shared photo album",
    body: "Everyone's shots from the trip land in one place.",
    icon: (
      <svg {...icon}>
        <rect x="3" y="3" width="18" height="18" rx="2" />
        <circle cx="8.5" cy="8.5" r="1.5" />
        <path d="M21 15l-5-5L5 21" />
      </svg>
    ),
  },
];

const STOPS = [
  { n: 1, title: "Miradouro das Portas do Sol", when: "9:00 am · 45 min", kind: "Viewpoint", suggested: false },
  { n: 2, title: "Time Out Market", when: "12:30 pm · 90 min", kind: "Lunch", suggested: false },
  { n: 3, title: "LX Factory", when: "3:00 pm · 2 hr", kind: "Suggested", suggested: true },
];

export default function GroupTrips() {
  return (
    <section className="lp-section lp-groups" id="groups" aria-labelledby="lp-groups-title">
      <div className="wp-container lp-features">
        <div className="lp-feature-copy">
          <span className="wp-eyebrow">Plan together</span>
          <h2 className="lp-title" id="lp-groups-title">
            Group trips without the <span className="wp-emphasis">group chat chaos</span>
          </h2>
          <div className="lp-feature-list">
            {FEATURES.map((f) => (
              <div className="lp-feature" key={f.title}>
                <span className="lp-feature-icon">{f.icon}</span>
                <div>
                  <h3 className="wp-h4">{f.title}</h3>
                  <p className="wp-body-sm lp-muted">{f.body}</p>
                </div>
              </div>
            ))}
          </div>
        </div>

        <div className="wp-panel lp-itin" aria-label="Example itinerary">
          <div className="lp-itin-head">
            <div>
              <span className="wp-label">Day 2</span>
              <h3 className="wp-h3 lp-itin-title">Alfama and the river</h3>
            </div>
            <span className="wp-badge lp-itin-badge">3 stops</span>
          </div>
          <div className="lp-itin-days">
            {STOPS.map((s) => (
              <div className="wp-stop lp-stop" key={s.n}>
                <span className={`wp-marker${s.suggested ? " wp-marker--suggested" : ""}`}>{s.n}</span>
                <div>
                  <div className="lp-stop-title">{s.title}</div>
                  <div className="wp-meta">{s.when}</div>
                </div>
                <span className={s.suggested ? "wp-meta lp-accent" : "wp-meta"}>{s.kind}</span>
              </div>
            ))}
          </div>
          <div className="wp-chat">
            <div className="wp-bubble wp-bubble--user">Swap lunch for something cheaper</div>
            <div className="wp-bubble">Done. Swapped in a cheaper spot 6 minutes closer to your next stop.</div>
          </div>
        </div>
      </div>
    </section>
  );
}
