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

## 2026-06 — Governing Doc points 1-5 (real Preview DB, iteration_3: 59/59 backend + all UI flows pass)
- P1 Overview: Points Issued KPI -> new customer-wise "Points Issued" report (scan/scheme/game/adjust; redeem_release excluded; total == Overview card). Members -> Registration list.
- P2 Add SKU: AddSkuModal (inline validation, busy lock, resets on cancel/reopen); backend strict types, MRP >=0 & <=2dp, points int 0-100000, per-brand name+code dedupe, unique index (brand_id, display_code) for manual SKUs.
- P3 QR export: full batch (no 10k cap), integrity check (rows == quantity else 409), X-Row-Count headers, serial_no/qr_payload/claim_message/sku_code columns, CSV formula guard, audit event.
- P4 Registration: name, mobile, city, earn/burn/balance (release nets out reserve), brands joined. **Registration-brand definition PENDING Vineet's answer** — shown as "Pending definition"; nothing chosen or backfilled.
- P5 All 8 report tabs customer-wise (behaviour, fund transfer, UPI, gaming, feedback, scheme) + client CSV export with filter/timestamp metadata. Support masking kept.
- Test data: TEST_QA_* SKUs and one DRAFT 1500-unit QR batch created by tests (not activated).

## Open
- Registration-brand provenance (awaiting client): options = first claimed QR brand / WhatsApp entry keyword / all brands with first-join dates.
- Brand selector not persisted across reload; report pagination for production volume.

## 2026-10-22 — Doc point 3 completed (QR images)
- GET /api/qr/batches/{id}/export-images: ZIP with one PNG QR per existing code (segno, 330px, ECC M) + manifest.csv; same integrity check / brand 403 / audit as CSV. UI "PNG" button per batch (qr-export-images-<id>). Verified 1500/1500 + 50/50 via curl & UI.

## 2026-11-23 — Doc points 6 & 7: Beauty Club WhatsApp bot (Karix) + Reward Catalogue (iteration_4: 15/15 backend, ~95% UI)
- Engine: backend/wa_bot.py (state machine), wa_texts.py (all doc messages in en/hi/mr/gu/ta), providers.py (Karix send, RazorpayX validate/payout/webhook sig), routes_wa.py.
- Karix: KARIX_API_KEY saved (LIVE, real sends verified). Inbound webhook /api/wa/karix/webhook/{token} (token in settings wa_bot); Karix must register this URL. KARIX_WEBHOOK_DN_ID optional (not set).
- RazorpayX: NOT configured -> UPI shows "Redemption temporarily unavailable". Needs RAZORPAYX_KEY_ID, RAZORPAYX_KEY_SECRET, RAZORPAYX_ACCOUNT_NUMBER, RAZORPAYX_WEBHOOK_SECRET; webhook /api/payouts/razorpayx/webhook.
- Admin: WhatsApp Bot page (Connection & Settings, Test Chat [no real sends/payouts], Conversations, Bot Messages editor per language). Rewards & Orders page (catalogue CRUD, dispatch/deliver/cancel with refund + member notification).
- QR codes now encode https://wa.me/918076181988?text=CLAIM%20<token>. Cron .emergent/crons.yml wa-reminders every 15 min (WEBHOOK_CRON_SECRET in backend/.env).
- Fixed after test: greeting/menu escapes mid-flow; START during registration re-prompts step; Re-enter UPI button.
## Open (from iteration_4)
- Scan-before-registration shows welcome after language pick (pending scan still credited); brand name duplication "Brownsugar Brown Sugar"; demo-order toasts say "member notified"; PATCH wa settings: validate reg_reminder_hours/booleans; Test Chat can touch real members/tokens if admin types them.

