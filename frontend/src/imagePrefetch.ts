/**
 * Warm the browser's image cache for cards that are about to reach the top of the deck.
 *
 * Each upcoming image is fetched and decoded off-screen, so when its card is rendered the
 * browser paints it from the memory cache without a network wait or a decode jank. The
 * pending `HTMLImageElement`s are held in a small LRU so they aren't garbage-collected
 * mid-flight, and so repeated calls for the same card are free.
 */

type Entry = { image: HTMLImageElement; ready: Promise<boolean> };

export const PREFETCH_CACHE_SIZE = 30;
const MAX_PRECONNECT_ORIGINS = 6;

const entries = new Map<string, Entry>();
const preconnected = new Set<string>();

type ImageFactory = () => HTMLImageElement;
let createImage: ImageFactory = () => new Image();

/** Test hook: swap the image constructor (there is no DOM in vitest's node environment). */
export function setImageFactory(factory: ImageFactory | null) {
  createImage = factory ?? (() => new Image());
}

/** Test hook: forget every cached entry and preconnected origin. */
export function resetImagePrefetch() {
  entries.clear();
  preconnected.clear();
}

function touch(url: string, entry: Entry) {
  entries.delete(url);
  entries.set(url, entry);
  while (entries.size > PREFETCH_CACHE_SIZE) {
    const oldest = entries.keys().next().value;
    if (oldest === undefined) break;
    entries.delete(oldest);
  }
}

function preconnect(url: string) {
  if (typeof document === "undefined") return;
  let origin: string;
  try {
    origin = new URL(url, window.location.href).origin;
  } catch {
    return;
  }
  if (origin === window.location.origin || preconnected.has(origin)) return;
  if (preconnected.size >= MAX_PRECONNECT_ORIGINS) return;
  preconnected.add(origin);
  const link = document.createElement("link");
  link.rel = "preconnect";
  // No crossorigin: plain <img> requests use the credentialed connection pool.
  link.href = origin;
  document.head.appendChild(link);
}

/** Start (or reuse) a fetch + decode for one image URL. Resolves true once decoded. */
export function prefetchImage(url: string, priority: "high" | "low" = "low"): Promise<boolean> {
  const existing = entries.get(url);
  if (existing) {
    touch(url, existing);
    return existing.ready;
  }
  preconnect(url);
  const image = createImage();
  image.decoding = "async";
  image.referrerPolicy = "no-referrer";
  image.setAttribute("fetchpriority", priority);
  image.src = url;
  const ready = (typeof image.decode === "function" ? image.decode() : Promise.resolve())
    .then(() => true)
    .catch(() => {
      // A failed image shouldn't block a later retry once it has been evicted.
      if (entries.get(url)?.image === image) entries.delete(url);
      return false;
    });
  touch(url, { image, ready });
  return ready;
}

/** Prefetch a run of upcoming images: the first at high priority, the rest low. */
export function prefetchImages(urls: string[]) {
  urls.filter(Boolean).forEach((url, index) => {
    void prefetchImage(url, index === 0 ? "high" : "low");
  });
}

export function isPrefetched(url: string) {
  return entries.has(url);
}
