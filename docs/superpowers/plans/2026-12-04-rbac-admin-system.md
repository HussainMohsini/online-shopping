# RBAC & Administration — Implementation Plan

## Reality check

Most of the proposal already exists under `/manage/` with Django Groups/Permissions (`Administrators`), order FSM services, product/category CRUD (toggle, not hard-delete), customer activate/deactivate, and storefront ownership checks.

**Do not replace** the order FSM (`PENDING_PAYMENT → PAID → CONFIRMED → DELIVERED → COMPLETED` / `CANCELLED` / `REFUNDED`) with “Pending → Processing → Shipped → Delivered”. Map dashboard labels onto existing states.

## Gaps to close

1. **Auth UX:** staff → `/manage/` on login; password reset; admin-focused nav chrome
2. **Dashboard:** richer stats (totals, recent orders/customers, activity), simple CSS charts
3. **Catalog:** `is_featured`, category image, safe product/category delete
4. **Customers:** detail page + order history (no passwords)
5. **Inventory:** dedicated section + `StockAdjustment` audit
6. **Reports:** date-range sales/orders/top products + CSV
7. **Settings:** `ShopSettings` singleton (name, contact, low-stock, etc.)
8. **Audit:** `AdminActionLog` for dashboard mutations
9. **Addresses:** `DeliveryAddress` book on profile/checkout (optional if time)
10. **Tests:** auth redirects, 403s, new features, regression

## Non-goals

- Second auth system
- Breaking payments/cart/checkout
- Deleting existing DB rows on migrate
- Replacing FSM event alphabet

## Approach

Extend models with migrations; add dashboard routes/templates matching existing patterns (`staff_permission_required`, forms, pagination); log via a small `dashboard.audit` helper; TDD for new behavior; run full suite.
