import { useEffect, useRef, useState, type FormEvent } from "react";

type Device = "iphone" | "android";
type Status =
  | { kind: "idle" }
  | { kind: "sending" }
  | { kind: "done"; email: string }
  | { kind: "error"; message: string; field?: string };

const DEVICES: { id: Device; label: string }[] = [
  { id: "iphone", label: "iPhone" },
  { id: "android", label: "Android" },
];

function sourceTag(): string {
  const params = new URLSearchParams(window.location.search);
  const tag = params.get("utm_source") || params.get("ref");
  return tag ? `marketing:${tag}`.slice(0, 64) : "marketing";
}

function errorMessage(status: number, detail: unknown): string {
  if (status === 429) return "Too many signups from this connection. Give it a minute and try again.";
  if (status === 422 && Array.isArray(detail)) {
    const fields = detail.map((d: { loc?: unknown[] }) => String(d.loc?.[d.loc.length - 1] ?? ""));
    if (fields.includes("email")) return "That email address doesn't look right. Check it and try again.";
    if (fields.includes("consent")) return "Please tick the consent box so we can keep your details.";
    return "Some of those details are too long or not valid. Check them and try again.";
  }
  return "We couldn't save your signup just now. Please try again in a moment.";
}

export function WaitlistForm() {
  const [status, setStatus] = useState<Status>({ kind: "idle" });
  const [devices, setDevices] = useState<Device[]>([]);

  const result = useRef<HTMLDivElement>(null);
  const emailInput = useRef<HTMLInputElement>(null);
  const consentInput = useRef<HTMLInputElement>(null);
  const repeat = useRef(false);

  useEffect(() => {
    if (status.kind === "done") result.current?.focus();
    if (status.kind === "error") {
      if (status.field === "email") emailInput.current?.focus();
      if (status.field === "consent") consentInput.current?.focus();
    }
    if (status.kind === "idle" && repeat.current) {
      emailInput.current?.focus();
      repeat.current = false;
    }
  }, [status]);

  const toggle = (id: Device) =>
    setDevices(d => (d.includes(id) ? d.filter(x => x !== id) : [...d, id]));

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (status.kind === "sending") return;
    const form = e.currentTarget;
    const data = new FormData(form);
    const text = (k: string) => String(data.get(k) ?? "").trim() || null;
    const email = text("email") ?? "";
    setStatus({ kind: "sending" });
    try {
      const res = await fetch("/api/waitlist", {
        method: "POST",
        signal: AbortSignal.timeout(15000),
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          email,
          name: text("name"),
          handle: text("handle"),
          style_text: text("style_text"),
          wants_testing: data.get("wants_testing") === "on",
          devices,
          consent: data.get("consent") === "on",
          source: sourceTag(),
          website: text("website"),
        }),
      });
      const body = await res.json().catch(() => null);
      if (!res.ok || body?.ok !== true) {
        const field = res.status === 422 && Array.isArray(body?.detail) ? body.detail[0]?.loc?.at(-1) : undefined;
        setStatus({ kind: "error", message: errorMessage(res.status, body?.detail), field });
        return;
      }
      setStatus({ kind: "done", email });
    } catch {
      setStatus({ kind: "error", message: "We couldn't reach the server. Check your connection and try again." });
    }
  }

  if (status.kind === "done") {
    return (
      <div className="form-done signup-done" role="status" tabIndex={-1} ref={result}>
        <p className="kicker">You're on the list</p>
        <p className="done-title">Thank you. We'll be in touch.</p>
        <p className="done-body">
          We've saved <strong>{status.email}</strong>. When a testing place opens up, the invite comes to that address.
          Signed up before? We've just updated your details.
        </p>
        <button type="button" className="link-btn signup-link" onClick={() => {
          repeat.current = true;
          setDevices([]);
          setStatus({ kind: "idle" });
        }}>
          Sign up another email
        </button>
      </div>
    );
  }

  const sending = status.kind === "sending";
  const invalid = status.kind === "error" ? status.field : undefined;
  return (
    <form className="form signup-form" onSubmit={submit} aria-busy={sending}
      onChange={() => { if (invalid) setStatus({ kind: "idle" }); }}>
      <div className="field signup-field">
        <label htmlFor="wl-email">Email <span className="req">required</span></label>
        <input ref={emailInput} aria-invalid={invalid === "email"}
          aria-describedby={invalid === "email" ? "wl-error" : undefined}
          id="wl-email" name="email" type="email" inputMode="email" autoComplete="email" required maxLength={254} placeholder="you@example.com" />
      </div>
      <details className="optional-fields">
        <summary>More about you (optional)</summary>
        <div className="field-row signup-field-row">
          <div className="field signup-field">
            <label htmlFor="wl-name">First name</label>
            <input id="wl-name" name="name" type="text" autoComplete="given-name" maxLength={80} />
          </div>
          <div className="field signup-field">
            <label htmlFor="wl-handle">Instagram or TikTok</label>
            <input id="wl-handle" name="handle" type="text" autoComplete="off" autoCapitalize="none" spellCheck={false} maxLength={64} placeholder="@handle" />
          </div>
        </div>
        <div className="field signup-field">
          <label htmlFor="wl-style">Describe your style in a few words</label>
          <input id="wl-style" name="style_text" type="text" maxLength={280} placeholder="e.g. gorpcore but city-friendly" />
        </div>

        <fieldset className="field devices signup-field">
          <legend>Which phone do you use?</legend>
          <div className="chips device-options">
            {DEVICES.map(d => (
              <label key={d.id} className="chip device-chip">
                <input type="checkbox" checked={devices.includes(d.id)} onChange={() => toggle(d.id)} />
                <span>{d.label}</span>
              </label>
            ))}
          </div>
        </fieldset>
      </details>
      <label className="check consent-line">
        <input type="checkbox" name="wants_testing" defaultChecked />
        <span>I want to test the app early</span>
      </label>
      <label className="check consent-line">
        <input ref={consentInput} type="checkbox" name="consent" required
          aria-invalid={invalid === "consent"} aria-describedby={invalid === "consent" ? "wl-error" : undefined} />
        <span>
          I agree to Quenya storing these details to contact me about the waitlist and testing, as described in the{" "}
          <a href="/privacy">privacy notice</a>. <span className="req">required</span>
        </span>
      </label>

      <div className="hp" aria-hidden="true">
        <label htmlFor="wl-website">Website</label>
        <input id="wl-website" name="website" type="text" tabIndex={-1} autoComplete="off" />
      </div>

      {status.kind === "error" && (
        <p id="wl-error" className="form-error" role="alert">{status.message}</p>
      )}
      <button className="btn signup-submit" type="submit" disabled={sending}>
        {sending ? "Saving…" : "Join the waitlist"}
      </button>
      <p className="form-note">Only waitlist and testing emails. You can ask us to delete your details at any time.</p>
    </form>
  );
}
