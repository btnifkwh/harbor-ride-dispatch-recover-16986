# Isolated trial report

Clean room contained instruction, README, task.yaml and environment only.
Withheld during solve: tests, solution, checkpoints, audit.
Network used: no. Grader mounted only after the solve phase.
Solve exit code: 0. Grader exit code: 0.
Measured total duration: 222 ms across setup, solve and grading.
Verdict: passed.

Honesty note: this is an isolation replay of the reference
submission inside this sandbox, not a fresh external model run
and not a container run, because no Docker daemon is present
in the authoring sandbox. The pinned compose file reproduces
the same isolation for a containerised trial.
