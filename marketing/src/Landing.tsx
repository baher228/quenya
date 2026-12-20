import {
  useEffect,
  useRef,
  useState,
  type KeyboardEvent,
  type PointerEvent as ReactPointerEvent,
} from "react";
import pieceData from "./pieces.json";
import { faq } from "./content";
import { Page } from "./Shell";
import { WaitlistForm } from "./WaitlistForm";

type SetKey = "quiet" | "gorp" | "techno" | "graphic" | "people";
type Piece = {
  src: string;
  w: number;
  h: number;
  brand: string;
  title: string;
  price: number;
  shop: string;
  category: string;
  condition: string;
};
type PieceSet = { brief: string; items: Piece[] };
type SwipeDirection = "keep" | "pass";

const pieceSets = pieceData as Record<SetKey, PieceSet>;
function formatPrice(price: number) {
  return new Intl.NumberFormat("en-GB", {
    style: "currency",
    currency: "GBP",
    minimumFractionDigits: 0,
    maximumFractionDigits: 2,
  }).format(price);
}

function displayBrand(brand: string) {
  return brand.toLowerCase() === "stussy" ? "Stüssy" : brand;
}

function displayTitle(title: string) {
  return title.replace(/^(Men's|Women's)\s+/i, "");
}

function useReducedMotion() {
  const [reducedMotion, setReducedMotion] = useState(false);

  useEffect(() => {
    const media = window.matchMedia("(prefers-reduced-motion: reduce)");
    const update = () => setReducedMotion(media.matches);
    update();
    media.addEventListener("change", update);
    return () => media.removeEventListener("change", update);
  }, []);

  return reducedMotion;
}

