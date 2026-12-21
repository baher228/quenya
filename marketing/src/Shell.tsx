import type { ReactNode } from "react";

export const CONTACT_EMAIL = "hello@quenya.co.uk";

export function Header({ home = true }: { home?: boolean }) {
  return (
    <header className="site-header">
      <div className="header-row">
        <a className="wordmark-small" href="/" aria-label="Quenya home">
          <span className="brand-name">Quenya</span>
        </a>
        <nav className="top-nav" aria-label="Primary">
          <a href={home ? "#faq" : "/#faq"}>Questions</a>
          <a className="top-cta" href={home ? "#waitlist" : "/#waitlist"}>Join the waitlist</a>
        </nav>
      </div>
    </header>
  );
}

export function Footer() {
  return (
    <footer className="colophon page-width">
      <div className="colophon-line">
        <a className="wordmark-small" href="/" aria-label="Quenya home">Quenya</a>
        <a href="#top">Back to top ↑</a>
      </div>
      <div className="colophon-line">
        <span>© Quenya {new Date().getFullYear()} · London</span>
        <nav aria-label="Footer">
          <a href={`mailto:${CONTACT_EMAIL}`}>{CONTACT_EMAIL}</a>
          <a href="/privacy">Privacy</a>
        </nav>
      </div>
    </footer>
  );
}

export function Page({ children, home }: { children: ReactNode; home?: boolean }) {
  return (
    <>
      <div id="top" />
      <a className="skip" href="#main">Skip to content</a>
      <Header home={home} />
      <main id="main">{children}</main>
      <Footer />
    </>
  );
}
