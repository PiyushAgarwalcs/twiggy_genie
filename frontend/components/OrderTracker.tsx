"use client";

import { useEffect, useState } from "react";

import { getOrders, OrderData, streamOrderEvents } from "@/lib/api";

const statuses = [
  "PLACED",
  "ACCEPTED",
  "PREPARING",
  "OUT_FOR_DELIVERY",
  "DELIVERED",
];
const labels: Record<string, string> = {
  PLACED: "Placed",
  ACCEPTED: "Accepted",
  PREPARING: "Preparing",
  OUT_FOR_DELIVERY: "On the way",
  DELIVERED: "Delivered",
  CANCELLED: "Cancelled",
};

export function OrderTracker() {
  const [order, setOrder] = useState<OrderData | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let alive = true;
    const abort = new AbortController();
    getOrders()
      .then((orders) => {
        if (alive) setOrder(orders[0] ?? null);
      })
      .catch(() => {
        if (alive) setError("Couldn't load your orders.");
      });
    let retry: ReturnType<typeof setTimeout> | undefined;
    async function connect() {
      try {
        await streamOrderEvents((update) => {
          if (alive) {
            setError("");
            setOrder((current) =>
              !current || update.id >= current.id ? update : current,
            );
          }
        }, abort.signal);
      } catch {
        // Reconnect after a dropped stream while the tracker is mounted.
      }
      if (!alive) return;
      setError("Live updates disconnected. Reconnecting…");
      retry = setTimeout(() => void reconnect(), 5000);
    }
    async function reconnect() {
      try {
        const orders = await getOrders();
        if (alive) {
          setOrder(orders[0] ?? null);
          setError("");
        }
      } catch {
        // The next stream attempt can still recover the connection.
      }
      if (alive) void connect();
    }
    void connect();
    return () => {
      alive = false;
      if (retry) clearTimeout(retry);
      abort.abort();
    };
  }, []);
  return (
    <section className="side-card tracker-card" aria-label="Order tracker">
      <div className="section-title">
        <h2>Order tracker</h2>
        {order && <span>#{order.id}</span>}
      </div>
      {error && (
        <p className="field-hint" role="status">
          {error}
        </p>
      )}
      {!order ? (
        <p className="empty-state">
          No orders yet. Your next one will appear here.
        </p>
      ) : (
        <>
          <div className="tracker-summary">
            <p className="tracker-status">
              {labels[order.status] ?? order.status}
            </p>
            {order.eta_minutes !== undefined &&
              order.eta_minutes !== null &&
              order.status !== "DELIVERED" &&
              order.status !== "CANCELLED" && (
                <span className="tracker-eta">
                  About {order.eta_minutes} min
                </span>
              )}
          </div>
          {order.status === "CANCELLED" ? (
            <p className="field-hint">This order was cancelled.</p>
          ) : (
            <ol className="status-track" aria-label="Order progress">
              {statuses.map((status, index) => (
                <li
                  className={
                    statuses.indexOf(order.status) >= statuses.indexOf(status)
                      ? "complete"
                      : ""
                  }
                  key={status}
                  aria-current={order.status === status ? "step" : undefined}
                >
                  <span aria-hidden="true" />
                  <span className="status-label">{labels[status]}</span>
                  {index === statuses.indexOf(order.status) && (
                    <span className="current-status-label">Current</span>
                  )}
                </li>
              ))}
            </ol>
          )}
          <div className="tracker-order-detail">
            <span>Order total</span>
            <strong>₹{order.total}</strong>
          </div>
        </>
      )}
    </section>
  );
}
