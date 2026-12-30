import { useEffect, useRef, useState, type FormEvent } from "react";
import { queueLabels, matchesQueue, type Queue } from "./dashboard";
import { api, ApiError, errText, gbp } from "./api";
import {
  actionsByStatus, replacementFor, type Replacement, type StaffAction, type StaffRequest,
  type TestLine, type TestOrder,
} from "./testOrders";

const actionLabels: Record<StaffAction, string> = {
  secure: "Mark secured", unavailable: "Mark sold out", offer: "Offer replacement",
  dispatch: "Simulate dispatch", deliver: "Mark delivered",
  receive: "Mark return received", refund: "Simulate refund",
};

const statusLabels: Record<TestLine["status"], string> = {
  pending: "Pending", secured: "Secured", unavailable: "Sold out", offered: "Awaiting tester",
  dispatched: "Dispatched", delivered: "Delivered", return_requested: "Return requested",
  returned: "Returned", refunded: "Refunded",
};

const when = (value: string) => new Date(value).toLocaleString("en-GB", {
  day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit",
});
const money = (pence: number) => gbp(pence / 100);
const reference = (order: TestOrder) => "#" + order.id.slice(-8);
const offerLabel = (item: Replacement) => [item.title, item.size, money(item.price_pence)].join(" · ");

function OfferForm({ line, busy, cancel, propose }: {
  line: TestLine; busy: boolean; cancel: () => void; propose: (item: Replacement) => void;
}) {
  const [invalid, setInvalid] = useState(false);

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const item = replacementFor(String(data.get("title")), String(data.get("size")), String(data.get("price")));
    setInvalid(!item);
    if (item) {
      for (const name of ["source", "condition", "source_url", "image_url"] as const) {
        const value = String(data.get(name) ?? "").trim();
        if (value) item[name] = value;
      }
      propose(item);
    }
  }

  return (
    <form className="offer-form" onSubmit={submit} aria-label={`Replace ${line.title}`}>
      <label>Replacement name<input name="title" type="text" required maxLength={120} /></label>
      <label>Size<input name="size" type="text" required maxLength={48} defaultValue={line.size} /></label>
      <label>Price (£)<input name="price" type="text" required inputMode="decimal" /></label>
      <label>Shop<input name="source" type="text" maxLength={80} /></label>
      <label>Condition<input name="condition" type="text" maxLength={80} /></label>
      <label>Listing URL<input name="source_url" type="url" pattern="https://.+" placeholder="https://" /></label>
      <label>Photo URL<input name="image_url" type="url" pattern="https://.+" placeholder="https://" /></label>
      {invalid && <p className="admin-error" role="alert">Enter a name, size and price between £0.01 and £10,000 with at most two decimal places.</p>}
      <div className="order-actions">
        <button className="btn primary sm" disabled={busy}>Send test offer</button>
        <button className="btn ghost sm" type="button" disabled={busy} onClick={cancel}>Cancel</button>
      </div>
    </form>
  );
}

function OrderDetails({ order, busy, update }: {
  order: TestOrder; busy: boolean; update: (data: StaffRequest) => void;
}) {
  const [editing, setEditing] = useState<string | null>(null);

  return (
    <article className="order-detail">
      <header>
        <div>
          <h3>{reference(order)}</h3>
          <time dateTime={order.created_at}>{when(order.created_at)}</time>
        </div>
        <div className="order-total"><span>Test total</span>{money(order.total_pence)}</div>
      </header>
      {order.lines.map(line => {
        const request = { version: order.version, line_id: line.item_id };
        return (
          <section className="order-line" key={line.item_id} aria-label={line.title}>
            <div>
              <h4>{line.title}</h4>
              <p>{line.source} · Size {line.size} · {money(line.price_pence)}</p>
              {line.parcel && <p>Parcel {line.parcel}</p>}
              {line.replacement && <p className="offer-preview">Offered {offerLabel(line.replacement)}</p>}
            </div>
            <strong data-status={line.status}>{statusLabels[line.status]}</strong>
            <div className="order-actions">
              {actionsByStatus[line.status].map(action => (
                <button
                  key={action}
                  disabled={busy || editing !== null}
                  className={`btn sm ${action === "unavailable" ? "ghost" : "primary"}`}
                  onClick={() => action === "offer" ? setEditing(line.item_id) : update({ ...request, action })}
                >
                  {action === "unavailable" && line.status === "offered" ? "Withdraw offer" : actionLabels[action]}
                </button>
              ))}
            </div>
            {editing === line.item_id && line.status === "unavailable" && (
              <OfferForm
                line={line}
                busy={busy}
                cancel={() => setEditing(null)}
                propose={replacement => update({ ...request, action: "offer", replacement })}
              />
            )}
          </section>
        );
      })}
      <details className="order-log">
        <summary>Order history ({order.history.length})</summary>
        <p>{order.id}</p>
        <ol>
          {order.history.slice().reverse().map((event, i) => (
            <li key={order.history.length - i}>
              <time dateTime={event.at}>{when(event.at)}</time>
              <span>
                {event.actor && <b>{event.actor === "staff" ? "Staff" : "Tester"} · </b>}
                {event.message}
                {event.replacement && <p>{offerLabel(event.replacement)}</p>}
              </span>
              {event.total_pence != null && <span>{money(event.total_pence)}</span>}
            </li>
          ))}
        </ol>
      </details>
    </article>
  );
}

