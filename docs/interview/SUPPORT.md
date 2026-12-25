# How do you keep support answers grounded?

[support.py](../../tomato/support.py) · [app.py](../../app.py) · [tracking.py](../../tomato/tracking.py) · [test_delivery.py](../../tests/test_delivery.py) · [evaluate_decisions.py](../../scripts/evaluate_decisions.py)

**What does the model decide?**

I use a local multinomial Naive Bayes classifier to choose one of five read-only tools. I normalize Unicode and score recognized English, Hindi and Hinglish words with smoothed log probabilities. With a fixed vocabulary and five tools, scoring scales linearly with question length. If the multilingual vocabulary has no match, the original English classifier handles the question. An unknown question defaults to order status.

**Could the answer contain an invented delivery?**

I check ownership before routing. The server supplies the order ID, takes a fresh authorized snapshot and runs the selected tool and the shared status, ETA, location and delay checks against that snapshot. Only server templates produce the reply. An optional gateway can request a tool by name. Its prose and arguments have no authority. I tested a gateway that claimed an unpaid order had already arrived. The response still said PLACED and PAYMENT_PENDING.

**How did you test generalization?**

I used the same [100 labelled questions](../../tests/data/support_100.json) to compare the original classifier and the multilingual classifier. The original selected 50 expected tools. The multilingual classifier selected 81, with 31 of 40 in English, 26 of 30 in Hindi and 24 of 30 in Hinglish. Both required questions passed. Some future arrival questions still go to the timeline tool. The [API check](../../scripts/check_support.py) also verifies that responses contain facts from the authorized order.
