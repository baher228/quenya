import { useState } from "react";
import { looks } from "./looks";
import "./PosterHero.css";

export function PosterHero({ onKeep }: { onKeep: (index: number, shoeIndex?: number) => void }) {
  const index = 2;
  const look = looks[index];
  const [shoeIndex, setShoeIndex] = useState(0);
  const shoes = look.layers[3];
  const shoe = shoes[shoeIndex];

  return (
    <section className="poster" aria-labelledby="hero-title">
      <div className="poster-sheet">
        <div className="poster-heading">
          <p className="poster-kicker">Quenya selects <span>{look.name} / {look.style}</span></p>
          <h1 id="hero-title">Make it <span>yours.</span></h1>
        </div>
        <div className="poster-copy">
          <p>Find new and second-hand clothes from UK shops and Vinted. Build an outfit around the pieces you keep.</p>
          <button type="button" onClick={() => onKeep(index, shoeIndex)}>
            Edit this look <span aria-hidden="true">↘</span>
          </button>
        </div>
        <figure className="poster-art">
          <div className="poster-cutouts">
            {look.layers.map((options, slot) => {
              const item = slot === 3 ? shoe : options[0];
              return <img key={item.src} src={item.src} alt={item.brand + " " + item.title} />;
            })}
          </div>
          <figcaption>
            <span aria-live="polite" aria-atomic="true">{shoe.brand} {shoe.title} · £{shoe.price}</span>
            <button type="button" onClick={() => setShoeIndex(current => (current + 1) % shoes.length)}>
              Swap shoes <span aria-hidden="true">↔</span>
            </button>
          </figcaption>
        </figure>
      </div>
    </section>
  );
}
