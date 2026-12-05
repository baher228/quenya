import { memo, useCallback, useEffect, useRef, useState } from "react";
import { api, gbp, img } from "./api";
import { ItemImage } from "./ItemImage";
import { get as getCache, set as setCache } from "./cache";
import {
  DECK_PAGE_SIZE, DECK_PREFETCH_AHEAD, EMPTY_REFILL_COOLDOWN_MS,
  appendUnique, deckExclusions, pushRecent, shouldRefill,
} from "./deckBuffer";
import { prefetchImages } from "./imagePrefetch";
import { ErrorBox, Loading, Provenance, pretty, uniqueTasteEntries } from "./ui";
import type { Item, TasteProfile } from "./types";

const CACHE_MAX_AGE_MS = 10 * 60 * 1000;

export function DeckScreen({ profile, version, board, userId, boardId, swipesSinceUpdate, updating, onChange, onSignal, onDone, onOpenItem }: {
  profile: TasteProfile | null;
  version: number | null;
  board: string;
  userId: string;
  boardId: string;
  swipesSinceUpdate: number;
  updating: boolean;
  onChange: () => void;
  onSignal: (updateDue: boolean, boardId: string, swipesSinceUpdate: number) => void;
  onDone: (boardId: string) => void;
  onOpenItem: (it: Item) => void;
}) {
  const cached = useRef(getCache<Item[]>(userId, boardId, "deck")).current;
  const cachedItems = Array.isArray(cached?.data) ? cached.data : [];
  const [items, setItems] = useState<Item[]>(cachedItems);
  const [loading, setLoading] = useState(!cached);
  const [hasLoaded, setHasLoaded] = useState(!!cached);
  const [error, setError] = useState<unknown>(null);
  const [seen, setSeen] = useState(0);
  const [kick, setKick] = useState<{ dir: number; at: number } | null>(null);
  const [nudge, setNudge] = useState(() => !sessionStorage.getItem("q-nudged"));
  const initialized = useRef(false);
  const mounted = useRef(true);
  const decidedIds = useRef(new Set<string>());
  const recentSwipes = useRef<string[]>([]);
  const itemsRef = useRef(items);
  itemsRef.current = items;
  // One deck request at a time; a manual load joins the background refill instead of racing it.
  const inFlight = useRef<Promise<void> | null>(null);
  const emptyUntil = useRef(0);

  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; };
  }, []);

  const fetchMore = useCallback(() => {
    if (inFlight.current) return inFlight.current;
    const request = (async () => {
      try {
        const incoming = await api.deck(
          DECK_PAGE_SIZE,
          boardId,
          deckExclusions(itemsRef.current, recentSwipes.current),
        );
        if (!mounted.current) return;
        const known = new Set([...itemsRef.current.map(item => item.id), ...decidedIds.current]);
        const fresh = incoming.some(item => !known.has(item.id));
        emptyUntil.current = fresh ? 0 : Date.now() + EMPTY_REFILL_COOLDOWN_MS;
        setItems(current => appendUnique(current, incoming, decidedIds.current));
        setHasLoaded(true);
      } finally {
        inFlight.current = null;
      }
    })();
    inFlight.current = request;
    return request;
  }, [boardId]);

  const load = useCallback(async () => {
    const showLoading = itemsRef.current.length === 0;
    if (showLoading) setLoading(true);
    setError(null);
    emptyUntil.current = 0;
    try {
      await fetchMore();
    } catch (e) {
      if (showLoading && mounted.current) setError(e);
    } finally {
      if (showLoading && mounted.current) setLoading(false);
    }
  }, [fetchMore]);

  useEffect(() => {
    if (initialized.current) return;
    initialized.current = true;
    if (!cached) {
      void load();
    } else if (Date.now() - cached.savedAt > CACHE_MAX_AGE_MS) {
      void fetchMore().catch(() => undefined);
    }
  }, [cached, fetchMore, load]);

  // Keep a buffer: top up in the background long before the deck runs dry.
  useEffect(() => {
    if (!shouldRefill({
      remaining: items.length,
      inFlight: inFlight.current !== null,
      hasLoaded,
      blocked: loading,
      emptyUntil: emptyUntil.current,
      now: Date.now(),
    })) return;
    void fetchMore().catch(() => undefined);
  }, [items.length, hasLoaded, loading, fetchMore]);

  // Fetch and decode the next few photos so each card is painted the moment it reaches the top.
  const upcoming = items.slice(0, DECK_PREFETCH_AHEAD).map(img).join("\n");
  useEffect(() => {
    prefetchImages(upcoming ? upcoming.split("\n") : []);
  }, [upcoming]);

  useEffect(() => {
    if (hasLoaded) setCache(userId, boardId, "deck", items);
  }, [boardId, hasLoaded, items, userId]);

  // The parent passes fresh callbacks on every render. Reading them through a ref keeps
  // `decide` and `openItem` stable, so the memoised cards behind the top one don't re-render.
  const callbacks = useRef({ onSignal, onOpenItem });
  callbacks.current = { onSignal, onOpenItem };

  const decide = useCallback((liked: boolean) => {
    const top = itemsRef.current[0];
    if (!top) return;
    setKick(null);
    decidedIds.current.add(top.id);
    recentSwipes.current = pushRecent(recentSwipes.current, top.id);
    // The cache effect above persists the deck after this state change.
    setItems(current => (current[0]?.id === top.id ? current.slice(1) : current.filter(item => item.id !== top.id)));
    setSeen(n => n + 1);
    setError(null);
    const requestBoardId = boardId;
    api.swipe(top.id, liked, requestBoardId)
      .then(r => callbacks.current.onSignal(r.update_due, requestBoardId, r.swipes_since_update))
      .catch(err => {
        decidedIds.current.delete(top.id);
        setItems(current => (current.some(item => item.id === top.id) ? current : [top, ...current]));
        setSeen(n => Math.max(0, n - 1));
        setError(err);
      });
  }, [boardId]);

  const openItem = useCallback((item: Item) => callbacks.current.onOpenItem(item), []);

  const endNudge = useCallback(() => {
    setNudge(current => {
      if (current) sessionStorage.setItem("q-nudged", "1");
      return false;
    });
  }, []);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "ArrowRight" || e.key === "ArrowLeft") {
        if (!items.length) return;
        endNudge();
        setKick({ dir: e.key === "ArrowRight" ? 1 : -1, at: Date.now() });
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [items.length, endNudge]);

  const likes = profile ? uniqueTasteEntries(
    Object.entries(profile.likes).sort((a, b) => b[1] - a[1]),
    5,
  ) : [];
  const avoids = profile ? uniqueTasteEntries(
    Object.entries(profile.avoids)
      .map(([key, value]) => [key, -value] as [string, number])
      .sort((a, b) => a[1] - b[1]),
    3,
  ) : [];

  return (
    <section className="screen swipe">
      <div className="swipe-main">
      <div className="deck-head">
        <button className="deck-ctx" onClick={onChange}><span>{board}</span>{version ? <em>v{version}</em> : null}<i>Change</i></button>
        <span className="deck-count">
          <TasteDots filled={swipesSinceUpdate} updating={updating} />
          <span>{seen}</span>
        </span>
      </div>

      <div className="deck">
        {loading && <Loading>Picking pieces for you</Loading>}
        {!loading && !!error && <ErrorBox error={error} onRetry={load} />}
        {!loading && !error && items.length === 0 && (
          <div className="deck-done">
            {seen > 0 || swipesSinceUpdate > 0 ? (
              <>
                <p className="h3">Enough to go on.</p>
                <p className="muted">Your swipes are in. Build outfits from them, or keep calibrating.</p>
                <button className="btn primary" onClick={() => onDone(boardId)}>Build outfits</button>
                <button className="btn ghost" onClick={load}>More cards</button>
              </>
            ) : (
              <>
                <p className="h3">Still fetching pieces.</p>
                <p className="muted">Nothing matched yet. Broaden the brief, or try again in a moment while we pull listings.</p>
                <button className="btn primary" onClick={load}>Try again</button>
                <button className="btn ghost" onClick={onChange}>Edit brief</button>
              </>
            )}
          </div>
        )}
        {!loading && items.slice(0, 3).reverse().map((it, i, arr) => (
          <Card key={it.id} item={it} depth={arr.length - 1 - i} onDecide={decide} onOpen={openItem}
            kick={arr.length - 1 - i === 0 ? kick : null}
            nudge={nudge && arr.length - 1 - i === 0} onTouch={endNudge} />
        ))}
      </div>

      {items.length > 0 && !loading && (
        <div className="swipe-hint" aria-hidden="true">
          <span className="h-pass">← Pass</span><span className="h-keep">Keep →</span>
        </div>
      )}
      </div>

      <div className="learned-wrap">
        <span className="lbl">Learned so far {version ? <em>taste v{version}</em> : null}</span>
        <div className="learned">
          {likes.length + avoids.length === 0 && <span className="muted small">Every swipe is a label. Your taste updates every 10 swipes.</span>}
          {likes.map(([k]) => <span key={"l" + k} className="sig pos">+ {pretty(k)}</span>)}
          {avoids.map(([k]) => <span key={"a" + k} className="sig neg">− {pretty(k)}</span>)}
        </div>
      </div>
    </section>
  );
}

