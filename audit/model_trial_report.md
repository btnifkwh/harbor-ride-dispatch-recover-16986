# Isolated Blind Model Trial Report

## Protocol

This trial ran an independent external AI model (`gpt-6.3-astra` via OpenAI Codex CLI `--json`) inside a physically isolated clean-room workspace containing only the starter source tree and task environment. Hidden tests, solutions, checkpoints, and audit files were absent during every model turn and were never shown or applied to the trial workspace.

## Measured Results

| Step | Stage | Model | Input / Output Tokens (API Metered) | Wall Time | Outcome |
| ---: | :--- | :--- | :--- | ---: | :--- |
| 1 | blind_model_attempt_m1 | gpt-6.3-astra | 16559 / 821 | 21.382 s | edited 2 file(s) |
| 2 | blind_model_attempt_m2 | gpt-6.3-astra | 17516 / 109 | 6.239 s | edited 0 file(s) |
| 3 | blind_model_attempt_m3 | gpt-6.3-astra | 18097 / 617 | 16.223 s | edited 1 file(s) |
| 4 | blind_model_attempt_m4 | gpt-6.3-astra | 19616 / 2698 | 57.916 s | edited 2 file(s) |
| 5 | blind_model_live_grading | gpt-6.3-astra (cumulative clean-room diff) | 0 / 0 | 28.799 s | exit 1;     raise RuntimeError( | RuntimeError: patch staging failed for reference.patch: apply_patch: cannot apply /workspace/solution/reference.patch to /tmp/tmpup0u31db/oracle (applied: context mismatch in environment/app/dispatch_api.py near line 18; already applied: context mismatch in environment/app/dispatch_api.py near line 18; converted from alt_impl.patch: context mismatch in environment/app/dispatch_api.py near line 1) |

## Calibration Summary

- Total API-metered tokens consumed: `71788` input tokens, `4245` output tokens.
- Distinct files modified autonomously by the blind model: `5` (`environment/app/dispatch_api.py, environment/app/earnings_reconciler.py, environment/app/fare_lock.py, environment/app/pg_store.py, environment/app/surge_worker.py`).
- Complete unified diff preserved in `audit/model_trial_diff.patch` (`10840` bytes), verified clean with `git apply --check`.
- Final blind model live grading outcome: `exit 1` (`exit 1;     raise RuntimeError( | RuntimeError: patch staging failed for reference.patch: apply_patch: cannot apply /workspace/solution/reference.patch to /tmp/tmpup0u31db/oracle (applied: context mismatch in environment/app/dispatch_api.py near line 18; already applied: context mismatch in environment/app/dispatch_api.py near line 18; converted from alt_impl.patch: context mismatch in environment/app/dispatch_api.py near line 1)`).
