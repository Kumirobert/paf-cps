import "@fontsource/barlow/400.css";
import "@fontsource/barlow/500.css";
import "@fontsource/barlow-semi-condensed/500.css";
import "@fontsource/barlow-semi-condensed/600.css";
import "./landing.css";
import TrendRecorder from "./TrendRecorder";
import ResponseChart from "./ResponseChart";
import DetectionUnits from "./DetectionUnits";
import FederationSlopes from "./FederationSlopes";
import validation from "./validation_summary.json";
import operator from "./img/operator.webp";
import operatorSmall from "./img/operator-640.webp";

const ROLES = [
  { role: "Analyst", does: "Sees one alert that already says which limit broke, by how much, and what access activity surrounded it." },
  { role: "Engineer", does: "Writes the safety rules the system checks against, each tied to an engineering reference." },
  { role: "Approver", does: "Chooses a response only from the ones the battery model marked stable, and signs the record." },
];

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
        <section className="lp-reads" aria-labelledby="reads-h">
          <h2 id="reads-h">What the battery feels and what the network sees, read together.</h2>
          <dl className="lp-reads-list">
            <div>
              <dt>Physical readings</dt>
              <dd>Temperature, power and state of charge, checked every minute against approved engineering limits.</dd>
            </div>
            <div>
              <dt>Access and commands</dt>
              <dd>Failed logins, unauthorized API calls and control commands in the window around each breach.</dd>
            </div>
            <div>
              <dt>Candidate responses</dt>
              <dd>Each option run forward in a battery model, so only the ones that stay safe reach the approver.</dd>
            </div>
          </dl>
        </section>

        <section className="lp-people" aria-labelledby="people-h">
          <figure className="lp-photo">
            <img src={operator} srcSet={`${operatorSmall} 640w, ${operator} 1280w`} sizes="(max-width: 900px) 100vw, 50vw"
              width={1280} height={960} loading="lazy" alt="An operations engineer studies a wall of battery temperature charts in a dark control room." />
          </figure>
          <div className="lp-people-text">
            <h2 id="people-h">Built for the person on shift when the alarm goes off.</h2>
            <p>
              A cyber-physical incident lands on several desks at once. PAF-CPS gives each person the part they need,
              and keeps one record that all of them can trust afterwards.
            </p>
            <dl>
              {ROLES.map((r) => (
                <div key={r.role}><dt>{r.role}</dt><dd>{r.does}</dd></div>
              ))}
            </dl>
          </div>
        </section>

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

        <section className="lp-dark" aria-labelledby="resp-h">
          <div className="lp-dark-inner">
            <h2 id="resp-h">Every response is tested before anyone acts.</h2>
            <p className="lp-dark-lede">
              At 05:10 the battery model ran four candidate responses forward thirty minutes from the rack's real state.
              Blocking the attacker alone would have let the forced charge cook the rack. Only the two stable options
              could be offered to the approver.
            </p>
            <div className="lp-scroll"><ResponseChart /></div>
            <p className="lp-note-dark">Battery model output stored with the BESS-G2 case in the demo, from synthetic data. Hover or tap the chart to read each minute.</p>
          </div>
        </section>

        <section className="lp-results" aria-labelledby="det-h">
          <div className="lp-results-head">
            <h2 id="det-h">How detection scored on data it never trained on.</h2>
            <p>{validation.events} labeled events across {validation.assets} batteries and {validation.hours} operating hours of held-out synthetic data. Each square is one event.</p>
          </div>
          <DetectionUnits />
        </section>

        <section className="lp-results alt" aria-labelledby="fed-h">
          <div className="lp-results-head">
            <h2 id="fed-h">{validation.fed.participants} operators improved one model without sharing their readings.</h2>
            <p>One secure federated round, scored on the same held-out benchmark before and after.</p>
          </div>
          <FederationSlopes />
          <p className="lp-status">Internal validation on synthetic data. Not yet independently reproduced, and it says nothing yet about real equipment.</p>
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
