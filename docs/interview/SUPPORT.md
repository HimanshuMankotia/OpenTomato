# How do you keep support answers grounded?

[support.py](../../tomato/support.py) · [app.py](../../app.py) · [tracking.py](../../tomato/tracking.py) · [test_delivery.py](../../tests/test_delivery.py) · [evaluate_decisions.py](../../scripts/evaluate_decisions.py)

**What does the model decide?**

I normalize Unicode, check explicit delay and time cues, then use a local multinomial Naive Bayes classifier for ambiguous questions. Past tense helps distinguish an event timestamp from an arrival estimate. I score recognized English, Hindi and Hinglish words with smoothed log probabilities. With a fixed vocabulary and five tools, scoring scales linearly with question length. If the multilingual vocabulary has no match, the original English classifier handles the question. An unknown question defaults to order status.

**Could the answer contain an invented delivery?**

I check ownership before routing. The server supplies the order ID, takes a fresh authorized snapshot and runs the selected tool and the shared status, ETA, location and delay checks against that snapshot. Only server templates produce the reply. An optional gateway can request a tool by name. Its prose and arguments have no authority. I tested a gateway that claimed an unpaid order had already arrived. The response still said PLACED and PAYMENT_PENDING.

**How did you test generalization?**

I used [100 labelled questions](../../tests/data/support_100.json) for development. Scores went from 50 for the English classifier to 81 for the first multilingual version and 100 after adding language rules. I set aside [45 additional questions](../../tests/data/support_holdout.json) before making that last change. Correct choices on these rose from 36 to 42. These are small synthetic sets. Real questions can contain multiple intents. The [API check](../../scripts/check_support.py) also verifies that responses contain facts from the authorized order.
