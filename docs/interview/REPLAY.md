# How do you know the optimisation helped?

[comparison.py](../../tomato/comparison.py) · [simulate.py](../../scripts/simulate.py) · [BENCHMARKS.md](../BENCHMARKS.md)

**How do you make the comparison fair?**

I generate arrivals, preparation times, destinations and rider bases once per seed. I replay them with separate fleet clocks for individual trips, local pairing and pairing with wider search. The clock advances to the next arrival or rider return. The oldest waiting order gets considered first. I check at most eight ready partners.

**What did you learn?**

Across 30 simulated rushes, local pairing cut distance per order by 11.4%. Wider search cut mean wait by 37.9% against individual trips, but increased distance in 19 runs. A remote rider can spend more distance approaching and returning than the pair saves.

**What can this miss?**

The model assumes immediate acceptance and predictable travel. I separately race database transactions and run 300 orders through HTTP with 100 riders holding two slots each. That workload should leave 100 searching.
