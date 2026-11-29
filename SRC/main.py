"""ClassChat entry point. Chooses the server or the command-line client."""

from __future__ import annotations

import argparse

from classchat.cli import run
from classchat.server import serve


def _port(value: str) -> int:
    try:
        port = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            "port must be an integer from 1 through 65535"
        ) from exc
    if port < 1 or port > 65535:
        raise argparse.ArgumentTypeError("port must be an integer from 1 through 65535")
    return port


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="classchat")
    subcommands = parser.add_subparsers(dest="role", required=True)

    server_parser = subcommands.add_parser("server")
    client_parser = subcommands.add_parser("client")
    for subparser in (server_parser, client_parser):
        subparser.add_argument("--host", required=True)
        subparser.add_argument("--port", required=True, type=_port)
    client_parser.add_argument("--gui", action="store_true")

    args = parser.parse_args(argv)
    if args.role == "server":
        serve(args.host, args.port)
    else:
        run(args.host, args.port, gui=args.gui)


if __name__ == "__main__":
    main()
