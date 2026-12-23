"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { FormEvent, useEffect, useState } from "react";

import {
  clearToken,
  createMcpToken,
  Diet,
  getToken,
  getOptions,
  getProfile,
  Options,
  updateProfile,
  UserProfile,
} from "@/lib/api";

type ProfileForm = {
  address: string;
  city: string;
  diet: Diet;
  allergens: string[];
  budget: string;
};

const EMPTY_PROFILE: ProfileForm = {
  address: "",
  city: "",
  diet: "nonveg",
  allergens: [],
  budget: "",
};

function profileForm(profile: UserProfile): ProfileForm {
  return {
    address: profile.address ?? "",
    city: profile.city ?? "",
    diet: profile.diet,
    allergens: profile.allergens,
    budget: profile.budget === null ? "" : String(profile.budget),
  };
}

export default function ProfilePage() {
  const router = useRouter();
  const [form, setForm] = useState<ProfileForm>(EMPTY_PROFILE);
  const [options, setOptions] = useState<Options | null>(null);
  const [email, setEmail] = useState("");
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [tokenBusy, setTokenBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [mcpToken, setMcpToken] = useState("");
  const [copyMessage, setCopyMessage] = useState("");

  useEffect(() => {
    let active = true;
    if (!getToken()) {
      router.replace("/login");
      return () => {
        active = false;
      };
    }
    Promise.all([getProfile(), getOptions()])
      .then(([profile, supported]) => {
        if (!active) return;
        setEmail(profile.email);
        setForm(profileForm(profile));
        setOptions(supported);
      })
      .catch((loadError: unknown) => {
        if (!active) return;
        setError(
          loadError instanceof Error
            ? loadError.message
            : "We couldn't load your profile. Please try again.",
        );
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [router]);

  function updateField<K extends keyof ProfileForm>(
    field: K,
    value: ProfileForm[K],
  ) {
    setForm((current) => ({ ...current, [field]: value }));
    setNotice("");
  }

  function toggleAllergen(allergen: string) {
    const selected = form.allergens.includes(allergen);
    updateField(
      "allergens",
      selected
        ? form.allergens.filter((item) => item !== allergen)
        : [...form.allergens, allergen],
    );
  }

  async function handleSave(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSaving(true);
    setError("");
    setNotice("");
    try {
      const saved = await updateProfile({
        address: form.address.trim(),
        city: form.city,
        diet: form.diet,
        allergens: form.allergens,
        budget: form.budget.trim() || null,
      });
      setForm(profileForm(saved));
      setNotice("Profile saved.");
    } catch (saveError) {
      setError(
        saveError instanceof Error
          ? saveError.message
          : "We couldn't save your profile. Please try again.",
      );
    } finally {
      setSaving(false);
    }
  }

  async function handleCreateToken() {
    setTokenBusy(true);
    setError("");
    setNotice("");
    setCopyMessage("");
    setMcpToken("");
    try {
      const result = await createMcpToken();
      setMcpToken(result.token);
    } catch (tokenError) {
      setError(
        tokenError instanceof Error
          ? tokenError.message
          : "We couldn't create an MCP token. Please try again.",
      );
    } finally {
      setTokenBusy(false);
    }
  }

  async function handleCopyToken() {
    try {
      await navigator.clipboard.writeText(mcpToken);
      setCopyMessage("Token copied.");
    } catch {
      setCopyMessage(
        "Copy wasn't available. Select the token and copy it manually.",
      );
    }
  }

  function handleLogout() {
    clearToken();
    router.replace("/login");
  }

  if (loading) {
    return (
      <main className="profile-shell" aria-busy="true">
        <p className="loading-state">Loading your profile…</p>
      </main>
    );
  }

  const emptyOptions =
    options === null ||
    options.cities.length === 0 ||
    options.diets.length === 0;

  return (
    <main className="profile-shell">
      <header className="page-header">
        <Link className="brand-link" href="/">
          Twiggy Genie
        </Link>
        <nav aria-label="Account navigation" className="header-actions">
          <Link className="text-link" href="/">
            Chat
          </Link>
          <button className="text-button" onClick={handleLogout} type="button">
            Log out
          </button>
        </nav>
      </header>

      <section className="profile-card" aria-labelledby="profile-title">
        <p className="eyebrow">Account settings</p>
        <h1 id="profile-title">Your profile</h1>
        {email && <p className="muted-copy">Signed in as {email}</p>}

        {error && (
          <p
            className="form-message error-message"
            aria-live="polite"
            role="alert"
          >
            {error}
          </p>
        )}
        {notice && (
          <p
            className="form-message success-message"
            aria-live="polite"
            role="status"
          >
            {notice}
          </p>
        )}

        {emptyOptions ? (
          <div className="empty-state" role="status">
            Profile options are unavailable right now. Please reload this page.
          </div>
        ) : (
          <form className="stacked-form profile-form" onSubmit={handleSave}>
            <label htmlFor="address">Delivery address</label>
            <textarea
              id="address"
              maxLength={500}
              onChange={(event) => updateField("address", event.target.value)}
              rows={3}
              value={form.address}
            />

            <label htmlFor="city">City</label>
            <select
              id="city"
              onChange={(event) => updateField("city", event.target.value)}
              required
              value={form.city}
            >
              <option disabled value="">
                Choose your city
              </option>
              {options?.cities.map((city) => (
                <option key={city} value={city}>
                  {city}
                </option>
              ))}
            </select>

            <label htmlFor="diet">Diet</label>
            <select
              id="diet"
              onChange={(event) =>
                updateField("diet", event.target.value as Diet)
              }
              value={form.diet}
            >
              {options?.diets.map((diet) => (
                <option key={diet} value={diet}>
                  {diet === "nonveg"
                    ? "Non-vegetarian"
                    : diet[0].toUpperCase() + diet.slice(1)}
                </option>
              ))}
            </select>

            <fieldset className="allergen-fieldset">
              <legend>Allergens to avoid</legend>
              {options?.allergens.length === 0 ? (
                <p className="empty-state">
                  No allergen options are available.
                </p>
              ) : (
                <div className="checkbox-grid">
                  {options?.allergens.map((allergen) => (
                    <label className="checkbox-label" key={allergen}>
                      <input
                        checked={form.allergens.includes(allergen)}
                        onChange={() => toggleAllergen(allergen)}
                        type="checkbox"
                        value={allergen}
                      />
                      <span>{allergen.replaceAll("_", " ")}</span>
                    </label>
                  ))}
                </div>
              )}
            </fieldset>

            <label htmlFor="budget">Default budget (₹)</label>
            <input
              id="budget"
              min="0"
              onChange={(event) => updateField("budget", event.target.value)}
              placeholder="No default budget"
              step="0.01"
              type="number"
              value={form.budget}
            />
            <p className="field-hint">
              Leave blank if you do not want a default budget.
            </p>

            <button className="primary-button" disabled={saving} type="submit">
              {saving ? "Saving…" : "Save profile"}
            </button>
          </form>
        )}
      </section>

      <section
        className="profile-card token-card"
        aria-labelledby="token-title"
      >
        <p className="eyebrow">For MCP clients</p>
        <h2 id="token-title">Create an MCP token</h2>
        <p className="muted-copy">
          The token is shown once. Copy it now; it will not be displayed again.
        </p>
        <button
          className="secondary-button"
          disabled={tokenBusy}
          onClick={handleCreateToken}
          type="button"
        >
          {tokenBusy ? "Creating…" : "Create MCP token"}
        </button>
        {mcpToken && (
          <div className="token-result">
            <label htmlFor="mcp-token">Your new token</label>
            <textarea id="mcp-token" readOnly rows={3} value={mcpToken} />
            <button
              className="secondary-button"
              onClick={handleCopyToken}
              type="button"
            >
              Copy token
            </button>
            {copyMessage && (
              <p aria-live="polite" className="field-hint" role="status">
                {copyMessage}
              </p>
            )}
            <p className="warning-copy">
              Keep this token private. It will not be shown after you leave this
              page.
            </p>
          </div>
        )}
      </section>
    </main>
  );
}
