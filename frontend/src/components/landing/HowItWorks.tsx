const STEPS = [
  { title: "Describe", body: "Destination, length, budget, and style. Or a multi-stop road trip with your own start and end." },
  { title: "Generate", body: "A deterministic recommender picks real, well-reviewed places and lays them out day by day on a map." },
  { title: "Edit and go", body: "Swap suggestions or ask the assistant in plain language. Then start the trip." },
];

export default function HowItWorks() {
  return (
    <section className="lp-section lp-how" id="how" aria-labelledby="lp-how-title">
      <div className="wp-container">
        <div className="lp-head-stack lp-how-head">
          <span className="wp-eyebrow">How it works</span>
          <h2 className="lp-title" id="lp-how-title">
            From a sentence to a <span className="wp-emphasis">real itinerary</span>
          </h2>
        </div>
        <ol className="lp-steps">
          {STEPS.map((s, i) => (
            <li className="lp-step" key={s.title}>
              <span className="lp-step-num" aria-hidden="true">
                {String(i + 1).padStart(2, "0")}
              </span>
              <h3 className="wp-h3">{s.title}</h3>
              <p className="wp-body lp-muted">{s.body}</p>
            </li>
          ))}
        </ol>
      </div>
    </section>
  );
}
