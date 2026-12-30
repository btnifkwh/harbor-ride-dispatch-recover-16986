"""Package entrypoint dispatching to replay or HTTP serve mode.

Usage inside the pinned container:
    python3 -m app replay
    python3 -m app serve
The serve mode binds the address from the environment and is
the compose api service command.  Replay is the default so a
bare container run performs the seeded incident check.
"""

import sys

from . import cli, config, server


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == "serve":
        host, port = config.api_bind(config.load_config())
        server.serve(host, port)
        return 0
    return cli.main(argv)


if __name__ == "__main__":
    sys.exit(main())
