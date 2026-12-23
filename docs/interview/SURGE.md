# How do you detect a local shortage?

[pressure.py](../../tomato/pressure.py) · [coverage.py](../../tomato/coverage.py) · [test_bonus.py](../../tests/test_bonus.py)

**Why count slots?**

A rider with one active delivery can still carry another. I count paid READY orders without current offers and compare them with unreserved slots on fresh local riders. With no slots and waiting demand I mark pressure critical. If at least two orders are waiting and demand exceeds supply, the default radius expands from three to six kilometres. Each search recalculates pressure.

**Can you predict the next spike?**

I smooth up to six completed five-minute arrival counts, weighting the newest count 40%. Missing intervals after the first observation count as zero. Sparse history yields no forecast.

**How do you protect neighbouring areas?**

I examine up to three nearby idle riders. I remove overlapping supply and reserve slots for local demand, forecast error and one spare. Insufficient evidence means no recommendation. Selection is linear in candidates for a fixed shortlist. Advice never moves a rider.
