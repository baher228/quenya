import { describe, expect, it } from "vitest";
import { actionsByStatus, replacementFor } from "./testOrders";

describe("test order controls", () => {
  it("separates staff and tester decisions", () => {
    expect(actionsByStatus).toEqual({
      pending: ["secure", "unavailable"], secured: ["dispatch", "unavailable"],
      unavailable: ["offer"], offered: ["unavailable"], dispatched: ["deliver"],
      delivered: [], return_requested: ["receive"], returned: ["refund"], refunded: [],
    });
  });

  it.each([["0.01", 1], ["1.15", 115], ["62,5", 6250], ["10000", 1_000_000]] as const)(
    "converts £%s to exact pence", (price, pence) => {
      expect(replacementFor(" Shirt ", " M ", price))
        .toEqual({ title: "Shirt", size: "M", price_pence: pence });
    },
  );

  it.each(["", "0", "-1", "1.234", "1e3", "NaN", "10000.01", "4abc"])(
    "blocks invalid amount %s", price => expect(replacementFor("Shirt", "M", price)).toBeNull(),
  );

  it("requires a title and size within the offer limits", () => {
    for (const [title, size] of [[" ", "M"], ["Shirt", "  "], ["a".repeat(121), "M"], ["Top", "x".repeat(49)]]) {
      expect(replacementFor(title, size, "59.99")).toBeNull();
    }
  });
});
