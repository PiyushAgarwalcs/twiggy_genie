"use client";

import { FormEvent, useEffect, useState } from "react";

import {
  ChatMessage,
  ChatPreview,
  streamChat,
  getLatestConversation,
} from "@/lib/api";

type Props = { onCartChange: () => Promise<void> };

export function ChatPanel({ onCartChange }: Props) {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [draft, setDraft] = useState("");
  const [preview, setPreview] = useState<ChatPreview | null>(null);
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    getLatestConversation()
      .then((result) => setMessages(result.messages))
      .catch(() => setError("We couldn't restore your conversation."))
      .finally(() => setLoading(false));
  }, []);

  async function sendMessage(text: string) {
    if (!text.trim() || busy) return;
    setError("");
    setPreview(null);
    setMessages((rows) => [...rows, { role: "user", content: text }]);
    setDraft("");
    setBusy(true);
    let assistant = "";
    let trace: ChatMessage["tool_trace"] = [];
    let cartChanged = false;
    try {
      await streamChat(text, (type, data) => {
        if (type === "message") {
          assistant = String(data.text ?? "");
          trace = Array.isArray(data.tool_trace)
            ? (data.tool_trace as ChatMessage["tool_trace"])
            : [];
          setMessages((rows) => [
            ...rows,
            { role: "assistant", content: assistant, tool_trace: trace },
          ]);
        } else if (type === "preview") {
          setPreview(data as unknown as ChatPreview);
        } else if (type === "cart") {
          cartChanged = true;
        } else if (type === "error") {
          throw new Error(
            String(data.message ?? "Genie couldn't finish that request."),
          );
        }
      });
    } catch (sendError) {
      const message =
        sendError instanceof Error
          ? sendError.message
          : "The message could not be sent.";
      setError(message);
      setMessages((rows) => [...rows, { role: "assistant", content: message }]);
    } finally {
      setBusy(false);
      if (cartChanged) await onCartChange();
    }
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void sendMessage(draft);
  }

  return (
    <section className="chat-panel" aria-label="Chat with Genie">
      <div className="chat-heading">
        <div>
          <p className="eyebrow">Your meal, sorted</p>
          <h1>Chat with Genie</h1>
        </div>
      </div>
      <div className="chat-messages" aria-live="polite" aria-busy={busy}>
        {loading ? (
          <p className="empty-state">Loading your conversation…</p>
        ) : messages.length === 0 ? (
          <p className="empty-state">Tell Genie what you feel like eating.</p>
        ) : (
          messages.map((message, index) => (
            <article
              className={`chat-bubble ${message.role}`}
              key={`${index}-${message.content}`}
            >
              <p>{message.content}</p>
              {message.tool_trace?.length ? (
                <details className="tool-trace">
                  <summary>
                    Used{" "}
                    {message.tool_trace.map((item) => item.name).join(", ")}
                  </summary>
                  {message.tool_trace.map((item, i) => (
                    <pre key={i}>{JSON.stringify(item, null, 2)}</pre>
                  ))}
                </details>
              ) : null}
            </article>
          ))
        )}
        {busy && (
          <p className="typing-state" role="status">
            Genie is thinking…
          </p>
        )}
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
          <p className="field-hint">
            ETA {preview.eta_minutes} min · Preview expires{" "}
            {new Date(preview.expires_at).toLocaleTimeString()}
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
        <textarea
          id="chat-message"
          onChange={(event) => setDraft(event.target.value)}
          placeholder="What would you like to eat?"
          rows={2}
          value={draft}
        />
        <button
          className="primary-button"
          disabled={busy || !draft.trim()}
          type="submit"
        >
          {busy ? "Sending…" : "Send"}
        </button>
      </form>
    </section>
  );
}
