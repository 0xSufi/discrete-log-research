from __future__ import annotations

import argparse
import os

import uvicorn

from .app import create_app


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the DLog Research coordinator")
    parser.add_argument("--host", default=os.getenv("DLOG_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.getenv("DLOG_PORT", "8000")))
    parser.add_argument("--database", default=os.getenv("DLOG_DATABASE", "data/dlog.db"))
    args = parser.parse_args()
    uvicorn.run(create_app(args.database), host=args.host, port=args.port)


if __name__ == "__main__":
    main()
