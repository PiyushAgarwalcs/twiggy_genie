"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";

import { CartPanel } from "@/components/CartPanel";
import { ChatPanel } from "@/components/ChatPanel";
import { OrderTracker } from "@/components/OrderTracker";
import { CartData, clearToken, getCart, getToken, updateCartItem } from "@/lib/api";

export default function Home() {
  const router = useRouter();
  const [cart, setCart] = useState<CartData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [tab, setTab] = useState<"chat" | "cart">("chat");
  const [cartPending, setCartPending] = useState(false);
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
      setCart((current) => current && current.version > updated.version ? current : updated);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Couldn't update your cart.");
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
    const timer = window.setTimeout(() => void refreshCart(), 0);
    return () => window.clearTimeout(timer);
  }, [refreshCart, router]);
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
          <ChatPanel cart={cart} cartPending={cartPending} onCartItem={changeCart} onCartChange={refreshCart} />
        </div>
        <aside
          className={`order-column ${tab === "cart" ? "tab-visible" : "tab-hidden"}`}
        >
          <CartPanel cart={cart} error={error} loading={loading} pending={cartPending} onChange={changeCart} />
          <OrderTracker />
        </aside>
      </div>
    </main>
  );
}
