"""Create a six-digit pairing code for a Guard.

The owner token is read from the environment, so it stays out of the command line and shell history:

    export ONLYGUARDER_OWNER_TOKEN=...
    python -m tools.pairing_code guard-1 --server http://127.0.0.1:8000
"""

import argparse
import json
import os
import sys
import urllib.error
import urllib.request

OWNER_TOKEN_VARIABLE = "ONLYGUARDER_OWNER_TOKEN"


def request_code(server_url, owner_token, guard_id, opener=urllib.request.urlopen):
    """Asks the server for a pairing code and returns its JSON reply."""
    body = json.dumps({"guard_id": guard_id}).encode("utf-8")
    request = urllib.request.Request(
        server_url.rstrip("/") + "/pairing/codes",
        data=body,
        method="POST",
        headers={"Content-Type": "application/json", "X-Owner-Token": owner_token},
    )
    with opener(request, timeout=10) as response:
        return json.loads(response.read().decode("utf-8"))


def main(argv=None):
    parser = argparse.ArgumentParser(description="Create a pairing code for a Guard.")
    parser.add_argument("guard_id", help="the guard id entered on the phone, for example guard-1")
    parser.add_argument("--server", default="http://127.0.0.1:8000", help="server address")
    args = parser.parse_args(argv)

    owner_token = os.environ.get(OWNER_TOKEN_VARIABLE, "")
    if not owner_token:
        print(f"Set {OWNER_TOKEN_VARIABLE} first.", file=sys.stderr)
        return 2

    try:
        result = request_code(args.server, owner_token, args.guard_id)
    except urllib.error.HTTPError as error:
        hint = f" Check {OWNER_TOKEN_VARIABLE}." if error.code == 401 else ""
        print(f"The server refused the request (status {error.code}).{hint}", file=sys.stderr)
        return 1
    except urllib.error.URLError as error:
        print(f"The server cannot be reached: {error.reason}", file=sys.stderr)
        return 1

    print(f"Pairing code for {args.guard_id}: {result['code']}")
    print(f"It expires in {result['expires_in_seconds'] // 60} minutes and works once.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
