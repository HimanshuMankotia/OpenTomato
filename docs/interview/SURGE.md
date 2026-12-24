# How do you detect a local shortage?

[pressure.py](../../tomato/pressure.py) · [coverage.py](../../tomato/coverage.py) · [test_bonus.py](../../tests/test_bonus.py)

**Why count slots?**

A rider with one active delivery can still carry another. I count paid READY orders without current offers and compare them with unreserved slots on fresh local riders. With no slots and waiting demand I mark pressure critical. If at least two orders are waiting and demand exceeds supply, the default radius expands from three to six kilometres. Each search recalculates pressure.

**Can you predict the next spike?**

I smooth up to six completed five-minute arrival counts, weighting the newest count 40%. I require arrivals in two intervals across at least three completed intervals. If all 40 arrivals came in one burst, intervening zeroes alone cannot establish enough demand history for staffing advice. Once the evidence threshold is met, the calculation includes those empty intervals. With at most six bins, forecast cost is bounded.

**How do you protect neighbouring areas?**

I examine up to three nearby idle riders. I remove the slots of riders who already cover the destination before calculating what the neighbouring area can spare. With six apparent donor slots and two already shared, lending two would leave just two exclusive slots. The regression verifies that advice is withheld until the origin can retain enough slots for its waiting orders, expected arrivals, forecast error and one spare. Selection is linear in candidates for a fixed shortlist. The forecast informs a read-only suggestion.

**Would you use the forecast to dispatch?**

I tested it against repeating the previous five-minute count in [evaluate_decisions.py](../../scripts/evaluate_decisions.py). On the synthetic rush series, smoothing had 3.311 orders of mean absolute error versus 2.211 for the reference. Smoothing lagged the drop in demand. It helped on the opposite-drop series. I leave dispatch driven by current demand and treat the forecast as a planning hint. [Coverage and errors](../TEST_RESULTS.md)
