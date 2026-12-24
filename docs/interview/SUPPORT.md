# How do you keep support answers grounded?

[support.py](../../tomato/support.py) · [app.py](../../app.py) · [tracking.py](../../tomato/tracking.py) · [test_delivery.py](../../tests/test_delivery.py) · [evaluate_decisions.py](../../scripts/evaluate_decisions.py)

**What does the model decide?**

I use a local multinomial Naive Bayes classifier to choose one of five read-only tools. I add smoothed log probabilities for the recognized words and select the highest-scoring tool. With a fixed vocabulary and five tools, scoring scales linearly with question length. If no words match, the first tool wins and reports status.

**Could the answer contain an invented delivery?**

I check ownership before routing. The server supplies the order ID, takes a fresh authorized snapshot and runs the selected tool and the shared status, ETA, location and delay checks against that snapshot. Only server templates produce the reply. An optional gateway can request a tool by name. Its prose and arguments have no authority. I tested a gateway that claimed an unpaid order had already arrived. The response still said PLACED and PAYMENT_PENDING.

**How did you test generalization?**

I checked five additional English questions per intent. The local model selected the intended tool for 21 of 25. A constant status choice scores 5 of 25. Both required questions pass separately. “What is holding up my dinner?” went to history, so delay evidence can be less prominent. A new evaluation set should include multilingual phrasing and ambiguous questions before changing the model.
