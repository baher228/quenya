import { expect, it } from "vitest";
import type { AdminUser, AdminWaitlistEntry } from "./api";
import { activity, matchesQueue, matchesTesterSearch, signups } from "./dashboard";
import type { TestOrder } from "./testOrders";

it("counts only enabled testers and excludes old or missing sessions", () => {
  const now = Date.parse("2026-03-31T14:00:00Z");
  const tester = {role:"tester", styles:[{label:"London"}], swipe_count: 20, last_seen_at:"2026-03-25T14:00:00Z"} as AdminUser;
  expect(activity([tester, {...tester, last_seen_at:null}, {...tester, last_seen_at:"2026-03-24T14:00:00Z"},
    {...tester, role:"admin"}, {...tester, revoked_at:"today"}], now)).toEqual({enabled:3, seen:1, styles:3, swipes:60});
});

it("groups signups by local day, including an empty day and month boundary", () => {
  const entries = [1, 2, 12, 12, 15].map(day => ({created_at:new Date(2026, 3, day, 23).toISOString()} as AdminWaitlistEntry));
  const days = signups(entries, new Date(2026, 3, 15, 23, 30));
  expect(days.map(day => day.count)).toEqual([1,0,0,0,0,0,0,0,0,0,2,0,0,1]);
});

it("allows one order in multiple queues and separates offers from stock problems", () => {
  const order = {lines:[{status:"offered"},{status:"dispatched"},{status:"returned"}]} as TestOrder;
  expect(matchesQueue(order,"exceptions")).toBe(true);
  expect(matchesQueue(order,"fulfilment")).toBe(true);
  expect(matchesQueue(order,"waiting")).toBe(true);
  expect(matchesQueue(order,"closed")).toBe(false);
});

it("matches tester search against the linked signup email and handle", () => {
  const tester = {id:"user-1", name:"Mira", role:"tester", styles:[]} as AdminUser;
  const entry = {
    id:"request-1", user_id:"user-1", email:"mira@example.com", handle:"mira-v",
  } as AdminWaitlistEntry;
  expect(matchesTesterSearch(tester, [entry], "mira@example.com")).toBe(true);
  expect(matchesTesterSearch(tester, [entry], "mira-v")).toBe(true);
  expect(matchesTesterSearch(tester, [entry], "other@example.com")).toBe(false);
});
