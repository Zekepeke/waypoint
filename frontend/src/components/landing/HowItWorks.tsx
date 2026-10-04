const STEPS = [
  { title: "Describe", body: "Destination, length, budget, and style. Or a multi-stop road trip with your own start and end." },
  { title: "Generate", body: "A deterministic recommender picks real, well-reviewed places and lays them out day by day on a map." },
  { title: "Edit and go", body: "Swap suggestions or ask the assistant in plain language. Then start the trip." },
];

export default function HowItWorks() {
  return (
    <section className="lp-band wp-section" id="how">
      <div className="wp-container">
        <div className="wp-section-header">
          <div className="lp-head-stack">
            <span className="wp-eyebrow">How it works</span>
            <h2 className="wp-h2">
              From a sentence to a <span className="wp-emphasis">real itinerary</span>
            </h2>
          </div>
        </div>
        <div className="lp-steps">
          {STEPS.map((s, i) => (
            <div className="lp-step" key={s.title}>
              <span className="wp-marker lp-step-marker">{i + 1}</span>
              <h3 className="wp-h3">{s.title}</h3>
              <p className="wp-body lp-muted">{s.body}</p>
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}
