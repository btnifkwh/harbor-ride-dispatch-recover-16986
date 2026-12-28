# Anti-cheat audit

Grader style: behavioural assertions on statuses, counts, integer
cents and ledger hashes. No assertion reads implementation text,
except the dedicated anti-cheat suite which scans the core for
memorised incident answers, network or process escapes and grader
awareness tokens.

Isolation: the trial clean room withheld tests, solution,
checkpoints and audit during the solve phase and mounted the
grader only afterwards. Trial verdict passed: True.

Negative controls: negative_controls=5 all_rejected=True. Partial fixes, a wiped DLQ,
ledger mutation, skipped dedup and repricing at the current
multiplier are each rejected by the grader.

Generalisation: the anti-cheat suite replays recovery on a
different seed and still requires zero ghosts, zero lag, zero
drift and an unchanged ledger, so memorising the shipped seed
cannot pass.

Compose isolation: the app service mounts only environment, the
grader service is profile gated, and neither service receives
solution, checkpoints or audit mounts during a solve run.
