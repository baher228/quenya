export type Replacement = {
  title: string; size: string; price_pence: number;
  source?: string; condition?: string; image_url?: string; source_url?: string;
};

export type TestLine = Replacement & {
  item_id: string;
  source: string;
  status: "pending" | "secured" | "unavailable" | "offered" | "dispatched" | "delivered"
    | "return_requested" | "returned" | "refunded";
  replacement?: Replacement;
  parcel?: string;
};

export type TestOrder = {
  id: string;
  version: number;
  simulated: true;
  created_at: string;
  total_pence: number;
  lines: TestLine[];
  history: {
    at: string;
    message: string;
    actor?: "staff" | "tester";
    replacement?: Replacement;
    total_pence?: number;
  }[];
};

export type StaffAction = "secure" | "unavailable" | "offer" | "dispatch" | "deliver" | "receive" | "refund";
export type StaffRequest = { version: number; line_id: string } & (
  | { action: "offer"; replacement: Replacement }
  | { action: Exclude<StaffAction, "offer"> }
);

// The server owns transitions. In particular, only the tester can accept
// an offer, request a return or take a refund for an unavailable piece.
export const actionsByStatus: Record<TestLine["status"], StaffAction[]> = {
  pending: ["secure", "unavailable"],
  secured: ["dispatch", "unavailable"],
  unavailable: ["offer"],
  offered: ["unavailable"],
  dispatched: ["deliver"],
  delivered: [],
  return_requested: ["receive"],
  returned: ["refund"],
  refunded: [],
};

export function replacementFor(title: string, size: string, pounds: string): Replacement | null {
  const amount = /^(\d+)(?:[.,](\d{1,2}))?$/.exec(pounds.trim());
  if (!amount || !title.trim() || !size.trim() || title.length > 120 || size.length > 48) return null;
  const price_pence = Number(amount[1]) * 100 + Number((amount[2] ?? "").padEnd(2, "0"));
  if (price_pence < 1 || price_pence > 1_000_000) return null;
  return { title: title.trim(), size: size.trim(), price_pence };
}