function Hero({ onKeep }: { onKeep: (index: number) => void }) {
  const reducedMotion = useReducedMotion();
  const [dealIn, setDealIn] = useState(true);
  const [cardIndex, setCardIndex] = useState(0);
  const [dragDistance, setDragDistance] = useState(0);
  const [dragSide, setDragSide] = useState<SwipeDirection | null>(null);
  const [dragging, setDragging] = useState(false);
  const [springing, setSpringing] = useState(false);
  const [flying, setFlying] = useState<SwipeDirection | null>(null);
  const pointer = useRef<{
    pointerId: number;
    startX: number;
    lastX: number;
    lastAt: number;
    velocity: number;
  } | null>(null);
  const cardRef = useRef<HTMLDivElement>(null);
  const frameRef = useRef<number | null>(null);
  const timerRef = useRef<number | null>(null);
  const flyingRef = useRef(false);
  const deckItems = looks.map(look => look.layers[0][0]);
  const current = deckItems[cardIndex % deckItems.length];

  useEffect(() => {
    if (reducedMotion) {
      setDealIn(false);
      return;
    }
    const dealTimer = window.setTimeout(() => setDealIn(false), 680);
    return () => window.clearTimeout(dealTimer);
  }, [reducedMotion]);

  useEffect(() => () => {
    if (frameRef.current !== null) window.cancelAnimationFrame(frameRef.current);
    frameRef.current = null;
    if (timerRef.current !== null) window.clearTimeout(timerRef.current);
  }, []);

  function setCardTransform(card: HTMLDivElement, x: number) {
    const angle = Math.max(-17, Math.min(17, x / 17));
    card.style.transform = `translate3d(calc(-50% + ${x}px), -50%, 0) rotate(${angle}deg)`;
  }

  function springBack(fromX: number, releaseVelocity: number) {
    const card = cardRef.current;
    if (!card) return;
    setDragDistance(0);
    setDragSide(null);
    if (reducedMotion) {
      card.style.transform = "";
      setSpringing(false);
      return;
    }

    if (frameRef.current !== null) window.cancelAnimationFrame(frameRef.current);
    setSpringing(true);
    let position = fromX;
    let velocity = Math.max(-1700, Math.min(1700, releaseVelocity * 1000));
    let previousTime = performance.now();
    const tick = (time: number) => {
      const delta = Math.min((time - previousTime) / 1000, 0.032);
      previousTime = time;
      const acceleration = -400 * position - 30 * velocity;
      velocity += acceleration * delta;
      position += velocity * delta;
      setCardTransform(card, position);
      if (Math.abs(position) < 0.25 && Math.abs(velocity) < 2) {
        card.style.transform = "";
        frameRef.current = null;
        setSpringing(false);
        return;
      }
      frameRef.current = window.requestAnimationFrame(tick);
    };
    frameRef.current = window.requestAnimationFrame(tick);
  }

  function resolveSwipe(direction: SwipeDirection, card = cardRef.current, releaseVelocity = 0) {
    if (flyingRef.current || !current) return;
    if (frameRef.current !== null) {
      window.cancelAnimationFrame(frameRef.current);
      frameRef.current = null;
    }
    setDealIn(false);
    pointer.current = null;
    setDragging(false);
    setDragDistance(0);
    setDragSide(null);
    function finishSwipe() {
      if (direction === "keep") onKeep(cardIndex);
      else setCardIndex(index => (index + 1) % deckItems.length);
    }

    if (reducedMotion || !card) {
      finishSwipe();
      if (card) card.style.transform = "";
      return;
    }

    flyingRef.current = true;
    setSpringing(false);
    setFlying(direction);
    const speed = Math.min(Math.abs(releaseVelocity), 1.8);
    const duration = Math.max(220, 370 - speed * 82);
    card.style.transition = `transform ${duration}ms cubic-bezier(.23,1,.32,1)`;
    window.requestAnimationFrame(() => {
      const distance = (Math.max(window.innerWidth * 1.2, 560) + speed * 180) * (direction === "keep" ? 1 : -1);
      const angle = (direction === "keep" ? 1 : -1) * (14 + speed * 4);
      card.style.transform = `translate3d(calc(-50% + ${distance}px), -50%, 0) rotate(${angle}deg)`;
    });
    timerRef.current = window.setTimeout(() => {
      card.style.transition = "";
      card.style.transform = "";
      finishSwipe();
      setFlying(null);
      flyingRef.current = false;
      timerRef.current = null;
    }, duration + 20);
  }

  function onPointerDown(event: ReactPointerEvent<HTMLDivElement>) {
    if (flyingRef.current || event.button !== 0) return;
    if (frameRef.current !== null) window.cancelAnimationFrame(frameRef.current);
    frameRef.current = null;
    setSpringing(false);
    setDealIn(false);
    setDragDistance(0);
    pointer.current = {
      pointerId: event.pointerId,
      startX: event.clientX,
      lastX: event.clientX,
      lastAt: event.timeStamp,
      velocity: 0,
    };
    event.currentTarget.setPointerCapture(event.pointerId);
    setDragging(true);
  }

  function onPointerMove(event: ReactPointerEvent<HTMLDivElement>) {
    const start = pointer.current;
    if (!start || start.pointerId !== event.pointerId) return;
    const distance = event.clientX - start.startX;
    const elapsed = Math.max(1, event.timeStamp - start.lastAt);
    start.velocity = (event.clientX - start.lastX) / elapsed;
    start.lastX = event.clientX;
    start.lastAt = event.timeStamp;
    setDragDistance(distance);
    setDragSide(distance > 20 ? "keep" : distance < -20 ? "pass" : null);
    setCardTransform(event.currentTarget, distance);
  }

  function onPointerUp(event: ReactPointerEvent<HTMLDivElement>) {
    const start = pointer.current;
    if (!start || start.pointerId !== event.pointerId) return;
    const distance = event.clientX - start.startX;
    const elapsed = Math.max(1, event.timeStamp - start.lastAt);
    const finalVelocity = (event.clientX - start.lastX) / elapsed;
    const velocity = Math.abs(finalVelocity) > 0.05 ? finalVelocity : start.velocity;
    pointer.current = null;
    setDragging(false);
    if (Math.abs(distance) > 104 || Math.abs(velocity) > 0.62) {
      resolveSwipe(distance >= 0 ? "keep" : "pass", event.currentTarget, velocity);
    } else {
      springBack(distance, velocity);
    }
  }

  function onPointerCancel(event: ReactPointerEvent<HTMLDivElement>) {
    const start = pointer.current;
    if (!start || start.pointerId !== event.pointerId) return;
    const distance = event.clientX - start.startX;
    pointer.current = null;
    setDragging(false);
    springBack(distance, 0);
  }

  function onKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    if (event.key === "ArrowRight") {
      event.preventDefault();
      resolveSwipe("keep");
    } else if (event.key === "ArrowLeft") {
      event.preventDefault();
      resolveSwipe("pass");
    }
  }

  const cardStack = [2, 1, 0].map(layer => ({
    layer,
    item: deckItems[(cardIndex + layer) % deckItems.length],
  }));

  return (
    <section className="hero" aria-labelledby="hero-title">
      <div className="hero-inner page-width">
        <div className="hero-copy">
          <span className="edition">Personal styling for iPhone</span>
          <h1 id="hero-title" tabIndex={-1}>Describe a look.<em>Make it yours.</em></h1>
          <p className="hero-lede">
            Quenya finds new and second-hand clothes across UK shops and Vinted.
            Each swipe helps it learn your taste and build outfits around what you keep.
          </p>
          <a className="button button-primary hero-cta" href="#waitlist">Join the waitlist</a>
        </div>

        <div className="hero-demo">
          <div className={`deck-stage${dealIn ? " is-dealing" : ""}`} role="group" aria-label="Sample pieces. Use the left arrow to pass or the right arrow to see an outfit.">
            {cardStack.map(({ layer, item }) => {
              const isTop = layer === 0;
              const classes = [
                "deck-card",
                `deck-card--${isTop ? "top" : layer === 1 ? "middle" : "back"}`,
                isTop && dragging ? "is-dragging" : "",
                isTop && springing ? "is-springing" : "",
                isTop && flying ? `is-flying is-flying-${flying}` : "",
                isTop && dragSide === "keep" ? "show-keep" : "",
                isTop && dragSide === "pass" ? "show-pass" : "",
              ].filter(Boolean).join(" ");
              return (
                <article
                  key={layer}
                  ref={isTop ? cardRef : undefined}
                  className={classes}
                  role={isTop ? "group" : undefined}
                  aria-label={isTop ? `${displayBrand(item.brand)}, ${displayTitle(item.title)}. Drag right to keep or left to pass.` : undefined}
                  aria-hidden={!isTop}
                  tabIndex={isTop ? 0 : undefined}
                  onPointerDown={isTop ? onPointerDown : undefined}
                  onPointerMove={isTop ? onPointerMove : undefined}
                  onPointerUp={isTop ? onPointerUp : undefined}
                  onPointerCancel={isTop ? onPointerCancel : undefined}
                  onKeyDown={isTop ? onKeyDown : undefined}
                >
                  {isTop && (
                    <>
                      <span
                        className="deck-stamp stamp-keep"
                        style={{
                          opacity: dragSide === "keep" ? Math.min(1, Math.max(0, (dragDistance - 12) / 80)) : 0,
                          transform: `translateY(${6 * (1 - Math.min(1, dragDistance / 92))}px) scale(${0.96 + 0.04 * Math.min(1, dragDistance / 92)}) rotate(${-8 + 8 * Math.min(1, dragDistance / 92)}deg)`,
                        }}
                        aria-hidden="true"
                      >Keep</span>
                      <span
                        className="deck-stamp stamp-pass"
                        style={{
                          opacity: dragSide === "pass" ? Math.min(1, Math.max(0, (-dragDistance - 12) / 80)) : 0,
                          transform: `translateY(${6 * (1 - Math.min(1, -dragDistance / 92))}px) scale(${0.96 + 0.04 * Math.min(1, -dragDistance / 92)}) rotate(${8 - 8 * Math.min(1, -dragDistance / 92)}deg)`,
                        }}
                        aria-hidden="true"
                      >Pass</span>
                    </>
                  )}
                  <img
                    className="deck-photo"
                    src={item.src}
                    alt=""
                    loading="eager"
                    decoding="async"
                    draggable={false}
                  />
                  <div className="deck-caption" aria-live={isTop ? "polite" : undefined}>
                    <span className="deck-brand">{displayBrand(item.brand)}</span>
                    <strong>{displayTitle(item.title)}</strong>
                    <span className="deck-price">{formatPrice(item.price)} <span>Sample piece</span></span>
                  </div>
                </article>
              );
            })}
          </div>

          <div className="deck-actions" role="group" aria-label="Choose what to do with this piece">
            <button className="deck-action action-pass" type="button" onClick={() => resolveSwipe("pass")}>Pass</button>
            <button className="deck-action action-keep" type="button" onClick={() => resolveSwipe("keep")}>Keep &amp; see outfit ↘</button>
          </div>
        </div>
      </div>
    </section>
  );
}

