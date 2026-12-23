import { useEffect, useState } from "react";
import { looks } from "./looks";

type Look = { name: string; pieces: { src: string; title: string; brand: string | null }[] };
const originals = looks.map(look => ({
  name: look.name, pieces: look.layers.map(layer => layer[0]),
}));

export function Lookbook() {
  const [featured, setFeatured] = useState<Look[]>([]);
  const [limit, setLimit] = useState(6);
  useEffect(() => {
    const controller = new AbortController();
    fetch("/api/featured-outfits", { signal: controller.signal, cache: "no-store" })
      .then(response => response.ok ? response.json() : null)
      .then(data => { if (Array.isArray(data?.looks)) setFeatured(data.looks); })
      .catch(() => { /* The six original looks work offline. */ });
    return () => controller.abort();
  }, []);
  const collection = [...featured, ...originals];
  return (
    <section className="lookbook page-width" id="outfits" aria-labelledby="outfit-title">
      <header><h2 id="outfit-title">The outfit edit</h2><a href="#hero-title">Back to swiping ↑</a></header>
      <div className="lookbook-grid">
        {collection.slice(0, limit).map((look, i) => (
          <article key={look.name + i}>
            <div className="lookbook-plate" data-count={look.pieces.length}>
              {look.pieces.map(piece => (
                <img key={piece.src} src={piece.src} alt={piece.title} loading="lazy" referrerPolicy="no-referrer" />
              ))}
            </div>
            <details>
              <summary><small>{String(i+1).padStart(2, "0")}</small>{look.name}</summary>
              {look.pieces.map(piece => <p key={piece.src}>{piece.title} <em>{piece.brand}</em></p>)}
            </details>
          </article>
        ))}
      </div>
      {limit < collection.length && <button className="button button-secondary" onClick={() => setLimit(limit+6)}>More outfits</button>}
    </section>
  );
}
