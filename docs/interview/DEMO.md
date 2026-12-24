# How does the customer see the same delivery as the rider?

[app.js](../../public/app.js) · [app.py](../../app.py) · [tracking.py](../../tomato/tracking.py) · [overview.cjs](../../tests/browser/overview.cjs) · [pairing.cjs](../../tests/browser/pairing.cjs)

**What drives the progress bar?**

I map each server status to one of five stages. Payment and rider assignment have their own labels because neither changes the kitchen stage. I hide the bar on cancellation. I redraw the five steps only when status changes, so a new GPS fix costs no progress updates. Rendering the full event history still costs linear time in the event count.

**How do you recover after losing the network?**

I pause the displayed ETA on disconnect. Every new stream starts with a complete snapshot. I reject earlier timeline IDs and older fixes for the same event. A hidden tab closes its stream and pauses offer polling and GPS retries. On return it reconnects and checks the latest state. The rider countdown uses the offer expiry, and the database makes the final acceptance decision even if the phone clock is wrong.

**What is simulated?**

The walkthrough is a guide. Its sample pins are editable geographic inputs. I create the test identities only when the user submits the order. The line between stops shows straight-line distance. The moving rider comes from GPS or an explicitly submitted position. The map does not infer a street route.