type Garment = Pick<Piece, "src" | "title" | "price" | "brand">;

function cutout(piece: Piece, title: string): Garment {
  return { ...piece, title, src: piece.src.replace("/pieces/", "/looks/") };
}

const sunspel = (id: string, title: string, price: number): Garment =>
  ({ src: `/looks/${id}.webp`, brand: "Sunspel", title, price });

// https://www.sunspel.com/products/mens-regular-fit-jean-denim-rinse-wash
const denim = sunspel("p8", "Rinse wash jeans", 135);
// https://www.sunspel.com/products/mens-cotton-drill-trouser-in-loden-green-mtrs3129-gnjj
const olive = sunspel("p14", "Loden drill trousers", 285);
// https://www.sunspel.com/products/mens-textured-wool-trouser-in-truffle-mtrs3116-brgd
const wool = sunspel("p24", "Truffle wool trousers", 320);
// https://www.sunspel.com/products/mens-cotton-twill-5-pocket-trouser-in-black
const black = sunspel("p28", "Black five-pocket trousers", 195);
// https://www.sunspel.com/products/mens-cotton-drill-trouser-in-dark-stone-mtrs3129-whdc
const stone = sunspel("p20", "Stone drill trousers", 171);
// https://www.sunspel.com/products/mens-regular-fit-stretch-chino-navy
const navy = sunspel("navy", "Navy stretch chinos", 105);
// https://www.sunspel.com/products/mens-sunspel-and-walsh-trainer-in-white
const walsh = sunspel("shoe", "Walsh trainers", 159);

