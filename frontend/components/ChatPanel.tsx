"use client";

import { FormEvent, KeyboardEvent, useEffect, useRef, useState } from "react";

import { DishCards } from "@/components/DishCards";
import {
  CartData,
  ChatMessage,
  ChatPreview,
  ConversationSummary,
  Diet,
  RestaurantResult,
  createConversation,
  deleteConversation,
  getConversation,
  listConversations,
  streamChat,
} from "@/lib/api";

function resultsFromTrace(
  message: ChatMessage,
  city: string,
  diet: Diet,
): RestaurantResult[] {
  for (const call of [...(message.tool_trace ?? [])].reverse()) {
    if (
      call.name !== "search_restaurants" &&
      call.name !== "get_menu" &&
      call.name !== "get_usual_order"
    )
      continue;
    const arguments_ =
      call.arguments && typeof call.arguments === "object"
        ? (call.arguments as Record<string, unknown>)
        : {};
    const raw = call.result as { result?: unknown } | undefined;
    const result =
      raw && !Array.isArray(raw) && "result" in raw ? raw.result : raw;
    const restaurants = Array.isArray(result)
      ? (result as RestaurantResult[])
      : result && typeof result === "object" && "dishes" in result
        ? [result as RestaurantResult]
        : [];
    const requestedDiet =
      typeof arguments_.diet === "string" ? arguments_.diet : diet;
    const effectiveDiet =
      diet === "jain" || requestedDiet === "jain"
        ? "jain"
        : diet === "veg" || requestedDiet === "veg"
          ? "veg"
          : diet === "eggetarian" || requestedDiet === "eggetarian"
            ? "eggetarian"
            : "nonveg";
    const allowedTypes =
      effectiveDiet === "veg" || effectiveDiet === "jain"
        ? ["veg"]
        : effectiveDiet === "eggetarian"
          ? ["veg", "egg"]
          : ["veg", "egg", "nonveg"];
    const maxPrice =
      arguments_.max_price === null || arguments_.max_price === undefined
        ? null
        : Number(arguments_.max_price);
    return restaurants
      .filter((restaurant) => restaurant.city === city)
      .map((restaurant) => ({
        ...restaurant,
        dishes: restaurant.dishes.filter(
          (dish) =>
            dish.allowed === true &&
            allowedTypes.includes(dish.veg_type) &&
            (effectiveDiet !== "jain" || dish.jain_friendly) &&
            (maxPrice === null ||
              !Number.isFinite(maxPrice) ||
              Number(dish.price) <= maxPrice),
        ),
      }))
      .filter((restaurant) => restaurant.dishes.length > 0);
  }
  return [];
}

function catalogResultIsStale(
  message: ChatMessage,
  city: string,
  diet: Diet,
): boolean {
  for (const call of [...(message.tool_trace ?? [])].reverse()) {
    if (
      call.name !== "search_restaurants" &&
      call.name !== "get_menu" &&
      call.name !== "get_usual_order"
    )
      continue;
    const arguments_ =
      call.arguments && typeof call.arguments === "object"
        ? (call.arguments as Record<string, unknown>)
        : {};
    if (typeof arguments_.city === "string" && arguments_.city !== city)
      return true;
    const requestedDiet = arguments_.diet;
    if (typeof requestedDiet === "string") {
      if (diet === "jain" && requestedDiet !== "jain") return true;
      if (diet === "veg" && requestedDiet !== "veg" && requestedDiet !== "jain")
        return true;
      if (
        diet === "eggetarian" &&
        !["veg", "jain", "eggetarian"].includes(requestedDiet)
      )
        return true;
    }
    return false;
  }
  return false;
}

