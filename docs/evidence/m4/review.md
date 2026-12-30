# M4 review rounds (read-only reviewer agent)

This review does not replace independent verification. The reviewer ran on Linux only, against the fake server,
and did not check CI or contact Coursera.

| Round | Reviewed | Verdict | Findings | Fixed in |
|---|---|---|---|---|
| 1 | ebc8c06..5d42985 | changes needed | 4 plus 1 minor | 207b564 |
| 2 | 207b564 | changes needed | all of round 1 closed; 1 new regression | 48b30e6 |
| 3 | 48b30e6 | approve | 1 minor, non-blocking | aa924d6 |

**Not reviewed:** aa924d6 (the round 3 minor fix, 3 lines in `jobs.py` plus its test) and the record commits.

Findings:
1. Round 1: a specialization was still probed against the engine's fixed course.
2. Round 1: a failed `resume()` was never retried.
3. Round 1: expiry during the address refresh with a partial gather ended `done_with_errors`, not paused.
4. Round 1: a job failing on an old sign-in marked a new one expired.
5. Round 1, minor: the job's own pre-check could cost an extra attempt.
6. Round 2: a specialization containing `learning-how-to-learn` lost that course (introduced by 207b564).
7. Round 3, minor: a cancel during the post-download check returned true but the job ended `done_with_errors`.
