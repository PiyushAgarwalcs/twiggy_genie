import Link from "next/link";

export default function Home() {
  return (
    <main className="home-shell">
      <header className="page-header">
        <Link className="brand-link" href="/">
          Twiggy Genie
        </Link>
        <nav aria-label="Account navigation" className="header-actions">
          <Link className="text-link" href="/profile">
            Profile
          </Link>
          <Link className="primary-button small-button" href="/login">
            Log in / Sign up
          </Link>
        </nav>
      </header>
      <section className="welcome-card">
        <p className="eyebrow">A little help with your next meal</p>
        <h1>Twiggy Genie</h1>
        <p className="muted-copy">Your food ordering assistant.</p>
        <Link className="primary-button" href="/login">
          Get started
        </Link>
      </section>
    </main>
  );
}
