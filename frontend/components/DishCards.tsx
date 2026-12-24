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
          const quantity = cart?.items.find((item) => item.dish_id === dish.id)?.quantity ?? 0;
          return (
            <article className="dish-card" key={dish.id}>
              <p className="dish-restaurant">{restaurant.name} · {restaurant.city}</p>
              <h3>{dish.name}</h3>
              <div className="dish-tags">
                <span>{dish.veg_type === "veg" ? "Vegetarian" : dish.veg_type}</span>
                <span>Spice {dish.spice_level}/5</span>
                {dish.jain_friendly && <span>Jain friendly</span>}
              </div>
              {dish.allergens.length > 0 && <p className="field-hint">Allergens · {dish.allergens.join(", ")}</p>}
              <p className="field-hint">Est. {dish.eta_minutes} min · Catalog listing</p>
              {!dish.allowed && <p className="field-hint">Unavailable · {dish.reason}</p>}
              <div className="dish-actions">
                <strong>₹{dish.price}</strong>
                {quantity > 0 ? (
                  <button className="secondary-button" disabled={pending} onClick={() => onRemove(dish.id)} type="button">Remove</button>
                ) : (
                  <button className="primary-button" disabled={pending || !dish.allowed} onClick={() => onAdd(dish.id)} type="button">+ Add</button>
                )}
              </div>
            </article>
          );
        }),
      )}
    </div>
  );
}
