"""Runs the server for the systemd service: python -m app.serve --data-dir PATH [--port N]."""

import argparse
from pathlib import Path
from typing import Optional

import uvicorn

from app.main import create_app

# One stalled upload or download would otherwise keep the server from stopping, until systemd ends it after 90 seconds
STOP_WITHIN_S = 10


def main(argv: Optional[list] = None) -> None:
    parser = argparse.ArgumentParser(description="Run the OnlyGuarder server.")
    parser.add_argument("--data-dir", type=Path, required=True, help="folder for the database and footage")
    parser.add_argument("--host", default="0.0.0.0", help="address to listen on")
    parser.add_argument("--port", type=int, default=8000, help="port to listen on")
    args = parser.parse_args(argv)
    # Without ws="none", uvicorn loads the package websockets at every start, and a faulty one would stop the server
    uvicorn.run(
        create_app(data_dir=args.data_dir), host=args.host, port=args.port, ws="none", timeout_graceful_shutdown=STOP_WITHIN_S,
    )


if __name__ == "__main__":
    main()