// https://www.sunspel.com/products/paraboot-grained-leather-michael-in-black-mftw9472-bkaa
const michael = { ...sunspel("f12", "Michael derby", 425), brand: "Paraboot" };
// https://www.sunspel.com/products/mens-suede-loafer-in-brown-mftw9487-brab
const loafer = sunspel("f1", "Suede loafers", 315);
// https://www.sunspel.com/products/mens-suede-tennis-shoe-in-dark-moss-mftw9459-gnfc
const moss = sunspel("f3", "Moss tennis shoes", 147);
// https://www.sunspel.com/products/mens-moccasin-in-navy-mftw9492-buaa
const moc = sunspel("f10", "Navy moccasins", 275);

const { quiet, gorp, graphic, techno } = pieceSets;
const shell = cutout(gorp.items[0], "Stormbird shell");
const windbreaker = cutout(gorp.items[2], "Forecast windbreaker");
const braze = cutout(gorp.items[3], "Braze jacket");
const vest = cutout(gorp.items[1], "Nimbus gilet");
const sage = cutout(gorp.items[5], "Firecrest gilet");
const jacket = cutout(quiet.items[2], "Seersucker jacket");
const blazer = cutout(quiet.items[3], "Truffle wool blazer");
const shirt = cutout(quiet.items[4], "Fine cord shirt");
const polo = cutout(quiet.items[6], "Basketweave polo");
const tee = cutout(quiet.items[0], "Heavyweight jersey tee");
const knit = cutout(quiet.items[5], "Cashmere half zip");
const cedar = cutout(quiet.items[1], "Cedar sweatpants");
const trail = cutout(techno.items[5], "Sorel Horizon GTX");
const grey = cutout(techno.items[1], "Chromed zip hoodie");
const rat = cutout(techno.items[2], "Rat hoodie");
const jet = cutout(techno.items[4], "London hoodie");
const sweat = cutout(techno.items[3], "Perfume sweat");
const skate = cutout(graphic.items[0], "Smooth Sk8 tee");
const peach = cutout(graphic.items[1], "Salmon logo tee");
const camo = cutout(graphic.items[2], "Camo tee");
const gold = cutout(graphic.items[3], "Stand Firm tee");

