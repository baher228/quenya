import { useState } from "react";
import { looks } from "./looks";
import { WaitlistForm } from "./WaitlistForm";
import "./Basement.css";

function Speaker() {
  return (
    <svg className="bs-speaker" viewBox="0 0 400 560" aria-hidden="true">
      <defs>
        <pattern id="bs-dots" width="5" height="5" patternUnits="userSpaceOnUse">
          <circle cx="2" cy="2" r="1.85" fill="#120f16" />
        </pattern>
        <radialGradient id="bs-cone">
          <stop stopColor="#cec0ff" /><stop offset=".33" stopColor="#110d12" />
          <stop offset=".88" stopColor="#ab7bf5" /><stop offset="1" stopColor="#110d12" />
        </radialGradient>
      </defs>
      <rect x="4" y="4" width="392" height="552" stroke="currentColor" strokeWidth="8" fill="#a26bea" />
      {[105, 363].map((y, i) => (
        <g key={y} transform={`translate(200 ${y}) scale(${i ? 1 : 0.52})`}>
          <circle r="180" stroke="currentColor" strokeWidth="12" fill="url(#bs-cone)" />
          <circle r="155" stroke="currentColor" strokeWidth="8" fill="none" />
          <circle r="63" fill="url(#bs-cone)" stroke="currentColor" strokeWidth="6" />
        </g>
      ))}
      <rect width="400" height="560" fill="url(#bs-dots)" />
    </svg>
  );
}

function Masthead({ text }: { text: string }) {
  return (
    <svg className="bs-type" viewBox="0 0 600 145" aria-hidden="true">
      <text x="0" y="139" fontSize="185" textLength="600" lengthAdjust="spacingAndGlyphs">{text}</text>
    </svg>
  );
}

export function Basement() {
  const tracks = [looks[2], looks[4], looks[3], looks[0], looks[5], looks[1]];
  const [track, setTrack] = useState(0);
  const [mix, setMix] = useState([0, 0, 0, 0]);
  const active = tracks[track];
  const pieces = active.layers.map((layer, i) => layer[mix[i]]);
  function choose(i: number) {
    setTrack(i);
    setMix([0, 0, 0, 0]);
  }

  return (
    <div className="bs" id="basement">
      <nav className="bs-nav" aria-label="Main">
        <a href="#basement" className="bs-brand">Quenya</a>
        <a href="#setlist">Setlist ↓</a>
        <a href="#access">Join the waitlist ↗</a>
      </nav>
      <main>
        <section className="bs-cover" aria-labelledby="hero-title">
          <div className="bs-story">
            <div className="bs-small">Quenya presents <span>UK / VOL. 01</span></div>
            <h1 id="hero-title" aria-label="Basement Set">
              <Masthead text="BASEMENT" />
              <Masthead text="SET" />
            </h1>
            <p>Find clothes from UK shops and Vinted. Keep the pieces you love and let Quenya build the outfit.</p>
            <a href="#setlist" className="bs-go" onClick={() => choose(0)}>Remix this look ↓</a>
          </div>
          <div className="bs-art">
            <Speaker />
            {tracks[0].layers.map(([piece]) => (
              <img key={piece.src} src={piece.src} alt={piece.brand + " " + piece.title} />
            ))}
            <span className="bs-stamp" aria-hidden="true">ALT<br />01/06</span>
          </div>
        </section>
        <section className="bs-list" id="setlist" aria-labelledby="bs-title">
          <div>
            <h2 id="bs-title">Setlist</h2>
            <p>Pick a sample look. Tap any piece to swap it.</p>
            <div className="bs-tracks">
              {tracks.map((item, i) => (
                <button type="button" key={item.name} aria-pressed={track === i} onClick={() => choose(i)}>
                  <span>0{i + 1}</span>{item.name}<span aria-hidden="true">{track === i ? "●" : "↗"}</span>
                </button>
              ))}
            </div>
          </div>
          <div className="bs-player">
            <div className="bs-disc" key={track} aria-hidden="true" />
            <div className="bs-mix" aria-label={active.name} role="group">
              {pieces.map((piece, i) => (
                <button key={i} type="button" aria-label={`Swap ${piece.brand} ${piece.title}, £${piece.price}`}
                  onClick={() => setMix(prev => prev.map((n, j) => i === j ? (n + 1) % active.layers[j].length : n))}>
                  <img key={piece.src} src={piece.src} alt="" />
                  <span>{piece.brand} · £{piece.price} ↻</span>
                </button>
              ))}
            </div>
            <p aria-live="polite" aria-atomic="true">{active.name} <strong>£{pieces.reduce((sum, piece) => sum + piece.price, 0).toLocaleString("en-GB")}</strong></p>
          </div>
        </section>
        <section className="bs-access" id="access" aria-labelledby="bs-invite">
          <div>
            <h2 id="bs-invite">Guest list</h2>
            <p>Want to try your own mix? Join the waitlist for a testing invite.</p>
          </div>
          <WaitlistForm />
        </section>
      </main>
      <footer className="bs-footer">
        <a href="#basement" aria-label="Quenya, back to top"><Masthead text="QUENYA" /></a>
        <div className="bs-small"><a href="/privacy">Privacy</a><a href="#basement">Back to top ↑</a></div>
      </footer>
    </div>
  );
}
