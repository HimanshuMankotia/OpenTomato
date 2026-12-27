# 🍅 OpenTomato

[Live application](https://opentomato.vercel.app) · [Interactive API docs](https://opentomato.vercel.app/docs) · [OpenAPI JSON](https://opentomato.vercel.app/openapi.json) · [Architecture](ARCHITECTURE.md) · [Test results](docs/TEST_RESULTS.md)

## Start here

- **Automated evaluation.** Open the API docs and use `POST /api/eval/actors` to provision an isolated fleet. Use the returned bearer tokens and the signed payment request to run the delivery lifecycle. [API docs](https://opentomato.vercel.app/docs) · [Evaluator request examples](#evaluation-api-access)
- **Browser walkthrough.** Choose **Open judge demo** on the homepage. The sign-in page selects Admin. Choose **Use judge demo credentials**, then **Sign in** to run delivery, offer expiry, capacity and batching scenarios. The public demo account can only access the evaluation console. [Public judge demo](https://opentomato.vercel.app/live.html)
- **Customer menus.** Choose **Browse Menus** and sign in, or create a demo account from the sign-in page. The catalog opens on **All cities**. Search across all 20 kitchens or choose a city marker to see individual pickup pins. Checkout requires customer sign-in. [Browse Menus](https://opentomato.vercel.app/login.html?browse=menus) · [Create demo account](https://opentomato.vercel.app/login.html?create=1)

OpenTomato dispatches paid food orders to nearby riders. Every active offer reserves a real capacity slot in PostgreSQL. Customers see order changes, rider fixes and an estimated arrival time over Server-Sent Events.

[Open the live dispatch lab](https://opentomato.vercel.app/live.html) · [Watch the manual delivery flow](#try-a-delivery) · [Compare dispatch policies](https://opentomato.vercel.app/compare.html)

[Walkthrough questions](ARCHITECTURE.md#the-three-walkthrough-questions) · [Support and privacy](docs/interview/SUPPORT.md) · [Live UI](docs/interview/DEMO.md) · [Geography and failed runs](docs/DEPLOYMENT_GEOGRAPHY.md)

## Algorithm interview notes

Each answer links to the implementation and explains one decision, its cost and the failure cases.

[Nearest rider and locks](docs/interview/NEAREST_RIDER.md) | [Route feasibility](docs/interview/BATCHING.md) | [Bitmask matching](docs/interview/MATCHING.md) | [Surge prediction](docs/interview/SURGE.md) | [Overload](docs/interview/OVERLOAD.md) | [Private ETA](docs/interview/TRACKING.md) | [Comparative replay](docs/interview/REPLAY.md) | [Timeout recovery and pacing](docs/interview/TIMEOUTS.md) | [Backend query cost](docs/interview/BACKEND.md) | [GPS latency and repair](docs/interview/GPS.md) | [Checkout and READY](docs/interview/CHECKOUT.md)

## Inspect the dispatch decision

Open **Dispatch** for an order to inspect the last search radius, local waiting orders, free slots and elapsed kitchen, assignment and pickup times. For a confirmed pair, the rider can inspect both distance estimates and the percentage saved. Customers see only their own timing and whether a delivery comes first. The [bonus design and release guide](docs/BONUS.md) explains how to reproduce the result and how to deploy or roll back the policy.

## Sign in

Choose your role on the [sign-in page](https://opentomato.vercel.app/login.html). One self-service demo account opens Customer, Restaurant and Rider in its own test fleet. Use an unused demo email and a unique password of at least 12 characters. No email is sent, and there is no email verification or password reset. The private Admin dashboard still uses a provisioned account. Judges can use the public judge credentials for the evaluation console. The evaluator hooks still accept their documented bearer tokens and signed payment requests.

For a self-service delivery, select **Open my test kitchen** in Customer and order from **Dose & Co**. Confirm the test payment. Open Restaurant with the same demo login in another browser profile to accept and prepare that order. In a third profile, sign in as Rider and send a position near the pickup to receive the offer. The other 19 kitchens let you explore menus and place test orders. They do not have a restaurant operator in your fleet.

| Role | Workspace |
| --- | --- |
| Customer | Choose a configured kitchen, place a test order, pay, follow the live map and ETA, and ask support |
| Restaurant | Set the pickup point, accept a paid order and mark it ready |
| Rider | Share continuous device GPS or send one position, accept an offer and confirm pickup and delivery |
| Admin | Use the operations delay dashboard and the delivery console with four live scenarios, AI support and comparison replay |

The public judge console drives the real API with isolated evaluation actors. For paired demo devices, sign both devices in before opening the private rider link. A page reload clears an unfinished demo from browser memory. Account workspaces use the assigned test fleet and keep ordinary kitchen and rider actions in their own roles. Browser access tokens last ten minutes and stay in memory. The rotating refresh cookie expires after seven days. Logging out revokes its family.

To run sign-in locally, use `uv run python -m scripts.create_web_accounts PRIVATE_DIRECTORY`. Keep both files outside Git and share only the desired login privately. Set `WEB_ACCOUNTS` to the contents of the generated account manifest. Vercel stores it as a sensitive production environment variable. The browser regression scripts also need `OPENTOMATO_JUDGE_LOGINS` pointed at the private login file. Use a separate account manifest for local testing.

## Order from a demo kitchen

The [marketplace](https://opentomato.vercel.app/workspace.html) accepts self-service demo accounts and separately provisioned role accounts. Use separate devices or browser profiles for simultaneous logins. The public judge console offers four self-contained scenarios.

1. **Customer** • Choose Bengaluru, Delhi, Hyderabad or Mumbai, or search all 20 kitchens. Each city starts with five fictional businesses. Their menus, availability and pickup pins live in PostgreSQL. Search for a dish, select a pin or card and choose quantities. Tap the map for delivery or allow GPS. The demo serves a 15 km straight-line area per kitchen. Place the order and confirm the test payment under My deliveries.
2. **Restaurant** • Use that kitchen's login to see the paid ticket and the quantities. Accept it and mark it ready. Manage menu & availability controls dishes, whole-rupee prices and closure. Edit pickup pin sets the marker for future orders.
3. **Rider** • Share GPS near the kitchen with the tab visible. For a controlled test, Send a single position accepts coordinates and expires after 60 seconds. The in-app offer shows an expiry countdown and simulated pay. Accept within the server's 30-second window. Directions open Google Maps using the device's location. Confirm pickup to switch to the drop-off, then confirm delivery.
4. **Admin** • Open Operations for a paginated dashboard, order history, payments, assignments, current rider positions, event times and delays. Switch from marketplace orders to all fleets to include evaluator traffic. The public judge account has no dashboard access.

The catalog refreshes every 20 seconds. Visible rider inboxes check every 2.5 seconds. Customer, restaurant and dashboard views check every six seconds. Live customer tracking uses SSE. Rider alerts are in-page while the workspace is open. The simulated payout is ₹25 plus ₹8 per estimated kilometre from offer to pickup and pickup to destination, rounded to rupees, plus ₹15 for surge. Distances are straight-line estimates. The images are AI-generated illustrations of the food. Payments and payouts are simulations.

### Provision the catalog locally

After creating the base web accounts, run `uv run python -m scripts.kitchens PRIVATE_DIRECTORY/market` once in a new private directory outside Git. Set `KITCHENS_1` and `KITCHENS_2` to the contents of the two matching generated files in the same environment as `WEB_ACCOUNTS`. Keep the private `kitchens.txt` login list outside the repository. Run `uv run python -m scripts.migrate` and restart the app. Keep the same manifests on redeploy so IDs and edits persist. Existing custom test checkout is available separately when a legacy kitchen has saved a pickup point.

Use `GET /api/market/kitchens` for customer and restaurant catalogs, `POST /api/market/menu` for the signed-in kitchen, `GET /api/market/inbox` for role-specific tickets and offers, and `GET /api/market/monitor` for admin. Checkout uses the documented order endpoint with priced items and an idempotency key. To exercise five independent browser contexts on a fresh test catalog, set `OPENTOMATO_JUDGE_LOGINS` and `KITCHEN_LOGINS` to the respective private text file paths. Run `node tests/browser/market.cjs http://127.0.0.1:8000` after installing the browser dependencies. This creates a paid test order and simulates geolocation.

## Run a live demo

Sign in as admin and choose **Run live demo** on the homepage for one automated delivery. Visit the [lab](https://opentomato.vercel.app/live.html) directly to preview a scenario, change the pickup and press **Run demo**. Keep the page open. The lab runs on simulated positions and test payments. Expand **Engineering View** to inspect response codes, time to headers, queue decisions, SSE updates and checks against the final order history.

| Scenario | What to verify |
| --- | --- |
| Full delivery | Signed test payment, restaurant acceptance, queued dispatch, pickup, grounded support and live ETA updates before delivery |
| Offer timeout | Leave the first offer unanswered for its real 30-second window. The original claim must return 409 and the second rider must finish the delivery |
| Capacity race | Three concurrent READY requests, two distinct occupied slots, one waiting order and reassignment of the freed slot after the first delivery |
| Smart batch | Two accepted orders, a confirmed drop sequence, separate versus shared distance and both orders' remaining time margins at confirmation |

The lab rounds the network area hint to two decimal places or generates a labelled distance grid when unavailable. Test points are stored as evaluation data, so choose a public landmark. The browser generates actor actions and accelerated GPS inputs. The API calculates assignments, status, distances and ETA. Straight-line savings and time budgets are estimates. There is no road navigation or food safety prediction.

**Stop demo** aborts browser work. Already committed orders remain in their isolated fleet. **Run again** starts with fresh identities. Each run is limited to 150 seconds. [Interrupted requests](ARCHITECTURE.md#lost-demo-responses) have bounded recovery. An unconfirmed payment or fleet creation stops the run. Desktop and mobile browser checks are in [live.cjs](tests/browser/live.cjs). This small demonstration is separate from the [300-order benchmark](docs/BENCHMARKS.md).

## Try a delivery

Choose **How it works** for a four-step guide that creates no orders. For a GPS-free demo, select **New delivery** and **Try two sample stops in Bengaluru**. The pins are editable. Enter the total, follow the steps below and use **Send one map position** near the restaurant when you reach the rider screen. The dashed line shows direct distance. It does not predict streets or traffic.

1. Open **New delivery**. Set the restaurant near the rider, choose a drop-off on the map, enter an amount in rupees and place the order. The browser can use device location, a map click or coordinates. The initial viewport may be centered on an approximate area supplied by Vercel.
2. Select **Confirm test payment**, then **Open restaurant**. Accept the order and mark the food ready.
3. Open **Rider**. For a two-device demonstration, choose **Pair a rider phone** and scan the private QR code on the second phone. On the rider device select **Share live GPS**. Keep this view in the foreground. An explicit one-time map position is available if GPS is denied.
4. Accept the offer within 30 seconds, then confirm pickup. On the original device open **Live map** or **Support** and ask where the order is or why it is late. Return to the rider device to confirm delivery.

This is an isolated evaluation deployment. Payments are simulated, GPS sharing is opt-in, and rider links carry private, time-limited access. Use test data. The site does not continuously track a phone with a closed browser.

## Evaluation API access

The evaluator API requires no browser password. After sign-in the demo console provisions temporary identities at checkout. For API testing, POST the following body to `/api/eval/actors` or use **Try it out** under [Evaluation](https://opentomato.vercel.app/docs). Coordinates below are an illustrative test input only.

```json
{"riders":2,"restaurants":1,"customers":1,"near":{"lat":12.971,"lng":77.594},"rider_capacity":2}
```

| Identity | How to sign in | Permissions |
| --- | --- | --- |
| Customer | `customers[0].token` | Create, pay, track, ask about and cancel own placed orders |
| Restaurant | `restaurants[0].token` | Accept paid orders, mark ready and cancel accepted orders |
| Rider | `riders[0].token` | Update own position, view and accept offers, collect and deliver |
| Admin | Run `uv run python -m scripts.admin` with the server's signing environment to issue a one-hour token | Read operational delays and cancel before pickup |

Paste the token under **Authorize** in Swagger or send `Authorization: Bearer <token>`. The three evaluation JWTs last six hours. Each provisioning call creates a separate fleet. Use IDs and tokens from the same response. A rider is offline until its first GPS fix. The test hook never issues admin tokens.

## API contract

| Method and path | Input and behavior |
| --- | --- |
| POST `/api/eval/actors` | Flag-gated actor provisioning as above |
| POST `/api/orders` | Customer JWT and `Idempotency-Key`. Pass `restaurant_id`, `total` and `delivery` with lat and lng. Alternatively pass `items` with name, quantity and price. Without a destination the API uses the customer's provisioned point. Returns 201 or 200 on an identical retry and 409 on conflicting key reuse |
| POST `/api/payments/webhook` | Signed raw JSON event. No JWT. Success records payment and leaves the restaurant decision pending |
| POST `/api/orders/{id}/status` | JSON field `status`. Restaurant advances ACCEPTED → READY. Assigned rider advances PICKED_UP → DELIVERED. See cancellation rules in [architecture](ARCHITECTURE.md) |
| POST `/api/riders/{id}/location` | Send `lat`, `lng` and optionally ISO `captured_at` every five seconds |
| GET `/api/riders/{id}/offers` | Own live offers with `offer_id` and `order_id`. The UI opts into `?details=true` for deadline, pickup and route metadata |
| POST `/api/riders/{id}/offers/{offerId}/accept` | Rider JWT. Empty body allowed. Late acceptance returns 409 |
| GET `/api/orders/{id}` | Includes `id`, `status`, numeric `total`, payment and dispatch state, timeline, position and ETA |
| GET `/api/orders/{id}/dispatch` | Authenticated search and phase evidence. A customer sees only their own estimated extra seconds and whether there is an earlier stop. The assigned rider or admin can see aggregate distances, savings and the requested order’s recorded margins under `route.at_confirmation` when available |
| GET `/api/orders/{id}/track` | Customer or admin JWT. SSE events `snapshot` and `update` carry a full order view. Reconnect after 50 seconds until terminal. Example command below |
| POST `/api/support/ask` | Pass `order_id` and `question`. Returns grounded answer, tools used, delay classification, ETA and routing mode |
| GET `/api/ops/delays` | Admin's oldest 100 open orders with delay reasons |

Errors share `error.code`, `error.message` and `error.request_id`. For SSE use a header-capable client such as fetch or curl. Tokens never need to go in query strings.

```sh
curl -N -H "Authorization: Bearer $CUSTOMER_TOKEN" "https://opentomato.vercel.app/api/orders/$ORDER_ID/track"
```

For the payment provider use an event with `id`, `type` set to `payment.succeeded`, and `data` containing `order_id` and the order's exact `amount`. Set `X-Signature` to `t=<unix_seconds>,v1=<lowercase_hex>`. Sign the timestamp, a literal period and the raw body bytes with HMAC-SHA256 using the evaluator's webhook secret. [Executable signing example](scripts/walkthrough.py). The hosted test secret is configured independently of the JWT secret.

## Setup

Use Python 3.13, [uv](https://docs.astral.sh/uv/) and an empty PostgreSQL 17+ database with permission to enable cube and earthdistance. No Node build is required.

1. Clone this repository and copy [`.env.example`](.env.example) to `.env`. Set `DATABASE_URL`, a random `JWT_SECRET` of at least 32 characters and an independent `WEBHOOK_SECRET`. Generate a value with `python -c "import secrets; print(secrets.token_urlsafe(48))"`. Set `ENABLE_EVAL=true` to use evaluation actors and the UI test payment provider.
2. Run `uv sync --locked`, then `uv run python -m scripts.dev`. It applies versioned migrations and starts four consumers and Uvicorn. Open [localhost](http://127.0.0.1:8000) or [local Swagger](http://127.0.0.1:8000/docs).
3. For separate services, run `uv run python -m scripts.migrate` once, then `uv run uvicorn app:app` and `uv run python -m tomato.dispatch` in separate terminals.

For Vercel, connect the repository using the FastAPI preset and a pooled Neon connection as `DATABASE_URL`. Set production secrets and the evaluation flag on the project. The production build runs [migrate.py](scripts/migrate.py) once per deployment to apply pending migrations. Ensure the build database role can apply them, or first apply them with a direct connection. Preview builds skip this step. The private subscriber in `pyproject.toml` consumes the `opentomato-dispatch` topic using the deployment identity. Static assets live under `public/`.

### Delivery time settings

The worker checks both orders when it proposes a shared trip and again when the rider accepts. Each projected arrival must leave at least `BATCH_SLACK_SECONDS` (60) before both targets below. All three settings are configurable in [the environment template](.env.example).

| Simulation target | How the worker calculates it |
| --- | --- |
| Freshness | Recorded READY time plus `BATCH_FRESHNESS_SECONDS` (1,800 seconds) |
| Individual delivery promise | Recorded PLACED time plus that order's `prep_minutes` and `BATCH_DELIVERY_SECONDS` (1,200 seconds) |

These are simulated quality targets. They provide no food safety certification or guaranteed arrival. An order that cannot share a trip still qualifies for an independent slot. See [the policy and an example](docs/BONUS.md#protecting-each-customers-time).

## Reproduce the checks

For pytest, use a dedicated database with no active workers and set `ALLOW_DB_TESTS=1` and `ENABLE_EVAL=true`. Run `uv run python -m scripts.migrate` and `uv run pytest -q`. [CI](.github/workflows/test.yml) provisions a fresh PostgreSQL service.

The [dispatch tests](tests/test_delivery.py) simulate a lost queue acknowledgement, terminate a disposable worker before it commits, and race duplicate callbacks. They deliberately change deadlines in the isolated database. Only the queue transport is replaced for these tests. See [recovery behavior](ARCHITECTURE.md#reliability-and-policy).

For the HTTP tests, use a running server with its worker and matching webhook secret. Pass a test center explicitly. These commands create isolated synthetic orders and never read device GPS.

```sh
uv run python -m scripts.walkthrough --url http://127.0.0.1:8000 --lat 12.971 --lng 77.594
uv run python -m scripts.capacity --url http://127.0.0.1:8000 --lat 12.971 --lng 77.594
uv run python -m scripts.route_lab --runs 30 --seed 42
uv run python -m scripts.bonus --url http://127.0.0.1:8000 --lat 12.971 --lng 77.594
uv run python -m scripts.simulate --lat 12.971 --lng 77.594
uv run python -m scripts.simulate --lat 12.971 --lng 77.594 --orders 300 --riders 100 --seconds 120
uv run python -m scripts.simulate --lat 12.971 --lng 77.594 --orders 300 --riders 100 --seconds 120 --restaurants 12
```

The simulator defaults to 200 orders and 100 moving riders. It holds accepted deliveries open to stress the two-slot ceiling. With 300 orders the correct saturated outcome is 200 assigned and 100 waiting. It checks every order's assignment history against rider acknowledgements. It leaves the cohort in place for auditing.

The simulator treats the duration as a budget through the final READY response. It estimates how long the last order needs, starts the remaining orders slightly earlier when necessary and reports the actual launch times. The original evenly spaced schedule is available with `--uniform`. Add `--no-hedge` to use the original shared pool without delayed copies. The [timeout investigation](docs/BENCHMARKS.md#5-why-36-requests-timed-out) separates client recovery from server performance.

For a fixed comparison, keep `--uniform --no-hedge` and the same client region in both runs. Add `--fresh-connections` to the second run to disable socket reuse. Compare the last completed checkout, retries, connection setup and per-operation timings separately. The outside-app interval measures time from request headers sent through response body read, less the reported app duration. It excludes initial connection setup and pool wait. Missing timing headers and timeouts have no app sample.

The [capacity check](scripts/capacity.py) fills both slots from separate restaurants, verifies a third order waits and then accepts it while another delivery is in progress. The simulator's optional `--restaurants` argument alternates between separate kitchen identities at the supplied test center. It counts riders serving more than one kitchen and checks their orders for incorrect batch labels.

For a browser check, use Node 22+ and the [Playwright test](tests/browser/pairing.cjs). It opens three isolated contexts with controlled coordinates. The two viewers share a test customer session in memory. The test disconnects one viewer, drops one rider upload and verifies automatic recovery, matching order histories, delivery and support. Run the following in `tests/browser` with the API and worker running.

```sh
npm ci
npx playwright install chromium
npm test -- http://127.0.0.1:8000 12.971 77.594
node earlier.cjs http://127.0.0.1:8000 12.971 77.594
node comparison.cjs http://127.0.0.1:8000
node overview.cjs http://127.0.0.1:8000
node live.cjs http://127.0.0.1:8000
```

Set `OPENTOMATO_PUBLIC_JUDGE=1` for the `live.cjs` command to use the public login button without a private login file. The server still needs its account manifest. Clear that flag for private tests. Allow the login quota to refill between suites (eight sign-ins per minute per IP).

For private browser checks, set `OPENTOMATO_JUDGE_LOGINS` to the absolute path of the generated `judge-logins.txt`. Run `node login.cjs http://127.0.0.1:8000` for all four roles, public access, cookie rotation and logout. Run `node role-flow.cjs http://127.0.0.1:8000` on a disposable reviewer fleet. It updates the test kitchen location, sends controlled rider positions and creates a paid test delivery in three separate browser contexts.

## Feature status

| Area | Status |
| --- | --- |
| M1–M2 | JWT roles, ownership, validation, uniform errors, legal transitions, cancellation and idempotent creation implemented |
| M3–M4 | Spatial GPS index, 60-second freshness, async worker, 30-second offers, database slot constraints and recovery of overdue jobs on GPS or slot release implemented |
| M5 | Live SSE, full snapshots on reconnect, last-known location and dynamic distance/speed ETA. Disconnected viewers see a paused ETA. Temporary GPS failures retry automatically. No road routing or traffic feed |
| M6 | Signed mock payment, timestamp check, amount matching and replay protection implemented |
| M7 | Local intent model and authorized tool calls live. Optional Vercel AI Gateway integration requires account activation |
| G1–G2 | PostgreSQL contention tests, CI, signed walkthrough and paced simulator included |
| Bonus | [Batching, surge and rate limits](docs/BONUS.md). Two independent slots, per-order time budgets, route savings and delay guards, local pressure, advisory forecast, atomic quotas and retry hints |
| UI | Customer, restaurant, rider, dispatch and support views. Browser GPS tested with controlled positions. Physical movement and OS permission behavior still need device verification |
| Dispatch lab | Four automated API demonstrations with simulated inputs, an expandable Engineering View and final checks against SSE and order histories |

## Compare dispatch policies

Open [Compare dispatch policies](https://opentomato.vercel.app/compare.html), select a demand pattern and run a seed. Uncheck **Allow wider search** to isolate the effect of batching. The table, candidate decisions and first twelve dispatches come from synthetic orders with the same starting positions. No evaluation actors or orders are created. The HTTP route requires evaluation mode and uses an IP quota.

For the 300-order replay, run `uv run python -m tomato.comparison --scenario rush --seed 42 --large`. The [benchmarks](docs/BENCHMARKS.md) distinguish modeled trip times from measured HTTP timings. Read the [research](docs/RESEARCH.md) for case studies, limitations and the initial gap analysis.

An admin can inspect `GET /api/ops/coverage/{id}` for the pickup's shortage, five-minute forecast and potential spare rider. Advice can be absent when there is little history or the surrounding area needs its riders. No assignment is changed.

## Measurements and limits

The [latest same-region run](docs/benchmarks/vercel-bb35992.json) finished in **119.760 s**. On one Windows laptop using Jio, [Virginia and isolated Singapore](docs/DEPLOYMENT_GEOGRAPHY.md) took **120.773 s** and **120.247 s**. Each used uniform pacing, 36 connections, an eight-second read timeout, all four checkout operations and no hedging. Both Jio runs exceeded the deadline. Neither exceeded capacity or double-assigned an order. Client location matters. The public demo uses Virginia.

The [daily availability check](.github/workflows/demo-availability.yml) targets the production alias through January 31, 2027 IST. It reads the page, docs, API schema and database health without creating orders. [Workflow results](https://github.com/HimanshuMankotia/OpenTomato/actions/workflows/demo-availability.yml) are point-in-time checks. The free plans remain subject to usage limits and cold starts.

**Uniform pacing with no hedging.** A [Vercel build client](docs/BENCHMARKS.md#hosted-client-comparison) using the public API measured **119.778 s** through the last READY response, down from **120.029 s**. It launched order 300 at 119.601 s. The 100 riders held 200 unique assignments and 100 orders waited at capacity. Both runs had zero retries and zero capacity violations. Checkout p95 went from 305 to 291 ms. GPS p95 rose from 91 to 102 ms. Both clients ran in the backend region. Other network paths can exceed the deadline.

The [Windows repeat on identical backend code](docs/BENCHMARKS.md#windows-repeat-on-the-same-release) took **120.711 s**, missing by 711 ms. A [TCP stall](docs/BENCHMARKS.md#8-tcp-stalls-and-gps-latency) occupied all 36 pooled sockets mid-run. The final order started after recovery and still needed 1.107 s. GPS p95 measured 1,482 ms from the client and 15.2 ms inside successful handlers.

Two hosted 300-order runs with the updated simulator completed through the last READY response in **117.483 s** and **119.754 s**. Both had zero socket timeouts and no ordinary retries. The first used 54 extra requests to recover slow operations. The second used none. Each produced 200 unique assignments and 100 waiting orders. This measures an adaptive client against the same application, with the final order launched earlier. [See the full timing comparison](docs/BENCHMARKS.md#5-why-36-requests-timed-out).

The Dec 23 local multi-restaurant run placed 300 orders across 12 test restaurants in 119.59 seconds. All 100 riders took two orders from different restaurants. PostgreSQL confirmed 200 distinct assignments, zero incorrect batch links and 100 waiting jobs. GPS p95 was 70 ms and READY-to-accept p95 was 1.04 seconds.

The Dec 21 hosted run created 300 orders in 119.59 seconds by database timestamps. With 100 riders holding two slots each, 200 orders had distinct assignments and 100 stayed queued. No duplicate assignment or capacity violation was observed. The 95th percentile from READY event to offer creation was 134 ms. From the remote simulator, GPS requests measured 981 ms and READY request to acceptance measured 2.36 seconds at the 95th percentile. The client retried 36 socket timeouts. The final READY acknowledgement arrived 120.66 seconds after the run started.

This measures one paced test cohort, not a full 50,000-order day. An earlier hosted run stopped on a socket disconnect. The simulator now retries transport failures and checks ambiguous payment and status responses against order data. See [measurements and limitations](docs/TEST_RESULTS.md). The UI is an evaluation console. GPS permissions and tab throttling depend on the device. Pairing links are bearer credentials. There is no real money movement, road traffic feed, automatic refund or production identity onboarding.

## AI usage log

| Date | Use | Human-verifiable evidence |
| --- | --- | --- |
| Dec 21, 2026 | Codex analyzed the brief and earlier proposal, checked public engineering reports and implemented the API, UI, migrations, simulator, tests and deployment. | [Design sources](docs/DESIGN.md), [architecture](ARCHITECTURE.md), [test results](docs/TEST_RESULTS.md) and genuine Git history |
| Dec 21, 2026 | Built-in image generation created the rider and workspace illustrations. | [Assets and prompts](docs/ARTWORK.md) |
| Dec 21, 2026 | Codex ran local and hosted checks, investigated a network disconnect, added bounded retries and verified a separate rider browser. | [Test record](docs/TEST_RESULTS.md) |
| Dec 21, 2026 | Support tried Vercel AI Gateway. The team received HTTP 403 because billing verification is required. The deployed path uses an in-process intent classifier. | [Implementation](tomato/support.py) and [intent tests](tests/test_support.py) |
| Dec 22, 2026 | Codex traced early and missing callbacks, added deadline checks and recovery on rider activity, and tested process death and concurrent retries with isolated PostgreSQL. | [Dispatch worker](tomato/dispatch.py), [fault tests](tests/test_delivery.py) and [measurements](docs/TEST_RESULTS.md) |
| Dec 23, 2026 | Codex investigated the capacity audit, separated independent orders from route pairing, hardened queue and tracking recovery, added key checks and tested two concurrent viewers with a paired rider. | [Capacity exercise](scripts/capacity.py), [browser test](tests/browser/pairing.cjs) and [results](docs/TEST_RESULTS.md) |
| Dec 23, 2026 | Codex reviewed company engineering reports, implemented the bonus policies and Dispatch explanation, and compared them using isolated tests and a seeded route experiment. | [Design](docs/BONUS.md), [route lab](scripts/route_lab.py) and [results](docs/TEST_RESULTS.md) |
| Dec 23, 2026 | Codex implemented two order-specific time checks, scoped route details to the viewer, added customer tracking and support tests, and traced a reservation deadlock to the proposed partner reference. | [Decision tests](tests/test_deadlines.py), [browser exercise](tests/browser/earlier.cjs) and [measurements](docs/TEST_RESULTS.md) |
| Dec 23, 2026 | Codex researched delivery and overload cases, implemented heap-based rider selection and offline bitmask pairing, added staffing advice, measured overload and wrote the interview notes. | [Research](docs/RESEARCH.md), [benchmarks](docs/BENCHMARKS.md) and [browser test](tests/browser/comparison.cjs) |
| Dec 23, 2026 | Codex investigated correlated socket stalls, added deadline pacing and bounded duplicate requests to the simulator, then retested the hosted API. | [Interview answer](docs/interview/TIMEOUTS.md) and [results](docs/BENCHMARKS.md#5-why-36-requests-timed-out) |
| Dec 23, 2026 | Codex profiled the backend, pruned rider searches, grouped demand and combined transactional writes. | [Interview answer](docs/interview/BACKEND.md), [local profile](scripts/profile_backend.py) and [regressions](tests/test_backend.py) |
| Dec 23, 2026 | Codex traced TCP retransmissions, indexed fleet deadlines, bounded queue repair and tested GPS rollback. | [GPS interview notes](docs/interview/GPS.md) and [regressions](tests/test_backend.py) |
| Dec 24, 2026 | Codex reran the route lab, tested overlapping rider coverage, tightened the minimum forecast evidence and retired the one-time workload from production builds. | [Surge interview notes](docs/interview/SURGE.md) and [benchmark results](docs/BENCHMARKS.md) |
| Dec 24, 2026 | Codex compared TCP counters with application latency, combined order writes, tested races and repeated the temporary hosted-client check. | [Checkout notes](docs/interview/CHECKOUT.md) and [hosted evidence](docs/BENCHMARKS.md#8-tcp-stalls-and-gps-latency) |
| Dec 24, 2026 | Codex compared Virginia with a separate Singapore stack and profiled locks, SQL execution, publication and commit. | [Regional results and limitations](docs/DEPLOYMENT_GEOGRAPHY.md) |
| Dec 25, 2026 | Codex redesigned the delivery walkthrough, added a read-only availability check, evaluated support and forecasting, and tested reconnects, private tool inputs and cancellation. | [Test record](docs/TEST_RESULTS.md), [browser checks](tests/browser/overview.cjs) and [offline evaluation](scripts/evaluate_decisions.py) |
| Dec 25, 2026 | Codex built the four live demos, added per-order margin evidence for assigned riders and admins, and exercised browser failures, concurrency, timeouts and recovery. | [Interview notes](docs/interview/DEMO.md), [browser checks](tests/browser/live.cjs) and [test record](docs/TEST_RESULTS.md) |
| Dec 25, 2026 | Codex investigated interrupted hosted runs, added bounded transport recovery and checked lost responses after real database commits. | [Recovery rules](ARCHITECTURE.md#lost-demo-responses) and [fault injection](tests/browser/live.cjs) |
| Dec 25, 2026 | Codex evaluated local and external intent routing on 100 synthetic questions and integrated the multilingual local classifier. | [Support interview notes](docs/interview/SUPPORT.md) and [API check](scripts/check_support.py) |
| Dec 25, 2026 | Codex added email/password sign-in, assigned role workspaces, private reviewer credentials and access-control regressions. | [Browser access tests](tests/browser/login.cjs) and [API access tests](tests/test_accounts.py) |
| Dec 25, 2026 | Codex added the public judge demo, rotating browser tokens, regular-role live GPS and SSE tracking, and the private admin delay dashboard. | [Session and reuse tests](tests/test_accounts.py) and [role workflow tests](tests/browser/role-flow.cjs) |
| Dec 27, 2026 | Codex verified session rotation, revocation and public demo restrictions, tied role actions to the newly created order and tested all four hosted demos including a batch retry. | [Browser results](docs/TEST_RESULTS.md#december-27-browser-checks) |
| Dec 27, 2026 | Codex implemented the 20-kitchen marketplace, generated illustrative food images, built the private dashboard and tested the role handoffs. | [Role checks](tests/browser/market.cjs) and [checkout tests](tests/test_market.py) |
| Dec 27, 2026 | Codex reduced paid acceptance SQL calls, added timing controls, scoped parked searches by pickup distance, validated pins, recovered delivered claims and refined local intent selection. | [Focused checks and limitations](docs/TEST_RESULTS.md#december-27-evaluator-review-fixes) |
| Dec 27, 2026 | Codex built the public homepage, clarified evaluator and customer sign-in paths, and added city grouping to the kitchen map. | [Entry points](public/index.html) and [marketplace](public/market.js) |
| Dec 27, 2026 | Codex added self-service demo signup and isolated Customer, Restaurant and Rider workspaces. | [Accounts](tomato/accounts.py) and [signup coverage](tests/test_accounts.py) |
| Dec 27, 2026 | Codex folded the READY lock and job insert into one guarded write, tested an in-flight acceptance and compared live fixed-pacing clients. | [Production results](docs/TEST_RESULTS.md#live-fixed-pacing-dispatch-on-december-27) |

`AI_MODEL=local` combines language rules with a small multilingual Naive Bayes classifier for English, Hindi and Hinglish questions. Replies use English templates and authenticated order data. The only tools are `get_order_status`, `get_rider_location`, `get_current_eta`, `get_order_timeline` and `classify_delivery_delay`. Unconfirmed delay causes return UNKNOWN. Local mode makes no external AI calls. To reproduce the 100-question support check, run `uv run python -m scripts.check_support --url http://127.0.0.1:8000 --lat 12.971 --lng 77.594` against an evaluation deployment with a running database. Repeat with `--holdout` for the separate 45-question set. Each run creates isolated test orders.

[Scoring evidence](docs/AUDIT.md) · [Review checklist](docs/REVIEW.md) · [Repository](https://github.com/HimanshuMankotia/OpenTomato)