// Each column cycles through compatible alternatives for one layer.
const looks = [
  { style: "Gorpcore", name: "Last train from Edale", layers: [[shell, windbreaker], [grey, sweat], [black, olive], [trail, moss]] },
  { style: "Casual", name: "Sunday papers", layers: [[jacket, braze], [polo, tee], [denim, cedar], [walsh, moss]] },
  { style: "Alt", name: "Basement set", layers: [[rat, jet], [camo, skate], [black, denim], [michael, trail]] },
  { style: "Designer", name: "Private view", layers: [[blazer, jacket], [shirt, knit], [wool, navy], [loafer, michael]] },
  { style: "Skate", name: "Southbank, 1998", layers: [[vest, grey], [gold, peach], [olive, denim], [moss, walsh]] },
  { style: "Coastal prep", name: "The ferry to St Mawes", layers: [[sage, jacket], [tee, shirt], [stone, navy], [moc, walsh]] },
];

function OutfitPanel({ initial, kept }: { initial: number; kept: boolean }) {
  const reducedMotion = useReducedMotion();
  const [look, setLook] = useState(looks[initial]);
  const [slots, setSlots] = useState<number[]>([0, 0, 0, 0]);
  const [locked, setLocked] = useState<boolean[]>([kept, false, false, false]);
  const [swapping, setSwapping] = useState<{ slot: number; previous: Garment } | null>(null);
  const [swapActive, setSwapActive] = useState(false);
  const swapTimerRef = useRef<number | null>(null);
  const selected = slots.map((index, slot) => look.layers[slot][index]);
  const total = selected.reduce((sum, item) => sum + item.price, 0);

  useEffect(() => () => {
    if (swapTimerRef.current !== null) window.clearTimeout(swapTimerRef.current);
  }, []);

  function chooseLook(next: typeof looks[number]) {
    if (look === next) return;
    if (swapTimerRef.current !== null) window.clearTimeout(swapTimerRef.current);
    swapTimerRef.current = null;
    setLook(next);
    setSlots([0, 0, 0, 0]);
    setLocked([false, false, false, false]);
    setSwapping(null);
    setSwapActive(false);
  }

  function swapSlot(slot: number) {
    if (locked[slot] || swapping !== null) return;
    const next = (slots[slot] + 1) % look.layers[slot].length;
    const update = () => setSlots(current => current.map((currentIndex, index) => index === slot ? next : currentIndex));
    if (reducedMotion) {
      update();
      return;
    }
    setSwapping({ slot, previous: selected[slot] });
    setSwapActive(false);
    update();
    window.requestAnimationFrame(() => setSwapActive(true));
    swapTimerRef.current = window.setTimeout(() => {
      setSwapping(null);
      setSwapActive(false);
      swapTimerRef.current = null;
    }, 420);
  }

  function toggleLock(slot: number) {
    if (swapping !== null) return;
    setLocked(current => current.map((value, index) => index === slot ? !value : value));
  }

  return (
    <div className="outfit-panel" data-style={look.style}>
      <div className="outfit-toolbar">
        <div className="outfit-style" role="group" aria-label="Choose an outfit style">
          {looks.map(option => (
            <button key={option.style} type="button" aria-pressed={look === option}
              onClick={() => chooseLook(option)}>{option.style}</button>
          ))}
        </div>
        <span className="outfit-name" aria-live="polite">{look.name}</span>
      </div>
      <div className="outfit-grid">
        {selected.map((item, slot) => (
          <figure
            className={[
              "outfit-item",
              locked[slot] ? "is-locked" : "",
              swapping?.slot === slot ? "is-crossfading" : "",
              swapping?.slot === slot && swapActive ? "is-crossfading-active" : "",
            ].filter(Boolean).join(" ")}
            key={`${look.style}-${slot}`}
          >
            <div className="outfit-photo">
              {swapping?.slot === slot && (
                <img className="outfit-image-previous" src={swapping.previous.src} alt="" aria-hidden="true" />
              )}
              <img
                className="outfit-image-current"
                src={item.src}
                alt={item.brand + " " + item.title}
                loading="lazy"
                decoding="async"
              />
              <div className="outfit-controls">
                <button
                  className="outfit-control"
                  type="button"
                  aria-pressed={locked[slot]}
                  aria-label={`${locked[slot] ? "Unlock" : "Lock"} ${displayBrand(item.brand)} ${displayTitle(item.title)}`}
                  onClick={() => toggleLock(slot)}
                  disabled={swapping !== null}
                >
                  {locked[slot] ? "Locked" : "Lock"}
                </button>
                <button
                  className="outfit-control"
                  type="button"
                  aria-label={`Swap ${displayBrand(item.brand)} ${displayTitle(item.title)}`}
                  onClick={() => swapSlot(slot)}
                  disabled={locked[slot] || swapping !== null}
                >
                  Swap
                </button>
              </div>
            </div>
            <figcaption className="outfit-caption">
              <span className="outfit-brand">{displayBrand(item.brand)}</span>
              <span className="outfit-title">{displayTitle(item.title)}</span>
              <span className="outfit-price">{formatPrice(item.price)}</span>
            </figcaption>
          </figure>
        ))}
      </div>
      <div className="outfit-total">
        <div>
          <span className="total-label">Sample total</span>
          <strong aria-live="polite">{formatPrice(total)}</strong>
        </div>
        <a className="button button-secondary" href="#waitlist">Join the waitlist</a>
      </div>
    </div>
  );
}

