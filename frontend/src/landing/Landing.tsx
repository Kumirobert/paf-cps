import "@fontsource/barlow/400.css";
import "@fontsource/barlow/500.css";
import "@fontsource/barlow-semi-condensed/500.css";
import "@fontsource/barlow-semi-condensed/600.css";
import "./landing.css";
import TrendRecorder from "./TrendRecorder";

const SEQUENCE = [
  {
    t: "04:55",
    title: "Access attempts start",
    body: "The battery's control interface logs unauthorized API attempts, then a burst of commands. On their own these would be a medium-severity cyber warning.",
  },
  {
    t: "05:10",
    title: "A command forces charging to 130 % of rating",
    body: "Power and ramp limits break while the access activity is still under way. PAF-CPS raises one critical cyber-physical alert, explains which limits broke and by how much, and opens a case.",
  },
  {
    t: "05:10",
    title: "Four responses are tested in the battery model",
    body: "Blocking the remote session alone leaves the forced charge in place and fails. Rapid discharge exceeds the rating and fails. Reverting to schedule and local safe mode both bring the rack back inside its limits.",
  },
  {
    t: "05:21",
    title: "Rack temperature passes 45 °C",
    body: "The model's earlier result explains why: the forced charge is still pushing a nearly full battery.",
  },
  {
    t: "05:36",
    title: "Site staff switch the rack to local safe mode",
    body: "A shift supervisor approved that option as the recommendation. Site staff carried it out under their own procedure, and the analyst recorded who did it and when.",
  },
  {
    t: "07:06",
    title: "Follow-up readings confirm recovery",
    body: "Ninety minutes of readings after the action stay inside every limit. The case closes, and its evidence package keeps the readings, the rule trace, the simulations and every decision, each with a hash.",
  },
];

export default function Landing({ signedIn = false }: { signedIn?: boolean }) {
  return (
    <div className="lp">
      <div className="lp-band">
        <header className="lp-top">
        <a className="lp-mark" href="#/welcome" aria-label="PAF-CPS home">
          <svg viewBox="0 0 28 28" aria-hidden="true">
            <path d="M2 20 H9 L12 8 L16 22 L19 14 H26" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinejoin="round" strokeLinecap="round" />
          </svg>
          PAF-CPS
        </a>
        <a className="lp-signin" href={signedIn ? "#/" : "#/login"}>{signedIn ? "Open the workspace" : "Sign in"}</a>
      </header>

        <section className="lp-hero">
          <h1>See the moment a cyber event becomes a physical one.</h1>
          <p className="lp-lede">
            PAF-CPS checks battery storage readings against engineering safety limits, ties each breach to the access and
            command activity around it, tests possible responses in a battery model, and keeps a verifiable record of what
            people decided and did.
          </p>
          <div className="lp-actions">
            <a className="lp-btn" href={signedIn ? "#/" : "#/login"}>{signedIn ? "Open the workspace" : "Sign in to the workspace"}</a>
            <a className="lp-link" href="#sequence">Follow the incident below</a>
          </div>
        </section>

        <figure className="lp-figure">
          <div className="lp-scroll">
            <TrendRecorder />
          </div>
          <figcaption>
            Replay of the demo's Gulf Coast incident on battery BESS-G2, from synthetic data. Shaded: the safety envelope. Gold: time above the rack limit.
          </figcaption>
        </figure>
      </div>

      <main id="main">
        <section id="sequence" className="lp-sequence" aria-labelledby="seq-h">
          <h2 id="seq-h">What happened, and what PAF-CPS did</h2>
          <ol>
            {SEQUENCE.map((s, i) => (
              <li key={i}>
                <time>{s.t}</time>
                <div>
                  <h3>{s.title}</h3>
                  <p>{s.body}</p>
                </div>
              </li>
            ))}
          </ol>
        </section>

        <section className="lp-bounds" aria-label="What PAF-CPS does and does not do">
          <div>
            <h2>It does</h2>
            <ul>
              <li>Flag a reading when it breaks an approved safety rule, and say which rule and by how much.</li>
              <li>Keep a missing reading a data-quality issue instead of guessing what it would have shown.</li>
              <li>Test every candidate response in a battery model before anyone acts.</li>
              <li>Record decisions, actions and verification in a log that shows any later edit.</li>
              <li>Improve its model across operators without pooling their raw readings.</li>
            </ul>
          </div>
          <div>
            <h2>It does not</h2>
            <ul>
              <li>Send any command to equipment. People act under their site's procedures.</li>
              <li>Let anyone approve a response the model marks unsafe.</li>
              <li>Treat activity that coincides with a breach as proof that it caused it.</li>
              <li>Use real operator data. This prototype runs on synthetic readings only.</li>
            </ul>
          </div>
        </section>
      </main>

      <footer className="lp-foot">
        <p>PAF-CPS prototype, version 1.0 release candidate. Product owner: Robert Kumi Adu-Gyamfi.</p>
        <a href="https://github.com/Kumirobert/paf-cps">Source code on GitHub</a>
      </footer>
    </div>
  );
}
