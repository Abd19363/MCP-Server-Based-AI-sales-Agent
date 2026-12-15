"""Session-based Shopping Cart Service for conversational multi-item checkout."""

from __future__ import annotations

from typing import Any, Dict, List


class CartService:
    """In-memory multi-item shopping cart keyed by `session_id`."""

    def __init__(self) -> None:
        self._carts: Dict[str, List[Dict[str, Any]]] = {}

    def _get_items(self, session_id: str) -> List[Dict[str, Any]]:
        key = (session_id or "default").strip() or "default"
        return self._carts.setdefault(key, [])

    def view_cart(self, session_id: str = "default") -> Dict[str, Any]:
        items = list(self._get_items(session_id))
        total_items = sum(int(i["quantity"]) for i in items)
        subtotal = round(sum(float(i["price"]) * int(i["quantity"]) for i in items), 2)
        return {
            "session_id": (session_id or "default").strip() or "default",
            "items": items,
            "total_items": total_items,
            "subtotal": subtotal,
        }

    def add_item(
        self,
        *,
        session_id: str = "default",
        variant_id: int,
        sku: str,
        name: str,
        price: float,
        quantity: int = 1,
        available_stock: int | None = None,
        erp_product_id: int | None = None,
    ) -> Dict[str, Any]:
        if quantity <= 0:
            raise ValueError("Quantity must be at least 1.")

        items = self._get_items(session_id)
        existing = next(
            (i for i in items if i["variant_id"] == int(variant_id)),
            None,
        )
        new_qty = (int(existing["quantity"]) if existing else 0) + int(quantity)
        if available_stock is not None and new_qty > available_stock:
            raise ValueError(
                f"Insufficient stock for '{name}' (requested {new_qty}, available {available_stock})."
            )

        if existing:
            existing["quantity"] = new_qty
            existing["price"] = round(float(price), 2)
            if erp_product_id is not None:
                existing["erp_product_id"] = erp_product_id
        else:
            items.append(
                {
                    "variant_id": int(variant_id),
                    "sku": sku,
                    "name": name,
                    "price": round(float(price), 2),
                    "quantity": int(quantity),
                    "erp_product_id": erp_product_id,
                }
            )
        return self.view_cart(session_id)

    def update_item(
        self,
        *,
        session_id: str = "default",
        identifier: str | int,
        quantity: int,
        available_stock: int | None = None,
    ) -> Dict[str, Any]:
        if quantity < 0:
            raise ValueError("Quantity cannot be negative.")
        if quantity == 0:
            return self.remove_item(session_id=session_id, identifier=identifier)

        items = self._get_items(session_id)
        match = self._find_item(items, identifier)
        if not match:
            raise KeyError(f"Item '{identifier}' is not in the cart.")

        if available_stock is not None and quantity > available_stock:
            raise ValueError(
                f"Insufficient stock for '{match['name']}' (requested {quantity}, available {available_stock})."
            )

        match["quantity"] = int(quantity)
        return self.view_cart(session_id)

    def remove_item(
        self,
        *,
        session_id: str = "default",
        identifier: str | int,
    ) -> Dict[str, Any]:
        items = self._get_items(session_id)
        match = self._find_item(items, identifier)
        if not match:
            raise KeyError(f"Item '{identifier}' is not in the cart.")
        items.remove(match)
        return self.view_cart(session_id)

    def clear_cart(self, session_id: str = "default") -> Dict[str, Any]:
        key = (session_id or "default").strip() or "default"
        self._carts[key] = []
        return self.view_cart(key)

    @staticmethod
    def _find_item(items: List[Dict[str, Any]], identifier: str | int) -> Dict[str, Any] | None:
        raw = str(identifier).strip().lower()
        for item in items:
            if (
                str(item.get("variant_id")) == raw
                or (item.get("sku") or "").strip().lower() == raw
                or (item.get("name") or "").strip().lower() == raw
                or raw in (item.get("name") or "").strip().lower()
            ):
                return item
        return None


cart_service = CartService()