function OutfitSection({ selection }: { selection: { index: number; revision: number } }) {
  const heading = useRef<HTMLHeadingElement>(null);
  const kept = selection.revision > 0;

  useEffect(() => {
    if (!kept) return;
    heading.current?.focus({ preventScroll: true });
    heading.current?.scrollIntoView({ block: "start" });
  }, [selection, kept]);

  return (
    <section className="outfit-section section-space" id="outfits" aria-labelledby="outfit-title">
      <div className="section-heading page-width">
        <div>
          <span className="edition">The collections</span>
          <h2 id="outfit-title" tabIndex={-1} ref={heading}>See it styled.</h2>
          <p>Explore six sample looks. Lock a favourite, swap a piece and see how the price changes.</p>
        </div>
        <a href="#hero-title">Try another piece ↑</a>
      </div>
      <OutfitPanel key={selection.revision} initial={selection.index} kept={kept} />
    </section>
  );
}

function FAQSection() {
  return (
    <section className="faq-section section-space" id="faq" aria-labelledby="faq-title">
      <div className="faq-layout page-width">
        <div className="section-heading">
          <div>
            <h2 id="faq-title">A few questions.</h2>
            <p>What to know before you join the waitlist.</p>
          </div>
        </div>
        <div className="faq-list">
          {faq.map(entry => (
            <details className="faq-item" key={entry.q}>
              <summary>
                <span>{entry.q}</span>
                <span className="faq-icon" aria-hidden="true" />
              </summary>
              <div className="faq-answer">
                <div><p>{entry.a}</p></div>
              </div>
            </details>
          ))}
        </div>
      </div>
    </section>
  );
}

function WaitlistSection() {
  return (
    <section className="waitlist-section section-space" id="waitlist" aria-labelledby="waitlist-title">
      <div className="waitlist-panel page-width">
        <div className="waitlist-copy">
          <h2 id="waitlist-title">Try Quenya on iPhone.</h2>
          <p>Describe your style, set an outfit budget and choose how much second-hand clothing to include. We’ll email you a TestFlight invite when a place opens up.</p>
        </div>
        <WaitlistForm />
      </div>
    </section>
  );
}

export function Landing() {
  const [selection, setSelection] = useState({ index: 0, revision: 0 });
  return (
    <Page home>
      <Hero onKeep={index => setSelection(prev => ({ index, revision: prev.revision + 1 }))} />
      <OutfitSection selection={selection} />
      <FAQSection />
      <WaitlistSection />
    </Page>
  );
}
