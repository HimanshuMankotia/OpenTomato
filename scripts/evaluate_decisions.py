"""Read-only checks for support routing and advisory forecasts. No API or database traffic."""

from statistics import mean

from tomato.comparison import generate
from tomato.pressure import forecast
from tomato.support import local_intent

# Written separately from the training text. Deliberately include ambiguous vocabulary.
QUESTIONS = {
    "get_order_status": [
        "Did the restaurant accept my food?",
        "Could I get a progress update?",
        "Is the kitchen preparing my meal?",
        "Has payment gone through?",
        "Which stage has the order reached?",
    ],
    "get_rider_location": [
        "Can I see the courier on a map?",
        "What are the last GPS coordinates?",
        "Where has my delivery partner got to?",
        "Is the driver near me?",
        "Can you locate the person bringing my food?",
    ],
    "get_current_eta": [
        "How many minutes until I get my food?",
        "When should I expect the courier?",
        "What is the estimated arrival at my door?",
        "How soon can I eat?",
        "Tell me the ETA for this order.",
    ],
    "classify_delivery_delay": [
        "What is holding up my dinner?",
        "Any reason for the delay?",
        "Why has the rider stopped moving?",
        "My order is behind schedule. What happened?",
        "The meal is overdue, is something wrong?",
    ],
    "get_order_timeline": [
        "Please list the stages so far.",
        "What changed since the order was accepted?",
        "Could I see the event history?",
        "Show me the earlier updates.",
        "Can I get a timeline of this delivery?",
    ],
}


def backtest(arrivals):
    """Use at most six completed bins before each target, just like pressure.measure."""
    errors = []
    for end, actual in enumerate(arrivals):
        previous = arrivals[max(0, end - 6) : end]
        counts = {i: n for i, n in enumerate(reversed(previous)) if n}
        prediction = forecast(counts)
        if prediction is not None:
            errors.append((abs(actual - prediction["next_5m"]), abs(actual - previous[-1])))
    return len(errors), [round(mean(series), 3) for series in zip(*errors)]


def main():
    for expected, questions in QUESTIONS.items():
        misses = []
        for question in questions:
            choice = local_intent(question)
            if choice != expected:
                misses.append((question, choice))
        print(expected, len(questions) - len(misses), "/", len(questions), "misses", misses)

    for scenario in ("steady", "rush", "opposite"):
        orders, _ = generate(42, scenario, 300, 12)
        # Stop at the last full five-minute interval, then observe a half-hour lull.
        bins = [0] * (orders[-1]["ready"] // 300)
        for order in orders:
            index = order["ready"] // 300
            if index < len(bins):
                bins[index] += 1
        bins.extend([0] * 6)
        covered, mae = backtest(bins)
        print(scenario, "covered", covered, "/", len(bins), "MAE [forecast, previous bin]", mae)


if __name__ == "__main__":
    main()
