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
    <footer className="colophon">
      <nav aria-label="Footer">
        <div>
          <a className="wordmark-small" href="/" aria-label="Quenya home">Quenya</a>
          <small>© {new Date().getFullYear()} Quenya, London</small>
        </div>
        <div>
          <a href="/#outfits">Explore outfits</a>
          <a href="/#faq">Questions</a>
          <a href="/#waitlist">Join the waitlist</a>
        </div>
        <div>
          <a href={`mailto:${CONTACT_EMAIL}`}>{CONTACT_EMAIL}</a>
          <a href="/privacy/">Privacy</a>
        </div>
        <a className="back-top" href="#top" aria-label="Back to top">↑</a>
      </nav>
      <img src="/fold-1100.webp" srcSet="/fold-1100.webp 1100w, /fold-2400.webp 2400w"
        sizes="(max-width: 750px) 170vw, 100vw" width="2400" height="480"
        loading="lazy" decoding="async" alt="" />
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
