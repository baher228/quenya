import { useEffect, useState } from "react";
import { api, errText, type LikedLook } from "./api";

export default function LikedOutfits() {
  const [rows, setRows] = useState<LikedLook[]>([]);
  const [more, setMore] = useState(false);
  const [offset, setOffset] = useState(0);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  async function load(start: number) {
    setBusy(true);
    setError("");
    try {
      const data = await api.likedOutfits(start);
      setOffset(start);
      setRows(data.looks);
      setMore(data.more);
    } catch (e) { setError(errText(e)); }
    finally { setBusy(false); }
  }
  useEffect(() => { void load(0); }, []);

  async function decide(look: LikedLook, name: string | null) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await api.featureLook(look, name);
      setRows(current => current.map(row => row.id === look.id ? {...row, name} : row));
      setNotice(name ? "Featured on the landing page." : "Removed from the landing page.");
    } catch (e) { setError(errText(e)); }
    finally { setBusy(false); }
  }

  return <section>
    <header className="order-intro">
      <div><h2>Liked outfits</h2><p>Looks testers saved with “Love it”. Only the pieces and your title appear on the website.</p></div>
      <button className="btn ghost" disabled={busy} onClick={() => void load(offset)}>Refresh</button>
    </header>
    <p role="status">{busy ? "Updating…" : notice}</p>
    {error && <p role="alert" className="admin-error">{error}</p>}
    {!busy && !error && !rows.length && <p>No saved looks here yet.</p>}
    <div className="review-grid">
      {rows.map(look => <form key={look.id} onSubmit={event => {
        event.preventDefault();
        const title = String(new FormData(event.currentTarget).get("title") ?? "").trim();
        if (look.name || title) void decide(look, look.name ? null : title);
      }}>
        <div>{look.pieces.map((item,i) => <figure key={i}>
          <img src={item.src} alt="" referrerPolicy="no-referrer" loading="lazy" />
          <figcaption>{item.brand} {item.title}</figcaption>
        </figure>)}</div>
        {look.name ? <h3>{look.name}</h3> : look.pieces.length ?
          <label>Public outfit title<input name="title" required pattern=".*\S.*" maxLength={64} /></label>
          : <p>Missing product photos</p>}
        <button disabled={busy || (!look.name && !look.pieces.length)} className="btn primary">
          {look.name ? "Remove from website" : "Feature on website"}
        </button>
      </form>)}
    </div>
    {offset > 0 && <button className="btn ghost" disabled={busy} onClick={() => void load(offset-20)}>Previous</button>}
    {more && <button className="btn ghost" disabled={busy} onClick={() => void load(offset+20)}>Next</button>}
  </section>;
}