function TasteDots({ filled, updating }: { filled: number; updating: boolean }) {
  const progress = Math.max(0, Math.min(10, filled));
  return (
    <span
      className={`taste-dots${updating ? " updating" : ""}`}
      role="img"
      aria-label={`${progress} of 10 swipes until your next taste update`}
    >
      {Array.from({ length: 10 }, (_, index) => (
        <span key={index} aria-hidden="true" className={index < progress ? "filled" : ""} />
      ))}
    </span>
  );
}

// Memoised: a background refill or a taste update re-renders the deck, not the cards.
const Card = memo(function Card({ item, depth, onDecide, onOpen, kick, nudge, onTouch }: {
  item: Item; depth: number; onDecide: (liked: boolean) => void; onOpen: (item: Item) => void;
  kick: { dir: number; at: number } | null; nudge: boolean; onTouch: () => void;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const drag = useRef({ x0: 0, dx: 0, on: false, moved: false });

  const lean = (el: HTMLElement, dx: number) => {
    const l = Math.max(0, Math.min(1, dx / 90)), p = Math.max(0, Math.min(1, -dx / 90));
    el.style.setProperty("--l", String(l)); el.style.setProperty("--p", String(p));
    const s = el.closest<HTMLElement>(".screen");
    s?.style.setProperty("--l", String(l)); s?.style.setProperty("--p", String(p));
  };

  useEffect(() => {
    const el = ref.current;
    if (!kick || !el) return;
    lean(el, kick.dir * 90);
    fling(kick.dir);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [kick]);

  const reset = () => {
    const el = ref.current; if (!el) return;
    el.style.transition = "transform .25s"; el.style.transform = "";
    lean(el, 0);
  };
  const fling = (dir: number) => {
    const el = ref.current; if (!el) return;
    el.style.transition = "transform .3s cubic-bezier(.2,.7,.2,1), opacity .3s";
    el.style.transform = `translateX(${dir * 140}%) rotate(${dir * 12}deg)`;
    el.style.opacity = "0";
    window.setTimeout(() => {
      const s = el.closest<HTMLElement>(".screen");
      s?.style.setProperty("--l", "0"); s?.style.setProperty("--p", "0");
      onDecide(dir > 0);
    }, 220);
  };

  const t = item.tags;
  return (
    <div
      ref={ref}
      className={"card" + (nudge ? " nudge" : "")}
      onAnimationEnd={nudge ? onTouch : undefined}
      data-depth={depth}
      onPointerDown={depth === 0 ? e => {
        onTouch();
        drag.current = { x0: e.clientX, dx: 0, on: true, moved: false };
        e.currentTarget.setPointerCapture(e.pointerId);
        e.currentTarget.style.transition = "none";
      } : undefined}
      onPointerMove={depth === 0 ? e => {
        const d = drag.current; if (!d.on) return;
        d.dx = e.clientX - d.x0; if (Math.abs(d.dx) > 6) d.moved = true;
        const el = e.currentTarget;
        el.style.transform = `translateX(${d.dx}px) rotate(${d.dx / 22}deg)`;
        lean(el, d.dx);
      } : undefined}
      onPointerUp={depth === 0 ? () => {
        const d = drag.current; if (!d.on) return; d.on = false;
        if (Math.abs(d.dx) > 90) fling(Math.sign(d.dx));
        else { reset(); if (!d.moved) onOpen(item); }
      } : undefined}
    >
      <div className="ph">
        <ItemImage item={item} alt={item.title} draggable={false} loading="eager" priority={depth === 0 ? "high" : "low"} />
        <span className="stamp like">Keep</span><span className="stamp pass">Pass</span>
      </div>
      <div className="meta">
        <div className="row1"><span className="brand">{item.brand || "Unbranded"}</span><span className="price">{gbp(item.price_gbp)}</span></div>
        <div className="name">{item.title}</div>
        <div className="row3"><Provenance source={item.source} condition={t?.condition ?? item.condition} />{item.size ? ` · size ${item.size}` : ""}</div>
        {t && <div className="tags">{[t.category, ...t.aesthetics.slice(0, 2), t.era !== "unknown" ? t.era : null].filter(Boolean).map(x => <span key={x} className="tag">{x}</span>)}</div>}
      </div>
    </div>
  );
});
