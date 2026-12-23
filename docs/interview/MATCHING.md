# Why can greedy pairing lose?

[route_lab.py](../../scripts/route_lab.py) · [test_comparison.py](../../tests/test_comparison.py)

**Can you give a counterexample?**

One pair saves 10 metres. Taking it blocks two disjoint pairs that each save six metres. Greedy saves 10. The best combination saves 12.

**How do you find the optimum?**

I make each ready order a vertex. Each feasible pair is an edge weighted by the centimetres saved. A bitmask records the remaining orders. I take the lowest set bit and compare delivering it alone with every compatible partner. Each branch removes the selected orders. I cache the best saving per mask. This considers every legal choice for that first order and prevents reuse.

**Why keep it offline?**

The worst case is O(n × 2ⁿ) time and O(2ⁿ + n²) space. I cap groups at ten and verified the optimum by exhaustive enumeration on 100 small graphs. Exact matching saved 23.56% versus 23.22% for greedy over 9,000 synthetic orders. Live dispatch cannot wait to assemble groups or bypass the nearest rider.
