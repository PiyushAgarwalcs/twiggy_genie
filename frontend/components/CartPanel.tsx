"use client";

import { CartData } from "@/lib/api";

export function CartPanel({
  cart,
  loading,
  error,
}: {
  cart: CartData | null;
  loading: boolean;
  error: string;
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
          {cart.restaurant_id && (
            <p className="field-hint">Restaurant {cart.restaurant_id}</p>
          )}
          <ul className="cart-lines">
            {cart.items.map((item) => (
              <li key={item.dish_id}>
                <div>
                  <strong>{item.name}</strong>
                  <small>
                    {item.quantity} × ₹{item.unit_price}
                  </small>
                </div>
                <strong>₹{item.line_total}</strong>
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
