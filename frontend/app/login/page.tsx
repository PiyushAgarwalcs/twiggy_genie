"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { FormEvent, useState } from "react";

import { login, saveToken, signup } from "@/lib/api";

type Mode = "login" | "signup";

export default function LoginPage() {
  const router = useRouter();
  const [mode, setMode] = useState<Mode>("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const result =
        mode === "signup"
          ? await signup(email.trim(), password)
          : await login(email.trim(), password);
      saveToken(result.token);
      router.replace("/");
    } catch (requestError) {
      setError(
        requestError instanceof Error
          ? requestError.message
          : "We couldn't sign you in. Please try again.",
      );
    } finally {
      setBusy(false);
    }
  }

  function changeMode(nextMode: Mode) {
    setMode(nextMode);
    setError("");
  }

  const signingUp = mode === "signup";

  return (
    <main className="auth-page">
      <section className="auth-card" aria-labelledby="auth-title">
        <Link className="brand-link" href="/">
          Twiggy Genie
        </Link>
        <p className="eyebrow">Your food, your way</p>
        <h1 id="auth-title">
          {signingUp ? "Create your account" : "Welcome back"}
        </h1>
        <p className="muted-copy">
          {signingUp
            ? "Set up your account to start planning a meal with Genie."
            : "Sign in to pick up where you left off."}
        </p>

        <div className="mode-switch" role="group" aria-label="Account mode">
          <button
            aria-pressed={!signingUp}
            className={!signingUp ? "mode-button selected" : "mode-button"}
            onClick={() => changeMode("login")}
            type="button"
          >
            Log in
          </button>
          <button
            aria-pressed={signingUp}
            className={signingUp ? "mode-button selected" : "mode-button"}
            onClick={() => changeMode("signup")}
            type="button"
          >
            Sign up
          </button>
        </div>

        <form className="stacked-form" onSubmit={handleSubmit}>
          <label htmlFor="email">Email</label>
          <input
            autoComplete="email"
            id="email"
            maxLength={320}
            onChange={(event) => setEmail(event.target.value)}
            required
            type="email"
            value={email}
          />

          <label htmlFor="password">Password</label>
          <input
            autoComplete={signingUp ? "new-password" : "current-password"}
            id="password"
            maxLength={128}
            minLength={signingUp ? 12 : 1}
            onChange={(event) => setPassword(event.target.value)}
            required
            type="password"
            value={password}
          />
          {signingUp && (
            <p className="field-hint">Use at least 12 characters.</p>
          )}

          {error && (
            <p
              className="form-message error-message"
              aria-live="polite"
              role="alert"
            >
              {error}
            </p>
          )}

          <button
            className="primary-button full-button"
            disabled={busy}
            type="submit"
          >
            {busy ? "Please wait…" : signingUp ? "Create account" : "Log in"}
          </button>
        </form>
        <p className="auth-footer">
          Need help? <Link href="/">Return to Twiggy Genie</Link>
        </p>
      </section>
    </main>
  );
}
