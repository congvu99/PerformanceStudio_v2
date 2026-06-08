import argparse
import sys

import uvicorn

from .__about__ import __version__


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="markitdown-web",
        description="Run a local MarkItDown web interface."
    )
    parser.add_argument(
        "-v",
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
        help="show the version number and exit",
    )
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="Host to bind. Keep 127.0.0.1 for local-only use.",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8080,
        help="Port to bind.",
    )
    parser.add_argument(
        "--reload",
        action="store_true",
        help="Enable uvicorn auto-reload for development.",
    )
    args = parser.parse_args()

    if args.host not in ("127.0.0.1", "localhost"):
        print(
            "Warning: markitdown-web can read local files through path conversion. "
            "Only bind to non-localhost interfaces in a trusted environment.",
            file=sys.stderr,
        )

    uvicorn.run(
        "markitdown_web.app:create_app",
        factory=True,
        host=args.host,
        port=args.port,
        reload=args.reload,
    )


if __name__ == "__main__":
    main()
