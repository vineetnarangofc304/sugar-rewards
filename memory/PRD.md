# SUGAR Cosmetics Group Rewards — PRD (Powered by TagnPay)

## Original problem statement
Build an enterprise-grade, production-ready multi-brand loyalty platform "Sugar Cosmetics Group Rewards", Powered by TagnPay, with a strong DIY admin backend. Manage 3 brands (Brownsugar, TWACHA, SOGUUD) and 147 real workbook SKUs. Consumers scan QR, join via one shared WhatsApp number, earn base + scheme points, play scratch/spin games, redeem to UPI/bank, view passbook, give feedback. No mention of "Emergent" anywhere.

## Owner / personas
- Owner / TagnPay Super Admin: vineetnarangofc@gmail.com
- Roles: super_admin, group_admin, brand_manager, operations, finance, analyst, support (RBAC + brand scoping + financial masking for support).

## Architecture
- Backend: FastAPI (modular — core.py, seed.py, routes_auth/catalog/loyalty/ops.py), MongoDB (motor). Bearer-JWT auth.
- Frontend: React 19 + Tailwind + shadcn, violet TagnPay theme, Plus Jakarta Sans / DM Sans. Admin portal (left nav + brand selector) + mobile consumer WhatsApp simulator.
- Money as integer paise, points as integers (points_to_paise default 25). Timezone Asia/Kolkata.

## Implemented (2026-10-14 — MVP)
- Auth + RBAC with brand scoping; owner + demo team seeded; idempotent seeding.
- Real workbook import: 147 SKUs across 3 sheet layouts, header-name mapping, stable_key crosswalk, proposed codes (TWC-/SOG-), draft status, NULL points, 5 category-review flags, 128 missing codes surfaced. Idempotent re-import.
- Brands master (editable colors/welcome/active).
- Products/SKU master: filter/search/paginate, configure drawer (set reward points, approve code, assign category, activate with guard).
- QR management: draft batch create (frozen base reward version), activate, estimated liability; atomic single-winner claim; resolve/link-preview awards nothing; scan attempts captured.
- Loyalty engine: append-only ledger, brand balances, scheme evaluation (priority-based, multiplier on base only, budget reservation).
- Customers & passbook: directory, ledger drawer, audited manual adjustment (reason required).
- Schemes: CRUD + visual condition builder + simulator.
- Games: scratch & spin config (prob sum=100, per-customer cap), server-side result, one-entitlement-one-result, wallet credit on win.
- Feedback: distribution/average, submission, low-rating → support case.
- Campaigns: create, consent-filtered audience preview, send BLOCKED until WhatsApp configured.
- Redemptions & Payouts: reserve→processing payout, min enforced, finance reconcile (succeed finalizes once; fail releases once; terminal-state guard), sandbox provider balance shown as unavailable.
- Reports: registration, behaviour, fund_transfer, upi_transfer, gaming, feedback, scheme — all from DB.
- Team & Access, Settings/Integrations (statuses, wallet policy, pooled redemption off by default).
- WhatsApp Inbox page + full Consumer Simulator (scan→claim→game→UPI redeem→feedback) against real backend + AI help (Claude via Emergent key).
- Verified by testing agent (34/35 backend) + fixes applied; consumer journey clean (no 409/JS errors).

## Known limitations / live dependencies (sandbox)
- UPI/bank payout partner, WhatsApp/SMS/RCS providers are adapters/stubs — live actions require production credentials (visibly "Not configured").
- Campaign real sends, QR print-manifest export, and background QR generation are simplified.
- Pooled cross-brand redemption disabled pending client policy.

## Backlog / next (P1/P2)
- QR PDF/print manifest export + background generation for large batches.
- Real provider adapters (WhatsApp Business API, payout partner) behind existing interfaces.
- Audit log viewer UI; CSV exports with filter context + formula-injection guard.
- Scheme stacking option; game prize inventory; feedback AI sentiment tags.
