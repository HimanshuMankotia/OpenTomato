# Round 2 readiness

[AccioJob's India AI Open timeline](https://acciojob.com/aiopen) lists Round 2 from December 21 through December 27, including a walkthrough. The participant checklist supplies the five-day commit requirement and hard cutoff of Sunday, December 27, 2026 at 11:59 PM IST. The public page does not establish the exact unlock time, commit-day interpretation or minute of closure. Check the signed-in challenge page before submitting.

GitHub reports the public repository was created on December 21 at 14:40:57 IST. First commit `da9ac24` was made at 15:13:23 IST. More commits that day still count as one day. Preserve authored and committed timestamps. Never backdate, split changes artificially or make empty commits.

## Working calendar in India Standard Time

| Day | Meaningful work and evidence |
| --- | --- |
| Mon Dec 21 | Initial implementation, deployed queue and Postgres, tests, simulator, browser checks and project documentation |
| Tue Dec 22 | Implemented deadline-aware retries and recovery of missing wakeups. [Tests](TEST_RESULTS.md) cover unacknowledged sends, worker termination before commit, duplicate delivery, contention and fleet isolation |
| Wed Dec 23 | Tested two viewers, dropped GPS uploads, reconnect, reordered fixes and paired rider access. Audited two independent slots and delayed queue messages. Physical phone movement on HTTPS remains unverified |
| Thu Dec 24 | Replayed the [route and rush benchmarks](BENCHMARKS.md), checked radius boundaries, protected overlapping rider supply and [compared regions](DEPLOYMENT_GEOGRAPHY.md) |
| Fri Dec 25 | Evaluated support paraphrases, tested privacy, compared forecast errors, added a four-step UI guide, prepared daily public-link checks and exercised [four live scenarios](https://opentomato.vercel.app/live.html) |
| Sat Dec 26 | Verify all acceptance criteria against the latest deployed commit in a fresh browser. Prepare the submission and walkthrough. Submit only with the participant's explicit authorization |
| Sun Dec 27 | Contingency for failures before 23:59 IST. Check for confirmation of receipt |

For each work day, inspect the current branch, implement and test a useful improvement, commit only substantive verified changes, then check GitHub Actions and the corresponding Vercel deployment. Check the active local reminder and release history before starting a duplicate run.

## Final check

- Confirm public visibility, the exact unlock time and the date rule in the organizer dashboard. Compare them with GitHub creation and commit timestamps in IST.
- Run `git log --format="%h %aI %cI %s"`, inspect five actual days, and review a full-history secret scan. Confirm the deployed SHA equals the intended GitHub commit.
- Open the root, /docs and /openapi.json in a private window without Vercel or GitHub sign-in. Verify actor provisioning and the required signing secret with the walkthrough script. Never paste credentials into the submission.
- Run the PostgreSQL tests, simulator and a physical two-device trial. Observe a missed offer, later rejection, fresh fix, offline state and terminal state. Verify support answers, including an unknown cause.
- Check the README, architecture, environment template, logins, AI use log, endpoint names and tool names against the original brief. Check the event dashboard for any additional video, link, declaration or interview fields.
- Review the answers in [ARCHITECTURE.md](../ARCHITECTURE.md). Be able to demonstrate them directly from the SQL and traces. Confirm the final entry and submission receipt personally.
