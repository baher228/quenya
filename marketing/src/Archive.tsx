import { useRef, useState } from "react";
import { looks } from "./looks";
import { WaitlistForm } from "./WaitlistForm";
import "./Archive.css";

const categories = ["Everything", "Outerwear", "Tops", "Trousers", "Footwear"];
const entries = looks.flatMap((look, i) => look.layers.flatMap((_, offset) => {
  const layer = (offset + i) % 4;
  return look.layers[layer].map(item => ({ look, layer, item }));
}));
const catalogue = [...entries.filter((_, i) => i % 2 === 0), ...entries.filter((_, i) => i % 2)]
  .filter(({ item }, i, list) => list.findIndex(x => x.item.src === item.src) === i)
  .map((entry, i) => ({ ...entry, number: String(i + 1).padStart(2, "0") }));
const money = new Intl.NumberFormat("en-GB", { style: "currency", currency: "GBP", minimumFractionDigits: 0 });

export function Archive() {
  const [group, setGroup] = useState(0);
  const [sort, setSort] = useState("index");
  const [selection, setSelection] = useState(catalogue[0]);
  const [variant, setVariant] = useState(0);
  const drawer = useRef<HTMLDialogElement>(null);
  const visible = catalogue.filter(entry => !group || entry.layer === group - 1);
  if (sort === "price") visible.sort((a, b) => a.item.price - b.item.price);
  if (sort === "maker") visible.sort((a, b) => a.item.brand.localeCompare(b.item.brand));

  function open(entry: typeof selection) {
    setSelection(entry);
    setVariant(0);
    drawer.current?.showModal();
    if (drawer.current) drawer.current.scrollTop = 0;
  }

  const outfit = selection.look.layers.map((choices, layer) =>
    layer === selection.layer ? selection.item : choices[variant]);
  const total = outfit.reduce((sum, item) => sum + item.price, 0);

  return (
    <div className="archive" id="archive-top">
      <header className="arc-head">
        <a className="arc-logo" href="#archive-top">Quenya</a>
        <span>Clothing index &nbsp; / &nbsp; Vol. 01</span>
        <a href="#archive-list">Join the waitlist ↘</a>
      </header>
      <main>
        <div className="arc-title">
          <h1>Start with <em>one.</em></h1>
          <p>Pick any piece to see how we’d wear it. Quenya builds outfits around your favourites from UK shops and Vinted.</p>
        </div>
        <div className="arc-tools">
          <div role="group" aria-label="Filter pieces" className="arc-tabs">
            {categories.map((name, i) => (
              <button key={name} aria-pressed={group === i} onClick={() => setGroup(i)}>{name}</button>
            ))}
          </div>
          <div className="arc-order">
            <span aria-live="polite">{visible.length} pieces</span>
            <select value={sort} aria-label="Sort pieces" onChange={e => setSort(e.target.value)}>
              <option value="index">Index order</option>
              <option value="price">Price ↑</option>
              <option value="maker">Brand A–Z</option>
            </select>
            <button onClick={() => open(visible[Math.floor(Math.random() * visible.length)])}>Surprise me ↗</button>
          </div>
        </div>
        <div className="arc-grid">
          {visible.map(entry => (
            <button className="arc-card" key={entry.item.src} onClick={() => open(entry)} aria-haspopup="dialog">
              <span className="arc-id">Nº {entry.number}</span>
              <img src={entry.item.src} alt="" loading="lazy" />
              <span className="arc-name">{entry.item.title}</span>
              <span className="arc-meta">{entry.item.brand} <span>{money.format(entry.item.price)}</span></span>
            </button>
          ))}
        </div>
        <dialog className="arc-drawer" ref={drawer} aria-labelledby="arc-look">
          <div className="arc-head">
            <span>Sample outfit &nbsp; / &nbsp; Nº {selection.number}</span>
            <button onClick={() => drawer.current?.close()}>Close ×</button>
          </div>
          <h2 id="arc-look">{selection.look.name}</h2>
          <div className="arc-set" aria-live="polite">
            {outfit.map((piece, i) => (
              <figure key={piece.src}>
                <img src={piece.src} alt={piece.brand} />
                <figcaption>{i === selection.layer && <strong>Kept · </strong>}{piece.title} {money.format(piece.price)}</figcaption>
              </figure>
            ))}
          </div>
          <div className="arc-head">
            <span aria-live="polite">Total {money.format(total)}</span>
            <button onClick={() => setVariant(1 - variant)}>Swap the other three ↻</button>
          </div>
          <a className="arc-cta" href="#archive-list" onClick={() => drawer.current?.close()}>Join the waitlist ↓</a>
        </dialog>
        <section className="arc-sign" id="archive-list" aria-labelledby="arc-sign-title">
          <div>
            <h2 id="arc-sign-title">What would<br /> <em>you keep?</em></h2>
            <p>In Quenya, describe your style, set a budget and swipe through finds. Leave your email for a testing invitation when a place opens up.</p>
          </div>
          <WaitlistForm />
        </section>
      </main>
      <footer className="arc-head"><span>Quenya &nbsp; / &nbsp; End of index</span><a href="/privacy">Privacy</a><a href="#archive-top">Back to top ↑</a></footer>
    </div>
  );
}
