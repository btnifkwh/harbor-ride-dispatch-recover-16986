"""Operator command line for incident replay.

Running the module replays the seeded synthetic incident,
prints the recovery summary as JSON, and exits zero only when
every service level holds, so the same command gates the
container replay and clean room checks.  When live backing
services are configured the replay also persists and caches
the run through the same path the HTTP service uses.
"""

import json
import sys

from . import config, metrics, reporting, seed_data


def format_summary(result):
    """Pretty summary text shared with the recovery result."""
    return reporting.pretty_summary(result)


def replay(seed=seed_data.SEED, cfg=None):
    """Replay one seeded incident and return the run result."""
    from . import recovery

    dataset = seed_data.build_dataset(seed)
    result = recovery.run_recovery(dataset)
    cfg = config.load_config() if cfg is None else cfg
    if config.live_infra_configured(cfg):
        recovery.persist_and_cache(dataset, result, cfg,
                                   snapshot_key="seed-replay")
    return result


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    seed = seed_data.SEED
    if argv:
        if argv[0] in ("replay", "run"):
            argv = argv[1:]
        if argv:
            try:
                seed = int(argv[0])
            except ValueError:
                print("usage: python3 -m app [replay] [seed]",
                      file=sys.stderr)
                return 2
    result = replay(seed)
    print(format_summary(result))
    print(reporting.status_line(result), file=sys.stderr)
    return 0 if metrics.slo_met(result) else 1


if __name__ == "__main__":
    sys.exit(main())
