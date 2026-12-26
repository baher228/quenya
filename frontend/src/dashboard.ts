import type { AdminUser, AdminWaitlistEntry } from "./api";
import type { TestLine, TestOrder } from "./testOrders";

export const queueLabels = {
  exceptions: "Sold out & returns",
  fulfilment: "To fulfil",
  waiting: "Awaiting tester",
  closed: "Delivered or refunded",
};
export type Queue = keyof typeof queueLabels;

const queueByStatus: Record<TestLine["status"], Queue> = {
  pending: "fulfilment", secured: "fulfilment", dispatched: "fulfilment",
  unavailable: "exceptions", return_requested: "exceptions", returned: "exceptions",
  offered: "waiting", delivered: "closed", refunded: "closed",
};

export function matchesQueue(order: TestOrder, queue: Queue) {
  return order.lines.some(line => queueByStatus[line.status] === queue);
}

export function activity(testers: AdminUser[], now = Date.now()) {
  const enabled = testers.filter(t => t.role === "tester" && !t.revoked_at);
  return {
    enabled: enabled.length,
    seen: enabled.filter(t => {
      const age = now - Date.parse(t.last_seen_at ?? "");
      return age >= 0 && age < 7 * 86400000;
    }).length,
    styles: enabled.reduce((sum, t) => sum + t.styles.length, 0),
    swipes: enabled.reduce((sum, t) => sum + t.swipe_count, 0),
  };
}

export function matchesTesterSearch(
  tester: AdminUser,
  entries: AdminWaitlistEntry[],
  search: string,
) {
  const query = search.toLowerCase().trim();
  if (!query) return true;
  const linkedSignups = entries
    .filter(entry => entry.user_id === tester.id)
    .flatMap(entry => [entry.name, entry.email, entry.handle]);
  return [tester.name, ...tester.styles.map(style => style.label), ...linkedSignups]
    .some(field => field?.toLowerCase().includes(query));
}

// Use calendar days in the staff member's time zone, including across DST.
export function signups(entries: AdminWaitlistEntry[], now = new Date()) {
  const days = Array.from({length: 14}, (_, i) => ({
    date: new Date(now.getFullYear(), now.getMonth(), now.getDate() + i - 13),
    count: 0,
  }));
  const byDay = new Map(days.map(day => [day.date.toDateString(), day]));
  for (const entry of entries) {
    const day = byDay.get(new Date(entry.created_at).toDateString());
    if (day) day.count++;
  }
  return days;
}
