#!/usr/bin/env python3
"""End-to-end check of an OIDC provider configured for obs-flow.

Plays obs-flow during one login: listens on the redirect URI, prints the authorization URL,
exchanges the returned code for a token, fetches userinfo and compares it with the expected
user and groups. Exit code 0 when they match, 1 otherwise. The token is never printed.

The provider is read from the environment, or from a dotenv file given with --env-file, with the
same settings as obs-flow: OIDC_RP_CLIENT_ID, OIDC_RP_CLIENT_SECRET, OIDC_OP_DISCOVERY_URL. The
endpoints come from the discovery document.

The redirect URI is http://127.0.0.1:<port>/oidc/callback/ and must be allowed by the
provider. The default port is the one of the development server, so both cannot run at once.
"""

import argparse
import base64
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

CALLBACK_PATH = "/oidc/callback/"
SETTINGS = (
    "OIDC_RP_CLIENT_ID",
    "OIDC_RP_CLIENT_SECRET",
    "OIDC_OP_DISCOVERY_URL",
)


def read_env_file(path):
    values = {}
    for line in Path(path).read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip("'\"")
    return values


def load_settings(env_file):
    values = read_env_file(env_file) if env_file else {}
    values.update({key: os.environ[key] for key in SETTINGS if key in os.environ})
    missing = [key for key in SETTINGS if not values.get(key)]
    if missing:
        raise SystemExit(f"Missing settings: {', '.join(missing)}")
    return values


def http_json(request):
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        body = error.read().decode(errors="replace")
        raise RuntimeError(f"{request.full_url} answered {error.code}: {body}") from None


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--env-file", help="dotenv file with the OIDC_* settings")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--expect-user", help="expected preferred_username")
    parser.add_argument("--expect-groups", help="expected groups, comma separated, any order")
    parser.add_argument("--save", help="write the userinfo JSON to this file")
    args = parser.parse_args()

    settings = load_settings(args.env_file)
    try:
        discovery = http_json(urllib.request.Request(settings["OIDC_OP_DISCOVERY_URL"]))
    except (RuntimeError, urllib.error.URLError) as error:
        raise SystemExit(f"Cannot read the discovery document: {error}") from None
    redirect_uri = f"http://127.0.0.1:{args.port}{CALLBACK_PATH}"
    result = {}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def reply(self, status, text):
            self.send_response(status)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(text.encode())

        def do_GET(self):
            url = urllib.parse.urlparse(self.path)
            if url.path != CALLBACK_PATH:
                self.reply(404, "not found\n")
                return
            query = urllib.parse.parse_qs(url.query)
            if "error" in query:
                result["error"] = f"{query['error'][0]}: {query.get('error_description', [''])[0]}"
                self.reply(400, f"authorization failed: {result['error']}\n")
                return
            if "code" not in query:
                self.reply(400, "no code in callback\n")
                return
            client = f"{settings['OIDC_RP_CLIENT_ID']}:{settings['OIDC_RP_CLIENT_SECRET']}"
            credentials = base64.b64encode(client.encode()).decode()
            try:
                token = http_json(urllib.request.Request(
                    discovery["token_endpoint"],
                    data=urllib.parse.urlencode({
                        "grant_type": "authorization_code",
                        "code": query["code"][0],
                        "redirect_uri": redirect_uri,
                    }).encode(),
                    headers={"Authorization": f"Basic {credentials}"},
                ))
                result["userinfo"] = http_json(urllib.request.Request(
                    discovery["userinfo_endpoint"],
                    headers={"Authorization": f"Bearer {token['access_token']}"},
                ))
            except RuntimeError as error:
                result["error"] = str(error)
                self.reply(502, f"check failed: {error}\n")
                return
            self.reply(200, "userinfo captured, see the terminal\n")

    authorize_url = discovery["authorization_endpoint"] + "?" + urllib.parse.urlencode({
        "client_id": settings["OIDC_RP_CLIENT_ID"],
        "response_type": "code",
        "scope": "openid email profile",
        "redirect_uri": redirect_uri,
        "state": "check",
    })
    print("Open in a private browser window and log in:")
    print(authorize_url, flush=True)

    server = HTTPServer(("127.0.0.1", args.port), Handler)
    try:
        while not result:
            server.handle_request()
    except KeyboardInterrupt:
        return 1
    finally:
        server.server_close()

    if "error" in result:
        print(f"FAIL: {result['error']}")
        print("RESULT: FAILED - OIDC login did not complete.")
        return 1

    userinfo = result["userinfo"]
    print(json.dumps(userinfo, indent=2))
    if args.save:
        Path(args.save).write_text(json.dumps(userinfo, indent=2) + "\n")
        print(f"Saved: {args.save}")

    username = userinfo.get("preferred_username")
    failures = []
    if args.expect_user and username != args.expect_user:
        failures.append(f"preferred_username is {username!r}, expected {args.expect_user!r}")
    if args.expect_groups is not None:
        expected = {g.strip() for g in args.expect_groups.split(",") if g.strip()}
        actual = userinfo.get("groups")
        if not isinstance(actual, list):
            failures.append(f"groups claim missing or not a list: {actual!r}")
        elif set(actual) != expected:
            failures.append(f"groups are {sorted(actual)}, expected {sorted(expected)}")
    print()
    for failure in failures:
        print(f"FAIL: {failure}")
    if failures:
        print(f"RESULT: FAILED - OIDC provider check found {len(failures)} problem(s).")
        return 1
    checked = []
    if args.expect_user:
        checked.append(f"user {username!r}")
    if args.expect_groups is not None:
        checked.append(f"groups {sorted(userinfo['groups'])}")
    if checked:
        print(f"RESULT: PASSED - OIDC login works; userinfo matches {' and '.join(checked)}.")
    else:
        print("RESULT: PASSED - OIDC login works; nothing compared "
              "(use --expect-user / --expect-groups).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