function catalogResultHasItems(message: ChatMessage): boolean {
  for (const call of [...(message.tool_trace ?? [])].reverse()) {
    if (
      call.name !== "search_restaurants" &&
      call.name !== "get_menu" &&
      call.name !== "get_usual_order"
    )
      continue;
    const raw = call.result as { result?: unknown } | undefined;
    const result =
      raw && !Array.isArray(raw) && "result" in raw ? raw.result : raw;
    if (Array.isArray(result)) return result.length > 0;
    if (result && typeof result === "object" && "dishes" in result) {
      const dishes = (result as RestaurantResult).dishes;
      return Array.isArray(dishes) && dishes.length > 0;
    }
    return false;
  }
  return false;
}

export function ChatPanel({
  cart,
  cartPending,
  city,
  diet,
  onCartItem,
  onCartChange,
}: {
  cart: CartData | null;
  cartPending: boolean;
  city: string;
  diet: Diet;
  onCartItem: (id: string, mode: "set" | "remove") => Promise<void>;
  onCartChange: () => Promise<void>;
}) {
  const [chats, setChats] = useState<ConversationSummary[]>([]);
  const [active, setActive] = useState<number | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [draft, setDraft] = useState("");
  const [preview, setPreview] = useState<ChatPreview | null>(null);
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [historyOpen, setHistoryOpen] = useState(false);
  const [status, setStatus] = useState("");
  const [model, setModel] = useState("");
  const stream = useRef<AbortController | null>(null);
  const bottom = useRef<HTMLDivElement>(null);
  const composerInput = useRef<HTMLTextAreaElement>(null);

  async function openChat(id: number) {
    stream.current?.abort();
    stream.current = null;
    setBusy(false);
    setLoading(true);
    setError("");
    setPreview(null);
    try {
      const chat = await getConversation(id);
      setActive(id);
      setMessages(chat.messages);
      setDraft("");
      setHistoryOpen(false);
      sessionStorage.setItem("twiggy_active_chat", String(id));
    } catch {
      setError("Couldn't open that chat.");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    let mounted = true;
    listConversations()
      .then(async (items) => {
        if (!mounted) return;
        setChats(items);
        const saved = Number(sessionStorage.getItem("twiggy_active_chat"));
        const selected = items.find((item) => item.id === saved) ?? items[0];
        if (selected) await openChat(selected.id);
      })
      .catch(() => {
        if (mounted) setError("Couldn't load chat history.");
      })
      .finally(() => {
        if (mounted) setLoading(false);
      });
    return () => {
      mounted = false;
      stream.current?.abort();
    };
    // Initial load only. Chat changes are handled by explicit actions.
  }, []);

  async function newChat() {
    setError("");
    try {
      const chat = await createConversation();
      setChats((items) => [chat, ...items]);
      await openChat(chat.id);
    } catch {
      setError("Couldn't create a chat.");
    }
  }

  async function removeChat(id: number) {
    if (busy || !window.confirm("Delete this chat and its messages?")) return;
    try {
      await deleteConversation(id);
      const remaining = chats.filter((chat) => chat.id !== id);
      setChats(remaining);
      if (active === id) {
        setActive(null);
        setMessages([]);
        setPreview(null);
        sessionStorage.removeItem("twiggy_active_chat");
        if (remaining[0]) await openChat(remaining[0].id);
      }
    } catch {
      setError("Couldn't delete this chat.");
    }
  }

  async function sendMessage(text: string) {
    if (!text.trim() || busy) return;
    let id = active;
    if (id === null) {
      try {
        const chat = await createConversation();
        id = chat.id;
        setActive(id);
        setChats((items) => [chat, ...items]);
        sessionStorage.setItem("twiggy_active_chat", String(id));
      } catch {
        setError("Couldn't create a chat.");
        return;
      }
    }
    const controller = new AbortController();
    stream.current = controller;
    setError("");
    setPreview(null);
    setMessages((rows) => [
      ...rows,
      { role: "user", content: text },
      { role: "assistant", content: "" },
    ]);
    setDraft("");
    setBusy(true);
    setStatus("Thinking…");
    function updateLast(update: (message: ChatMessage) => ChatMessage) {
      setMessages((rows) => {
        const last = rows[rows.length - 1];
        if (!last || last.role !== "assistant") return rows;
        return [...rows.slice(0, -1), update(last)];
      });
    }
    try {
      await streamChat(
        text,
        (type, data) => {
          if (controller.signal.aborted) return;
          if (type === "text_delta")
            updateLast((m) => ({
              ...m,
              content: m.content + String(data.text ?? ""),
            }));
          if (type === "message")
            updateLast((m) => ({
              ...m,
              content: String(data.text ?? ""),
              tool_trace: Array.isArray(data.tool_trace)
                ? (data.tool_trace as ChatMessage["tool_trace"])
                : [],
            }));
          if (type === "results")
            updateLast((m) => ({
              ...m,
              tool_trace: [
                {
                  name:
                    typeof data.name === "string"
                      ? data.name
                      : "search_restaurants",
                  arguments: data.arguments,
                  result: data.restaurants,
                },
              ],
            }));
          if (type === "status") setStatus(String(data.text ?? "Thinking…"));
          if (type === "done" && typeof data.model === "string")
            setModel(data.model);
          if (type === "preview")
            setPreview((data.result ?? data) as ChatPreview);
          if (type === "cart" || type === "order") void onCartChange();
          if (type === "error")
            throw new Error(String(data.message ?? "Genie couldn't finish."));
        },
        id,
        controller.signal,
      );
      const updated = await listConversations();
      setChats(updated);
    } catch (err) {
      if (controller.signal.aborted) {
        updateLast((m) => ({
          ...m,
          content: m.content || "Response stopped.",
        }));
      } else {
        const message =
          err instanceof Error ? err.message : "The message could not be sent.";
        setError(message);
        updateLast((m) => ({ ...m, content: m.content || message }));
      }
    } finally {
      if (stream.current === controller) {
        stream.current = null;
        setBusy(false);
      }
    }
  }

  useEffect(() => {
    bottom.current?.scrollIntoView({ block: "nearest" });
  }, [messages]);

  useEffect(() => {
    const input = composerInput.current;
    if (!input) return;
    input.style.height = "auto";
    input.style.height = `${Math.min(input.scrollHeight, 180)}px`;
    input.style.overflowY = input.scrollHeight > 180 ? "auto" : "hidden";
  }, [draft]);

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void sendMessage(draft);
  }

  function handleComposerKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (
      event.key === "Enter" &&
      !event.shiftKey &&
      !event.nativeEvent.isComposing
    ) {
      event.preventDefault();
      if (draft.trim() && !busy) void sendMessage(draft);
    }
  }

  return (
    <section className="chat-workspace" aria-label="Chat with Genie">
      <aside
        className={`chat-sidebar ${historyOpen ? "history-open" : ""}`}
        aria-label="Chat history"
      >
        <button
          className="primary-button new-chat"
          type="button"
          onClick={() => void newChat()}
        >
          <span className="new-chat-icon" aria-hidden="true">
            +
          </span>
          <span>New chat</span>
        </button>
        <p className="sidebar-label">Recent chats</p>
        <div className="chat-list">
          {chats.map((chat) => (
            <div
              className={`chat-list-row ${active === chat.id ? "selected" : ""}`}
              key={chat.id}
            >
              <button
                type="button"
                className="chat-select"
                title={chat.title}
                onClick={() => void openChat(chat.id)}
              >
                {chat.title}
              </button>
              <button
                type="button"
                className="icon-action"
                aria-label={`Delete ${chat.title}`}
                disabled={busy}
                onClick={() => void removeChat(chat.id)}
              >
                ×
              </button>
            </div>
          ))}
          {!chats.length && (
            <p className="field-hint">Your chats will appear here.</p>
          )}
        </div>
      </aside>
      <section className="chat-panel">
        <div className="chat-heading">
          <div>
            <p className="eyebrow">Your meal, sorted</p>
            <h1>Chat with Genie</h1>
            {model && <p className="field-hint">Model · {model}</p>}
          </div>
          <div className="chat-header-actions">
            <button
              className="text-button history-toggle"
              onClick={() => setHistoryOpen(!historyOpen)}
              type="button"
            >
              History
            </button>
          </div>
        </div>
        <div className="chat-messages" aria-live="polite" aria-busy={busy}>
          {loading ? (
            <p className="empty-state">Loading chat…</p>
          ) : !messages.length ? (
            <div className="chat-welcome">
              <span className="welcome-mark" aria-hidden="true">
                ✳
              </span>
              <p className="eyebrow">A little inspiration</p>
              <h2>What sounds good?</h2>
              <p>
                Ask for a dish, set a budget, or explore what’s on the menu in{" "}
                {city}.
              </p>
              <div className="suggestion-list" aria-label="Suggested messages">
                <button
                  className="secondary-button"
                  type="button"
                  onClick={() => void sendMessage("Show me popular dishes")}
                >
                  Show popular dishes <span aria-hidden="true">↗</span>
                </button>
                <button
                  className="secondary-button"
                  type="button"
                  onClick={() =>
                    void sendMessage("Suggest something under ₹200")
                  }
                >
                  Find something under ₹200 <span aria-hidden="true">↗</span>
                </button>
              </div>
            </div>
          ) : (
            messages.map((message, index) => {
              const results = resultsFromTrace(message, city, diet);
              const hiddenByPreferences =
                results.length === 0 &&
                catalogResultHasItems(message) &&
                catalogResultIsStale(message, city, diet);
              return (
                <article className={`chat-bubble ${message.role}`} key={index}>
                  <span className="message-author">
                    {message.role === "user" ? "You" : "Genie"}
                  </span>
                  {message.content && (
                    <p>
                      {results.length
                        ? "Matching catalog dishes"
                        : hiddenByPreferences
                          ? "This older result does not match your current search preferences. Search again to refresh it."
                          : message.content}
                    </p>
                  )}
                  {results.length > 0 && (
                    <DishCards
                      restaurants={results}
                      cart={cart}
                      pending={cartPending}
                      onAdd={(id) => void onCartItem(id, "set")}
                      onRemove={(id) => void onCartItem(id, "remove")}
                    />
                  )}
                </article>
              );
            })
          )}
          {busy && (
            <p className="typing-state" role="status">
              {status || "Genie is working…"}
            </p>
          )}
          <div ref={bottom} />
        </div>
        {error && (
          <p className="form-message error-message" role="alert">
            {error}
          </p>
        )}
        {preview && (
          <section className="preview-card" aria-label="Order preview">
            <h2>Review your order</h2>
            <ul>
              {preview.items.map((item) => (
                <li key={item.dish_id}>
                  {item.quantity} × {item.name} <span>₹{item.line_total}</span>
                </li>
              ))}
            </ul>
            <p className="preview-total">
              Total <strong>₹{preview.total}</strong>
            </p>
            <button
              className="primary-button"
              disabled={busy}
              onClick={() => void sendMessage("yes")}
              type="button"
            >
              Yes, place order
            </button>
          </section>
        )}
        <form className="chat-composer" onSubmit={submit}>
          <label className="sr-only" htmlFor="chat-message">
            Message Genie
          </label>
          <div className="composer-input-shell">
            <textarea
              ref={composerInput}
              id="chat-message"
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              onKeyDown={handleComposerKeyDown}
              placeholder="Message Genie…"
              rows={1}
            />
            {busy ? (
              <button
                aria-label="Stop generating"
                className="composer-send stop-generation"
                type="button"
                onClick={() => stream.current?.abort()}
              >
                <span aria-hidden="true">■</span>
              </button>
            ) : (
              <button
                aria-label="Send message"
                className="composer-send"
                disabled={!draft.trim()}
                type="submit"
              >
                <span aria-hidden="true">↑</span>
              </button>
            )}
          </div>
        </form>
        <p className="composer-hint">
          Enter to send <span aria-hidden="true">·</span> Shift + Enter for a
          new line
        </p>
      </section>
    </section>
  );
}
