import type { Item } from "./types";

/** Cards requested per deck call. */
export const DECK_PAGE_SIZE = 20;
/** Refill in the background once this many cards (or fewer) are left. */
export const DECK_REFILL_AT = 8;
/** Upcoming cards whose images are fetched and decoded ahead of time. */
export const DECK_PREFETCH_AHEAD = 6;
/** Recently swiped ids sent as exclusions, so a refill can't return them before the swipe lands. */
export const RECENT_SWIPES_EXCLUDED = 24;
/** The API accepts at most 64 `exclude_ids`. */
export const MAX_EXCLUDE_IDS = 64;
/** After a refill brings nothing new, wait this long before trying automatically again. */
export const EMPTY_REFILL_COOLDOWN_MS = 15_000;

/** Append cards that aren't already in the deck and haven't been swiped. */
export function appendUnique(existing: Item[], incoming: Item[], excluded: Iterable<string>) {
  const ids = new Set([...existing.map(item => item.id), ...excluded]);
  const added = incoming.filter(item => !ids.has(item.id) && !!ids.add(item.id));
  return added.length ? [...existing, ...added] : existing;
}

/** Ids the server should skip: cards already buffered, then the most recent swipes. */
export function deckExclusions(deck: Item[], recentSwipes: string[]) {
  const ids = [...deck.map(item => item.id), ...recentSwipes.slice(-RECENT_SWIPES_EXCLUDED).reverse()];
  return [...new Set(ids)].slice(0, MAX_EXCLUDE_IDS);
}

export function shouldRefill(state: {
  remaining: number;
  inFlight: boolean;
  hasLoaded: boolean;
  blocked: boolean;
  emptyUntil: number;
  now: number;
}) {
  return state.hasLoaded
    && !state.inFlight
    && !state.blocked
    && state.remaining <= DECK_REFILL_AT
    && state.now >= state.emptyUntil;
}

/** Remember a swiped id, keeping the list short. */
export function pushRecent(recent: string[], id: string) {
  const next = [...recent.filter(existing => existing !== id), id];
  return next.length > RECENT_SWIPES_EXCLUDED ? next.slice(-RECENT_SWIPES_EXCLUDED) : next;
}
