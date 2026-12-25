"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";

import { CartPanel } from "@/components/CartPanel";
import { ChatPanel } from "@/components/ChatPanel";
import { OrderTracker } from "@/components/OrderTracker";
import {
  CartData,
  clearToken,
  Diet,
  getCart,
  getOptions,
  getProfile,
  getToken,
  updateCartItem,
  updateProfile,
  UserProfile,
} from "@/lib/api";

export default function Home() {
  const router = useRouter();
  const [cart, setCart] = useState<CartData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [tab, setTab] = useState<"chat" | "cart">("chat");
  const [cartPending, setCartPending] = useState(false);
  const [profile, setProfile] = useState<UserProfile | null>(null);
  const [cities, setCities] = useState<string[]>([]);
  const [searchCity, setSearchCity] = useState("");
  const [foodScope, setFoodScope] = useState<"veg" | "all" | "">("");
  const [preferencesDirty, setPreferencesDirty] = useState(false);
  const [preferencesSaving, setPreferencesSaving] = useState(false);
  const [preferencesLoading, setPreferencesLoading] = useState(true);
  const [preferencesError, setPreferencesError] = useState("");
  const [preferencesNotice, setPreferencesNotice] = useState("");
  const mutation = useRef(false);
  const refreshCart = useCallback(async () => {
    try {
      const refreshed = await getCart();
      setCart((current) =>
        current && current.version > refreshed.version ? current : refreshed,
      );
      setError("");
    } catch (loadError: unknown) {
      setError(
        loadError instanceof Error
          ? loadError.message
          : "Couldn't load your cart.",
      );
    } finally {
      setLoading(false);
    }
  }, []);
  async function changeCart(id: string, mode: "set" | "remove", quantity = 1) {
    if (mutation.current) return;
    mutation.current = true;
    setCartPending(true);
    setError("");
    try {
      const updated = await updateCartItem(id, quantity, mode);
      setCart((current) =>
        current && current.version > updated.version ? current : updated,
      );
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Couldn't update your cart.",
      );
    } finally {
      mutation.current = false;
      setCartPending(false);
    }
  }
  useEffect(() => {
    if (!getToken()) {
      router.replace("/login");
      return;
    }
    let active = true;
    Promise.all([getProfile(), getOptions()])
      .then(([savedProfile, options]) => {
        if (!active) return;
        setProfile(savedProfile);
        setCities(options.cities);
        setSearchCity(savedProfile.city ?? "");
        setFoodScope(
          savedProfile.diet === "veg" || savedProfile.diet === "jain"
            ? "veg"
            : savedProfile.diet === "nonveg"
              ? "all"
              : "",
        );
      })
      .catch((loadError: unknown) => {
        if (active) {
          setPreferencesError(
            loadError instanceof Error
              ? loadError.message
              : "Couldn't load search preferences.",
          );
        }
      })
      .finally(() => {
        if (active) setPreferencesLoading(false);
      });
    const timer = window.setTimeout(() => void refreshCart(), 0);
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [refreshCart, router]);

  async function saveSearchPreferences() {
    if (!profile || !searchCity || !foodScope || preferencesSaving) return;
    setPreferencesSaving(true);
    setPreferencesError("");
    setPreferencesNotice("");
    try {
      const saved = await updateProfile({
        address: profile.address ?? "",
        city: searchCity,
        diet: (foodScope === "veg" ? "veg" : "nonveg") as Diet,
        allergens: profile.allergens,
        budget: profile.budget === null ? null : String(profile.budget),
      });
      setProfile(saved);
      setSearchCity(saved.city ?? "");
      setFoodScope(saved.diet === "veg" ? "veg" : "all");
      setPreferencesDirty(false);
      setPreferencesNotice(
        "Saved. Every chat now uses these search preferences.",
      );
    } catch (saveError: unknown) {
      setPreferencesError(
        saveError instanceof Error
          ? saveError.message
          : "Couldn't save search preferences.",
      );
    } finally {
      setPreferencesSaving(false);
    }
  }
  function logout() {
    clearToken();
    router.replace("/login");
  }
  if (!getToken())
    return (
      <main className="chat-app-shell">
        <p className="loading-state">Opening your chat…</p>
      </main>
    );
  return (
    <main className="chat-app-shell">
      <header className="app-header">
        <Link className="brand-link" href="/">
          Twiggy Genie
        </Link>
        <nav className="header-actions" aria-label="Account navigation">
          <Link className="text-link" href="/profile">
            Profile
          </Link>
          <button className="text-button" onClick={logout} type="button">
            Log out
          </button>
        </nav>
      </header>
      <section className="search-preferences" aria-label="Search preferences">
        <div className="search-preferences-copy">
          <p className="eyebrow">Search preferences</p>
          <p>Used for every search across all chats.</p>
        </div>
        {preferencesLoading ? (
          <p className="field-hint">Loading preferences…</p>
        ) : (
          <>
            <label>
              <span>Your city</span>
              <select
                disabled={preferencesSaving}
                onChange={(event) => {
                  setSearchCity(event.target.value);
                  setPreferencesDirty(true);
                  setPreferencesError("");
                  setPreferencesNotice("");
                }}
                value={searchCity}
              >
                <option value="">Choose a city</option>
                {cities.map((city) => (
                  <option key={city} value={city}>
                    {city}
                  </option>
                ))}
              </select>
            </label>
            <label>
              <span>Food preference</span>
              <select
                disabled={preferencesSaving}
                onChange={(event) => {
                  setFoodScope(event.target.value as "veg" | "all" | "");
                  setPreferencesDirty(true);
                  setPreferencesError("");
                  setPreferencesNotice("");
                }}
                value={foodScope}
              >
                <option value="">Choose a preference</option>
                <option value="veg">Vegetarian only</option>
                <option value="all">All foods</option>
              </select>
            </label>
            <button
              className="primary-button preference-save"
              disabled={
                !searchCity ||
                !foodScope ||
                !preferencesDirty ||
                preferencesSaving
              }
              onClick={() => void saveSearchPreferences()}
              type="button"
            >
              {preferencesSaving ? "Saving…" : "Save preferences"}
            </button>
          </>
        )}
        {preferencesError && (
          <p className="form-message error-message" role="alert">
            {preferencesError}
          </p>
        )}
        {preferencesNotice && (
          <p className="form-message success-message" role="status">
            {preferencesNotice}
          </p>
        )}
      </section>
      {!preferencesLoading &&
        (!profile?.city || !foodScope || preferencesDirty) && (
          <div className="preference-required" role="status">
            {preferencesDirty
              ? "Save your changes before starting a search."
              : "Choose your city and food preference above to start searching."}
          </div>
        )}
      <div className="mobile-tabs" role="tablist" aria-label="Chat and cart">
        <button
          aria-selected={tab === "chat"}
          className={tab === "chat" ? "active" : ""}
          onClick={() => setTab("chat")}
          role="tab"
          type="button"
        >
          Chat
        </button>
        <button
          aria-selected={tab === "cart"}
          className={tab === "cart" ? "active" : ""}
          onClick={() => setTab("cart")}
          role="tab"
          type="button"
        >
          Cart{cart?.items.length ? ` (${cart.items.length})` : ""}
        </button>
      </div>
      <div className="app-columns">
        <div
          className={`chat-column ${tab === "chat" ? "tab-visible" : "tab-hidden"}`}
        >
          {!preferencesLoading &&
            profile?.city &&
            foodScope &&
            !preferencesDirty && (
              <ChatPanel
                cart={cart}
                cartPending={cartPending}
                city={profile.city}
                diet={profile.diet}
                onCartItem={changeCart}
                onCartChange={refreshCart}
              />
            )}
        </div>
        <aside
          className={`order-column ${tab === "cart" ? "tab-visible" : "tab-hidden"}`}
        >
          <CartPanel
            cart={cart}
            error={error}
            loading={loading}
            pending={cartPending}
            onChange={changeCart}
          />
          <OrderTracker />
        </aside>
      </div>
    </main>
  );
}