## 2026-11-23 — RazorpayX test mode connected
- RAZORPAYX_KEY_ID/SECRET (rzp_test) + ACCOUNT_NUMBER saved; RAZORPAYX_WEBHOOK_SECRET NOT set yet.
- Verified: VPA validation works (test mode returns valid for any VPA); test payout pout_U3ccEm1y8ySc0Y (Rs 1, ref bc-selftest-001, not linked to app data) QUEUED due to zero test balance.
- Added poll_payouts() fallback in cron (every 15 min) so payouts finalize + member notified even without webhook.
- Webhook URL for RazorpayX test: https://sugar-rewards-2.preview.emergentagent.com/api/payouts/razorpayx/webhook

## 2026-11-23 — Full RazorpayX test-mode UPI test (iteration_5: all flows pass)
- Test Chat now runs real RazorpayX TEST-mode validation + payouts when keys are rzp_test_ (member messages logged, not sent).
- Double-pay safeguards: reconcile on razorpayx payouts checks provider status first (409 if mismatch, uses real UTR); create-payout timeouts/5xx -> status 'unknown' (points stay reserved) resolved by poll via reference_id; clear 4xx -> failed + refund.
- Open: pout_U3cnlxxOGfEMOE marked failed in app before fix but still processing at RazorpayX -> user must FAIL it in RazorpayX dashboard. pout_U3ciOMiUAlY2Wg (app 39582e46) waiting for user to mark processed in dashboard to verify auto status check.
- Backlog: reversed-after-success handling; confirm dialog + provider/pout/UPI/TEST columns on Redemptions page; remove stale "sandbox" text; demo flag on test-chat redemptions; daily cap as real daily total.

## 2026-11-23 — WhatsApp go-live prep (iteration_6: 34/34 backend, 100% UI)
- display_brand_name setting (default "Brown Sugar", 2-40 chars); duplicate brand wording removed.
- Scan-before-registration message + Start Registration; pending scan auto-credited.
- upi_enabled toggle (default OFF) — RazorpayX LIVE keys saved but live payouts not activated (payout API 404 + test account number).
- Test Chat refuses real member numbers, only DEMO QR codes. Bot matches phones stored as 10-digit/91/+91.
- Removed "sandbox" wording from footer/Overview/Redemptions.
- Go-live steps: deploy; in PRODUCTION admin copy Karix webhook URL (prod DB has its own token) -> Karix; RazorpayX: activate live payouts, live account number, whitelist production egress IP, live webhook.
- Backlog: exclude demo records from Overview KPIs; queue multiple pending scans; normalise phone storage/unique index.

## 2026-12-12 — WhatsApp first-touch + Beauty Club agent (iteration_7: 14/15 -> fixed)
- WhatsApp now only: auto-register (WhatsApp profile name + mobile), credit scan, coupon code (db.coupons, prefix/offer/validity in bot settings), and "Open Beauty Club" cta_url button (text-link fallback). Any later WhatsApp message just returns a fresh link.
- Agent: public /club/<token> (db.agent_links, 30-day, new per scan) full-screen WhatsApp-style chat (ClubChat.jsx). APIs GET /api/club/{token}, POST /api/club/{token}/message. Same engine (channel "web"), language pick, salon+pin asked once (skippable), AI answers (claude-sonnet-5-5, facts-only prompt, last 8 turns memory, 20 AI answers/hour/member).
- Order/payout updates now posted into the agent history (incl. test orders with test flag).
- Admin: Rewards page coupons table; Connection settings for coupon + public app URL.
- Backlog: migrate half-registered old WhatsApp members on first touch; render *bold* in admin Test Chat; Rs 2-decimal formatting; T&C as link; mobile spacing; production needs republish + Karix inbound (MO) rule full URL.

## 2026-12-12 — Agent Home Card + Add to Home Screen
- /api/club/{token} and /message now return `summary` {balance, worth, latest coupon (status incl. expired), latest reward order}. HomeCard.jsx (collapsible) at top of ClubChat, refreshes after every reply.
- Install: /api/club/{token}/manifest.json (start_url /club/me?t=token, standalone, green theme), icons /club-icon-{180,192,512}.png. InstallPrompt.jsx: native install on Android/Chrome, Share→Add to Home Screen help on iPhone, "Not now" remembered on device. /club/me resumes the latest link saved on the device.