export default function TestOrders({ onUnauthorized, initialQueue }: { onUnauthorized: () => void; initialQueue: Queue | "all" }) {
  const [queue, setQueue] = useState(initialQueue);
  const [orders, setOrders] = useState<TestOrder[]>([]);
  const [selected, setSelected] = useState("");
  const [busy, setBusy] = useState(true);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const visible = queue === "all" ? orders : orders.filter(order => matchesQueue(order, queue));
  const active = visible.find(order => order.id === selected) ?? visible[0];
  const requestID = useRef(0);

  // Never replay a stale action. Re-read the server's order and let staff
  // review the changed piece before deciding what to do next.
  async function load(action?: StaffRequest) {
    const id = ++requestID.current;
    setBusy(true);
    setNotice("");
    setError("");
    try {
      if (action && active) {
        try {
          const updated = await api.updateTestOrder(active.id, action);
          if (requestID.current !== id) return;
          if (!updated.simulated || updated.id !== active.id) throw new Error("Unexpected order response. Refresh the queue.");
          setOrders(rows => rows.map(row => row.id === updated.id ? updated : row));
          setNotice(updated.history.at(-1)?.message ?? "Test order updated.");
          return;
        } catch (reason) {
          if (!(reason instanceof ApiError) || (reason.status !== 409 && reason.status !== 404)) throw reason;
        }
      }
      const result = await api.adminTestOrders();
      if (requestID.current !== id) return;
      if (!result.orders.every(row => row.simulated === true)) throw new Error("Only simulated orders can appear here.");
      setOrders(result.orders);
      setSelected(current => result.orders.some(row => row.id === current) ? current : result.orders[0]?.id ?? "");
      if (action) setNotice("This order changed. The queue has refreshed. Review the latest details before continuing.");
    } catch (reason) {
      if (requestID.current !== id) return;
      if (reason instanceof ApiError && (reason.status === 401 || reason.status === 403)) {
        onUnauthorized();
        return;
      }
      setError(errText(reason));
    } finally {
      if (requestID.current === id) setBusy(false);
    }
  }

  useEffect(() => {
    void load();
    return () => { requestID.current++; };
  }, []);

  return (
    <section className="order-view" aria-label="Test orders">
      <header className="order-intro">
        <div>
          <h2>Test orders</h2>
          <p>Simulation only. No payments, shipments or refunds take place.</p>
        </div>
        <button className="btn ghost sm" disabled={busy} onClick={() => void load()}>Refresh</button>
      </header>
      <div className="admin-filters order-filters" role="group" aria-label="Filter test orders">
        {(["all", ...Object.keys(queueLabels)] as (Queue | "all")[]).map(key =>
          <button key={key} aria-pressed={queue === key} disabled={busy}
            className={queue === key ? "selected" : ""}
            onClick={() => { setQueue(key); setSelected(""); setNotice(""); }}>
            {key === "all" ? "All orders" : queueLabels[key]}
          </button>)}
      </div>
      {error && <p role="alert" className="admin-error">{error} Refresh the queue to try again.</p>}
      <p role="status" className="order-notice">{busy ? "Updating orders…" : notice}</p>
      {!active && !busy && !error && <p className="admin-empty">{orders.length ? "No orders in this queue." : "Confirmed test orders will appear here."}</p>}
      {active && (
        <div className="order-workspace">
          <nav className="order-list" aria-label="Select a test order">
            {visible.map(order => (
              <button key={order.id} aria-pressed={active.id === order.id} disabled={busy}
                onClick={() => { setSelected(order.id); setNotice(""); }}>
                <b>{reference(order)}</b>
                <span>{when(order.created_at)}</span>
                <span>{order.lines.length} {order.lines.length === 1 ? "piece" : "pieces"} · {money(order.total_pence)}</span>
              </button>
            ))}
          </nav>
          <OrderDetails key={active.id + active.version} order={active} update={load} busy={busy || !!error} />
        </div>
      )}
    </section>
  );
}
