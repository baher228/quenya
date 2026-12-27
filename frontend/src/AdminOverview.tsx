import { useEffect, useState } from "react";
import { api, ApiError, type AdminUser, type AdminWaitlistEntry, type LikedLook } from "./api";
import { activity, matchesQueue, queueLabels, signups, type Queue } from "./dashboard";
import type { TestOrder } from "./testOrders";

type Props = {
  entries: AdminWaitlistEntry[] | null;
  testers: AdminUser[] | null;
  refresh: () => void;
  onUnauthorized: () => void;
  openOrders: (queue: Queue) => void;
  openPending: () => void;
};

const dateLabel = (date: Date) => date.toLocaleDateString("en-GB", { day: "numeric", month: "short" });

function SignupChart({ entries }: { entries: AdminWaitlistEntry[] }) {
  const days = signups(entries);
  const peak = Math.max(1, ...days.map(d => d.count));
  const week = days.slice(7).reduce((sum, day) => sum + day.count, 0);
  const previous = days.slice(0, 7).reduce((sum, day) => sum + day.count, 0);
  return <section className="signup-chart">
    <h3>Waitlist signups</h3>
    <p><strong>{week}</strong> in the last 7 days <span>· {previous} the week before</span></p>
    <ol aria-label="Daily signups">
      {days.map(({date, count}) => (
        <li key={date.getTime()} title={dateLabel(date) + " · " + count}>
          <span className="admin-sr">{dateLabel(date)} </span>
          {count}
          <i style={{ height: 96 * count / peak }} />
        </li>
      ))}
    </ol>
    <footer><span>{dateLabel(days[0].date)}</span><span>{dateLabel(days[7].date)}</span><span>Today</span></footer>
  </section>;
}

export default function AdminOverview({ entries, testers, refresh, onUnauthorized, openOrders, openPending }: Props) {
  const [orders, setOrders] = useState<TestOrder[] | null>(null);
  const [looks, setLooks] = useState<LikedLook[] | null>(null);
  const [usage, setUsage] = useState<Awaited<ReturnType<typeof api.adminAllowances>> | null>(null);
  const [loading, setLoading] = useState(true);
  const stats = testers && activity(testers);

  useEffect(() => {
    let current = true;
    function failed(error: unknown) {
      if (current && error instanceof ApiError && [401, 403].includes(error.status)) onUnauthorized();
    }
    void Promise.all([
      api.adminAllowances().then(data => {
        if (current) setUsage(data);
      }).catch(failed),
      api.adminTestOrders().then(data => {
        if (current && data.orders.every(order => order.simulated)) setOrders(data.orders);
      }).catch(failed),
      api.likedOutfits(0).then(data => {
        if (current) setLooks(data.looks);
      }).catch(failed),
    ]).then(() => { if (current) setLoading(false); });
    return () => { current = false; };
  }, [onUnauthorized]);

  const missing = loading ? "Loading…" : "Unavailable";
  const preview = looks?.find(look => !look.name && look.pieces.length);
  return <div className="admin-overview">
    <header className="order-intro">
      <h2>Beta overview</h2>
      <button className="btn ghost sm" onClick={refresh}>Refresh</button>
    </header>
    <div className="overview-panels">
      {entries ? <SignupChart entries={entries} /> : <p>Waiting for waitlist data</p>}
      <section>
        <h3>Tester activity</h3>
        <p>Excludes revoked accounts</p>
        {stats ? <dl>
          <div><dt>Tester accounts</dt><dd>{stats.enabled}</dd></div>
          <div><dt>Seen in the last 7 days</dt><dd>{stats.seen}</dd></div>
          <div><dt>Styles created</dt><dd>{stats.styles}</dd></div>
          <div><dt>Total swipes</dt><dd>{stats.swipes.toLocaleString("en-GB")}</dd></div>
        </dl> : <p>Waiting for tester data</p>}
      </section>
      <section>
        <h3>Test orders</h3>
        <p>Orders can appear in several queues</p>
        {(Object.keys(queueLabels) as Queue[]).map(queue =>
          <button key={queue} onClick={() => openOrders(queue)}>
            {queueLabels[queue]}<b>{orders ? orders.filter(o => matchesQueue(o, queue)).length : missing} ↗</b>
          </button>)}
      </section>
    </div>
    {usage?.swipes && <div className="overview-panels">
      {(["swipes", "outfits", "previews"] as const).map(kind => {
        const row = usage[kind];
        if (!row) return null;
        return <section key={kind}>
          <h3>{{swipes: "Swipes today", outfits: "Outfits this week", previews: "Model previews this week"}[kind]}</h3>
          <p>{row.limit} per tester · UK time</p>
          <dl>
            <div><dt>Completed</dt><dd>{row.used}</dd></div>
            <div><dt>Active testers</dt><dd>{row.active}</dd></div>
            <div><dt>Reached limit</dt><dd>{row.at_limit}</dd></div>
          </dl>
        </section>;
      })}
    </div>}
    <div className="overview-links">
      <button onClick={openPending}>
        <span>Pending requests <b>{entries?.filter(e => e.status === "pending").length ?? "—"}</b></span>↓
      </button>
      <button onClick={() => { window.location.hash = "looks"; }}>
        <span>Liked outfits</span>
        {preview ? <span className="look-sample">{preview.pieces.slice(0, 4).map((piece, i) =>
          <img key={i} referrerPolicy="no-referrer" src={piece.src} alt="" />)}</span>
          : <small>{looks ? (looks.length ? "Review selections" : "No saves yet") : missing}</small>}
        ↗
      </button>
    </div>
  </div>;
}
