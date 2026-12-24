# OpenTomato deployment geography

## Live placement

| Component | Current evidence | Singapore experiment |
| --- | --- | --- |
| HTTP ingress | A live health response returned `bom1::iad1`, with Mumbai on the incoming path. | `bom1::sin1` also entered through Mumbai. |
| Vercel Function | `iad1` verified in the live response and [vercel.json](../vercel.json). | Deployment inspection verified `sin1` for both the API and the generated queue worker. |
| Neon PostgreSQL | The signed-in project list showed OpenTomato in AWS US East 1 (N. Virginia), `aws-us-east-1`. | The isolated test project uses `aws-ap-southeast-1`. Both projects run PostgreSQL 17. |
| Vercel Queues | [dispatch.py](../tomato/dispatch.py) uses the installed SDK's default regional endpoint, derived from `VERCEL_REGION`. The API runs in `iad1`. Ten sampled queue subscriber invocations returned 204 in `iad1`. | The separate Singapore project uses the same regional selection logic. Ten sampled subscriber invocations returned 204 in `sin1`. This verifies delivery execution. Internal broker replication was not directly inspected. |

Vercel documents [request region headers](https://vercel.com/docs/headers/request-headers), [runtime region variables](https://vercel.com/docs/environment-variables/system-environment-variables#vercel_region), [region codes](https://vercel.com/docs/regions) and [regional queue placement](https://vercel.com/docs/queues/concepts#regions-and-data-residency). Neon supports [Singapore](https://neon.com/docs/get-started/full-backend-quickstart) and fixes the region at [project creation](https://neon.com/docs/import/migrate-neon-to-another-region).

## What the Jio evidence shows

The Community author observed 92 unresponsive Vercel-edge probes out of 444 from Jio. The same laptop on Airtel had zero outside the switch, and a Mumbai datacenter had zero out of 759. Established connections stalled while fresh connections worked. The author saw inbound edge traffic during one freeze, with outbound requests missing from the application logs until retry. These measurements are from another application. [Vercel Community](https://community.vercel.com/t/1015-second-freezes-for-users-on-reliance-jio-india-open-connections-to-the-bom1-edge-stop-getting-through/1000000170)

Maxsash Studio reproduced stalls on cached content from Jio with the hostname held constant. One old destination had three stalls in 240 requests. Two alternate addresses had zero in 480 combined requests. The result supports a destination-specific problem on that connection, without identifying the device responsible. [Engineering report](https://www.maxsash.com/blog/my-site-was-fast-the-road-was-not)

In [OpenTomato's Jio test](BENCHMARKS.md#10-where-the-tcp-stall-occurs), 18 reused sockets timed out and six returned socket errors while 467 requests to the same two destination IPs completed over other sockets. The user stopped the Airtel test after a single health check, so OpenTomato has no matched Airtel comparison. The combined evidence supports a problem affecting established flows on the Jio-to-Vercel path. Attribution to a specific device remains open.

Singapore changes the edge-to-backend path. Vercel still uses anycast and terminates client TCP at its points of presence, so the same Jio-to-Mumbai segment can remain in use. Measure checkout latency and connection failures separately. [Vercel request flow](https://vercel.com/docs/fundamentals/infrastructure) · [Vercel points of presence](https://vercel.com/docs/regions#points-of-presence-pops)

## Saved uniform benchmarks

These tests used 300 orders, 100 riders, 120 seconds, uniform pacing, 36 connections, an eight-second read timeout and no hedging. The clock stops at the final READY acknowledgement. All saved JSON reports include a correctness check. The current live application code is identical to the `bb35992` backend in this table.

| Client | Release | Elapsed | Deadline | Socket timeouts | Other socket errors |
| --- | --- | ---: | --- | ---: | ---: |
| [Windows](benchmarks/windows-d71a162.json) | d71a162 | 123.941 s | Miss | 108 | 0 |
| [Windows](benchmarks/windows-f433208.json) | f433208 | 120.984 s | Miss | 36 | 0 |
| [Windows](benchmarks/windows-839ed61.json) | 839ed61 | 120.711 s | Miss | 36 | 0 |
| [Windows](benchmarks/windows-bb35992.json) | bb35992 | 120.768 s | Miss | 18 | 6 |
| [Vercel iad1](benchmarks/vercel-f433208.json) | f433208 | 120.029 s | Miss | 0 | 0 |
| [Vercel iad1](benchmarks/vercel-656d2e1.json) | 656d2e1 | 119.778 s | Pass | 0 | 0 |
| [Vercel iad1](benchmarks/vercel-bb35992.json) | bb35992 | 119.760 s | Pass | 0 | 0 |
| [Windows on Jio, live control](benchmarks/geography-iad1.json) | 81ad6c7 | 120.773 s | Miss | 72 | 0 |
| [Windows on Jio, Singapore](benchmarks/geography-sin1.json) | 81ad6c7 | 120.247 s | Miss | 36 | 0 |

The new Virginia control verified Jio ASN 55836 before the run. The 72 retries all recovered, with 200 unique assignments, 100 waiting and no capacity violations. The server-side span from first to last PLACED was 119.553 s. The final READY response took 1.173 s after the last order launched. Earlier results and their settings are recorded in the [uniform backend runs](BENCHMARKS.md#7-uniform-hosted-backend-comparison), [client transport experiments](BENCHMARKS.md#5-why-36-requests-timed-out) and [local benchmark history](BENCHMARKS.md#3-real-local-http-and-database-checks).

| Same Windows laptop on Jio | Virginia | Singapore |
| --- | ---: | ---: |
| Final READY response | 120.773 s | 120.247 s |
| Last launch | 119.601 s | 119.614 s |
| Final order drain | 1.173 s | 0.633 s |
| First to last PLACED | 119.553 s | 119.524 s |
| First PLACED to last READY | 120.459 s | 119.969 s |
| Checkout p95 | 8,469 ms | 3,907 ms |
| GPS p95 | 1,366 ms | 734 ms |
| Response p95 | 360 ms | 185 ms |
| Socket read timeouts, all retried | 72 | 36 |
| Unique assignments / waiting / capacity violations | 200 / 100 / 0 | 200 / 100 / 0 |

Singapore reduced elapsed time by 526 ms. The server's order-event span reached 119.969 s, while end-to-end measurement missed by 247 ms. The remaining 36 socket read timeouts demonstrate that the Mumbai ingress path can still stall. Both tests use the same app code and PostgreSQL major version. Singapore started with an empty test database and one four-order smoke cohort. Virginia already held prior cohorts. This single pair cannot establish a stable regional gain or explain the difference in stall count. The four-order result is also saved. [Singapore smoke JSON](benchmarks/geography-sin1-smoke.json)

## Matched regional comparison

Use a separate Singapore Vercel project with a generated test URL, independent secrets, a separate regional queue and fresh Neon data containing only synthetic cohorts. Before provisioning, Vercel showed 179,000 of 1 million Function invocations, 34,000 of 1 million Queue Message Sends and 25m 48s of 4h active CPU used. Neon showed 2.43 CU-hours and 0.05 GB of storage in the organization, with one production project. Dashboard usage may lag. Vercel meters queue and function operations separately. [Vercel Queue pricing](https://vercel.com/docs/queues/pricing) · [Vercel Hobby](https://vercel.com/docs/plans/hobby) · [Neon plans](https://neon.com/docs/introduction/plans)

After approval, the Neon CLI verified production PostgreSQL 17 and created an empty PostgreSQL 17 project in `aws-ap-southeast-1`. Its pooled connection resolves to the isolated Singapore database. Current quota policy for this investigation is a single workload run per region and a small Singapore smoke test. The demo retains the existing production stack.

The first isolated build failed before any benchmark traffic because the new Vercel project's migration command ran without `psycopg` installed. The retry sets the FastAPI framework explicitly to match the existing deployment. [Failed build](https://vercel.com/plusminus1/opentomato-geography-sin1/GUvFmEcxwhHcTip5rvKY41L3dLMq)

The second isolated build succeeded and migrated the Singapore database, but release inspection and the live health header showed the API and queue subscriber executing in `iad1` despite `regions: ["sin1"]` in the uploaded configuration. The benchmark was held. The attempt to set both project region fields in one API request was rejected with HTTP 400. The isolated project's Function-region setting can be set using the documented resource configuration field. [Second build](https://vercel.com/plusminus1/opentomato-geography-sin1/CVH2j6kQ9BBqSaxXNh8bkQynQMSa) · [Project update API](https://vercel.com/docs/rest-api/projects/update-an-existing-project)

The project default then read `sin1`, but the next deployment still put both Functions in `iad1`. Passing `--regions sin1` on the actual deployment request resolved the mismatch. The live endpoint returned `bom1::sin1`, both Functions reported `deployedTo: ["sin1"]`, and Neon already showed the matching Singapore endpoint. The four-order, two-rider smoke test finished in 3.629 s with four unique assignments and no capacity violations. It used a four-second window and is separate from the full benchmark. [Misplaced deployment](https://vercel.com/plusminus1/opentomato-geography-sin1/3UnJnjCc8L1Td7oSYemys6Uv6WfX) · [Verified Singapore deployment](https://vercel.com/plusminus1/opentomato-geography-sin1/2S4LbFJRR3Nk8TwceGhUZtn6bVAK) · [Vercel CLI region flag](https://vercel.com/docs/functions/configuring-functions/region#vercel-cli)

Use the same checked-out code and laptop on the same provider in paired runs, alternating iad1 then sin1 and sin1 then iad1. If another provider becomes available, repeat the pairs there. Verify Function, database and Queue region first. Record client network, destination IPs, ingress, application region, p95 checkout and GPS, retries by operation, first-to-last PLACED, final READY acknowledgement and capacity. Preserve failures and partial runs with their stop reason. Keep the four serial checkout calls and all transport settings. The server and client measurements answer different questions.

For the isolated phase profile, time pool acquisition, the locking query, the READY write and result collection, queue publish and commit. The database write and publish overlap, so retain start and end offsets. Capture PostgreSQL execution and blocked-lock evidence separately from connection round trips. A staged build with runtime phase spans can collect those measurements after infrastructure approval.

## Local READY phase profile

[profile_ready.py](../scripts/profile_ready.py) ran against local PostgreSQL 19. Each case sampled 30 orders. The lock test checked `pg_blocking_pids` before introducing a 50 ms hold. The SQL execution number came from 30 separate `EXPLAIN ANALYZE` runs rolled back after measurement. The local queue publisher does no network work. The next section measures the hosted call separately.

| Phase | No deliberate contention, median / p95 | Deliberate contention, median / p95 |
| --- | ---: | ---: |
| Lock round trip | 1.082 / 1.494 ms | 60.448 / 61.861 ms |
| READY SQL and pipeline collection, including local publisher | 1.879 / 2.891 ms | 1.974 / 2.564 ms |
| Local publisher call | 0.001 / 0.002 ms | 0.002 / 0.002 ms |
| Commit round trip | 0.555 / 1.054 ms | 1.212 / 1.758 ms |
| PostgreSQL READY SQL execution | 0.583 / 1.224 ms | — |

The first attempt failed with a pool timeout because the test database was down. PostgreSQL recovered its local cluster, and the repeat completed. This demonstrates how an order lock can dominate before any publication starts. The local results cannot explain the 270.7 ms hosted READY p95 on their own.

## Hosted READY phase profile

An opt-in tracing build ran eight additional signed checkouts in the isolated Singapore stack. This ran after the benchmark using a separate cohort. It left the evaluator and original Virginia deployment untouched. The write window contains the overlapping SQL and broker call. It cannot be added to the publish time. PostgreSQL executor timing above comes from the separate local profile. The hosted lock timing includes a database round trip and is not a direct measure of lock wait alone. [Raw phase samples](benchmarks/geography-sin1-ready-profile.json) · [Profile-only deployment](https://vercel.com/plusminus1/opentomato-geography-sin1/7buhCUqjRAGXFPcgzLWa9NQ5nSkF)

| Stage | Median | p95 |
| --- | ---: | ---: |
| Pool acquisition | 0.02 ms | 0.03 ms |
| Locking query round trip | 3.17 ms | 4.32 ms |
| Queue publishing call | 34.08 ms | 362.45 ms |
| Write window including overlapping publication | 35.85 ms | 364.40 ms |
| Commit round trip | 2.25 ms | 2.37 ms |
| Whole application handler | 46.15 ms | 376.67 ms |

All eight samples completed. The first publication took 518.73 ms, accounting for most of that request's 532.8 ms handler. The other seven publication calls took 25.28 to 72.22 ms. This points to the broker call as the largest measured READY phase in Singapore. Its timing includes SDK work, connection, network and broker acknowledgement. The sample is too small to estimate a stable p95 or attribute the outlier to a specific subphase.

The isolated alias was restored to the measured build after profiling. Health checks returned HTTP 200 from both endpoints, with `bom1::sin1` on the experiment and `bom1::iad1` on the existing demo. The investigation used one full run in each region, one Singapore smoke cohort, and eight hosted READY samples. No production configuration, billing plan, or production data location changed.
