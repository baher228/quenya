import { useState } from "react";
import { looks } from "./looks";
import "./PrintHero.css";

const pounds = new Intl.NumberFormat("en-GB", { style: "currency", currency: "GBP", minimumFractionDigits: 0 });

export function PrintHero({ onKeep }: { onKeep: (index: number) => void }) {
  const [index, setIndex] = useState(0);
  const [revealed, setRevealed] = useState(false);
  const pieces = looks[index].layers.map(layer => layer[0]);
  const first = pieces[0];
  const total = pieces.reduce((sum, item) => sum + item.price, 0);

  function browse(delta: number) {
    setIndex(current => (current + delta + looks.length) % looks.length);
    setRevealed(false);
  }

  return (
    <section className="print-hero" aria-labelledby="hero-title">
      <div className="print-intro">
        <h1 id="hero-title">Keep one piece.<br /><em>See the outfit.</em></h1>
        <p>Quenya pairs the clothes you like with new and second-hand finds from UK shops and Vinted.</p>
      </div>
      <div className="print-paper">
        <div className="print-plate">
          <div className="print-number" aria-hidden="true">
            <span>Fig. {String(index + 1).padStart(2, "0")}</span>
            <span>Quenya &nbsp; / &nbsp; {looks[index].style}</span>
          </div>
          <div className={revealed ? "print-art is-developed" : "print-art"} key={index}>
            <img className="print-negative" src={first.src} alt="" />
            {pieces.map((item, i) => (i === 0 || revealed) && (
              <img key={item.src} className={`print-piece print-piece-${i}`} src={item.src}
                alt={`${item.brand} ${item.title}, ${pounds.format(item.price)}`} />
            ))}
          </div>
          <div className="print-caption" aria-live="polite" aria-atomic="true">
            <span>{revealed ? "Sample outfit · 4 pieces" : `${first.brand} · ${first.title}`}</span>
            <span>{pounds.format(revealed ? total : first.price)}</span>
          </div>
        </div>
      </div>
      <div className="print-actions">
        <button type="button" aria-label="Previous piece" onClick={() => browse(-1)}>←</button>
        <button type="button" className="print-keep" onClick={() => revealed ? onKeep(index) : setRevealed(true)}>
          {revealed ? "Edit this outfit ↓" : "Keep this piece"}
        </button>
        <button type="button" aria-label="Next piece" onClick={() => browse(1)}>→</button>
      </div>
    </section>
  );
}
