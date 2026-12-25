"use client";

import { CartData, RestaurantResult } from "@/lib/api";

export function DishCards({
  restaurants,
  cart,
  pending,
  onAdd,
  onRemove,
}: {
  restaurants: RestaurantResult[];
  cart: CartData | null;
  pending: boolean;
  onAdd: (id: string) => void;
  onRemove: (id: string) => void;
}) {
  return (
    <div className="dish-grid" aria-label="Catalog results">
      {restaurants.flatMap((restaurant) =>
        restaurant.dishes.map((dish) => {
          const quantity =
            cart?.items.find((item) => item.dish_id === dish.id)?.quantity ?? 0;
          return (
            <article className="dish-card" key={dish.id}>
              <div className="dish-card-heading">
                <p className="dish-restaurant">{restaurant.name}</p>
                <span className="dish-location">{restaurant.city}</span>
              </div>
              <h3>{dish.name}</h3>
              <div className="dish-tags">
                <span
                  className={
                    dish.veg_type === "veg"
                      ? "diet-tag vegetarian-tag"
                      : "diet-tag"
                  }
                >
                  <span aria-hidden="true">
                    {dish.veg_type === "veg" ? "●" : "◆"}
                  </span>
                  {dish.veg_type === "veg" ? "Vegetarian" : dish.veg_type}
                </span>
                <span>Spice · {dish.spice_level}/5</span>
                {dish.jain_friendly && <span>Jain friendly</span>}
              </div>
              <div className="dish-card-meta">
                <span>About {dish.eta_minutes} min</span>
                {dish.allergens.length > 0 && (
                  <span>Contains {dish.allergens.join(", ")}</span>
                )}
              </div>
              {!dish.allowed && (
                <p className="dish-unavailable">
                  Unavailable{dish.reason ? ` · ${dish.reason}` : ""}
                </p>
              )}
              <div className="dish-actions">
                <strong>₹{dish.price}</strong>
                {quantity > 0 ? (
                  <div className="dish-in-cart">
                    <span aria-label={`${quantity} in cart`}>
                      In cart · {quantity}
                    </span>
                    <button
                      className="secondary-button"
                      disabled={pending}
                      onClick={() => onRemove(dish.id)}
                      type="button"
                    >
                      Remove
                    </button>
                  </div>
                ) : (
                  <button
                    className="primary-button"
                    disabled={pending || !dish.allowed}
                    onClick={() => onAdd(dish.id)}
                    type="button"
                  >
                    {pending
                      ? "Updating…"
                      : dish.allowed
                        ? "+ Add"
                        : "Unavailable"}
                  </button>
                )}
              </div>
            </article>
          );
        }),
      )}
    </div>
  );
}
