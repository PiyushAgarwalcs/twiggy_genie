"use client";

import { CartData } from "@/lib/api";

export function CartPanel({
  cart,
  loading,
  error,
  pending,
  onChange,
}: {
  cart: CartData | null;
  loading: boolean;
  error: string;
  pending: boolean;
  onChange: (
    id: string,
    mode: "set" | "remove",
    quantity?: number,
  ) => Promise<void>;
}) {
  return (
    <section className="side-card" aria-label="Your cart">
      <div className="section-title">
        <h2>Your cart</h2>
        {cart && (
          <span>
            {cart.items.length} {cart.items.length === 1 ? "item" : "items"}
          </span>
        )}
      </div>
      {loading ? (
        <p className="empty-state">Loading cart…</p>
      ) : error ? (
        <p className="form-message error-message" role="alert">
          {error}
        </p>
      ) : !cart || cart.items.length === 0 ? (
        <p className="empty-state">
          Your cart is empty. Ask Genie to find something.
        </p>
      ) : (
        <>
          <ul className="cart-lines">
            {cart.items.map((item) => (
              <li className="cart-line" key={item.dish_id}>
                <div className="cart-item-details">
                  <div className="cart-item-heading">
                    <div className="cart-item-copy">
                      <strong className="cart-item-name" title={item.name}>
                        {item.name}
                      </strong>
                      <small>
                        {item.quantity} × ₹{item.unit_price} each
                      </small>
                    </div>
                    <strong className="cart-item-price">
                      ₹{item.line_total}
                    </strong>
                  </div>
                  <div className="cart-item-actions">
                    <div
                      className="quantity-controls"
                      role="group"
                      aria-label={`Quantity for ${item.name}`}
                    >
                      <button
                        type="button"
                        disabled={pending || item.quantity <= 1}
                        aria-label={`Decrease ${item.name} quantity`}
                        onClick={() =>
                          void onChange(item.dish_id, "set", item.quantity - 1)
                        }
                      >
                        −
                      </button>
                      <span aria-live="polite">{item.quantity}</span>
                      <button
                        type="button"
                        disabled={pending || item.quantity >= 20}
                        aria-label={`Increase ${item.name} quantity`}
                        onClick={() =>
                          void onChange(item.dish_id, "set", item.quantity + 1)
                        }
                      >
                        +
                      </button>
                    </div>
                    <button
                      type="button"
                      className="cart-remove"
                      disabled={pending}
                      onClick={() => void onChange(item.dish_id, "remove")}
                    >
                      Remove
                    </button>
                  </div>
                </div>
              </li>
            ))}
          </ul>
          <div className="cart-total">
            <span>Total</span>
            <strong>₹{cart.total}</strong>
          </div>
          {cart.eta_minutes !== null && (
            <p className="field-hint">
              Estimated delivery: {cart.eta_minutes} min
              {cart.eta_is_estimate ? " (estimate)" : ""}
            </p>
          )}
          {Object.keys(cart.request_limits).length > 0 && (
            <details className="limit-details">
              <summary>Limits in force</summary>
              <pre>{JSON.stringify(cart.request_limits, null, 2)}</pre>
            </details>
          )}
        </>
      )}
    </section>
  );
}
