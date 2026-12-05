import { describe, expect, it } from "vitest";
import {
  DECK_REFILL_AT, MAX_EXCLUDE_IDS, RECENT_SWIPES_EXCLUDED,
  appendUnique, deckExclusions, pushRecent, shouldRefill,
} from "./deckBuffer";
import type { Item } from "./types";

const item = (id: string) => ({ id }) as Item;
const ids = (items: Item[]) => items.map(entry => entry.id);

const ready = {
  remaining: DECK_REFILL_AT,
  inFlight: false,
  hasLoaded: true,
  blocked: false,
  emptyUntil: 0,
  now: 1_000,
};

describe("appendUnique", () => {
  it("adds only cards that are new and not swiped", () => {
    const next = appendUnique([item("a"), item("b")], [item("b"), item("c"), item("d"), item("c")], ["d"]);
    expect(ids(next)).toEqual(["a", "b", "c"]);
  });

  it("returns the same array when nothing is new, so React skips a re-render", () => {
    const existing = [item("a")];
    expect(appendUnique(existing, [item("a")], [])).toBe(existing);
  });
});

describe("deckExclusions", () => {
  it("lists buffered cards first, then the latest swipes newest first", () => {
    expect(deckExclusions([item("a"), item("b")], ["x", "y", "a"])).toEqual(["a", "b", "y", "x"]);
  });

  it("stays within the API's 64-id limit", () => {
    const deck = Array.from({ length: 60 }, (_, index) => item(`d${index}`));
    const recent = Array.from({ length: 30 }, (_, index) => `s${index}`);
    const excluded = deckExclusions(deck, recent);
    expect(excluded).toHaveLength(MAX_EXCLUDE_IDS);
    expect(excluded.slice(60)).toEqual(["s29", "s28", "s27", "s26"]);
  });
});

describe("shouldRefill", () => {
  it("refills at the low-water mark, before the deck is empty", () => {
    expect(shouldRefill(ready)).toBe(true);
    expect(shouldRefill({ ...ready, remaining: DECK_REFILL_AT + 1 })).toBe(false);
  });

  it("never stacks a second request on one in flight", () => {
    expect(shouldRefill({ ...ready, inFlight: true })).toBe(false);
  });

  it("waits for the first load and for a visible loading state to finish", () => {
    expect(shouldRefill({ ...ready, hasLoaded: false })).toBe(false);
    expect(shouldRefill({ ...ready, blocked: true })).toBe(false);
  });

  it("backs off after a refill that brought nothing new", () => {
    expect(shouldRefill({ ...ready, emptyUntil: 2_000 })).toBe(false);
    expect(shouldRefill({ ...ready, emptyUntil: 2_000, now: 2_000 })).toBe(true);
  });
});

describe("pushRecent", () => {
  it("keeps the most recent swipes without duplicates", () => {
    let recent: string[] = [];
    for (let index = 0; index < RECENT_SWIPES_EXCLUDED + 5; index += 1) {
      recent = pushRecent(recent, `s${index}`);
    }
    recent = pushRecent(recent, "s10");
    expect(recent).toHaveLength(RECENT_SWIPES_EXCLUDED);
    expect(recent.at(-1)).toBe("s10");
    expect(recent.filter(id => id === "s10")).toHaveLength(1);
    expect(recent).not.toContain("s0");
  });
});
