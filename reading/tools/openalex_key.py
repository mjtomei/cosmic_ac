#!/usr/bin/env python3
"""Request a free OpenAlex API key for the person running this, and store it
where citegraph.py reads it. The e-mail address is NOT in this file: the
person supplies it in the OPENALEX_EMAIL environment variable when running it.

    OPENALEX_EMAIL=you@yourdomain python3 reading/tools/openalex_key.py

OpenAlex e-mails that address an activation link; the key starts working when
the link is clicked (within 7 days). The key is written to
~/.config/citegraph/openalex_api_key with mode 600 and is never printed.
"""
import json
import os
import sys
import urllib.error
import urllib.request
import uuid

email = os.environ.get("OPENALEX_EMAIL", "").strip()
if not email:
    sys.exit("Set OPENALEX_EMAIL to the address the activation link should go to.")
body = json.dumps({"email": email, "agent": "Claude Code"}).encode()
req = urllib.request.Request("https://api.openalex.org/api-keys", data=body, method="POST",
                             headers={"Content-Type": "application/json", "Idempotency-Key": str(uuid.uuid4()),
                                      "User-Agent": "citegraph/1.0 (reading-pipeline script)"})
try:
    with urllib.request.urlopen(req, timeout=60) as resp:
        code, data = resp.status, json.loads(resp.read())
except urllib.error.HTTPError as err:
    code = err.code
    try:
        data = json.loads(err.read())
    except Exception:
        data = {}
key = data.pop("api_key", None)
data.pop("email", None)
print("HTTP %s" % code)
for k, v in data.items():
    print("%s: %s" % (k, v))
if key:
    d = os.path.expanduser("~/.config/citegraph")
    os.makedirs(d, mode=0o700, exist_ok=True)
    fd = os.open(os.path.join(d, "openalex_api_key"), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    os.write(fd, key.encode())
    os.close(fd)
    print("Key stored in ~/.config/citegraph/openalex_api_key (not shown). It works after the e-mailed link is clicked.")
else:
    print("No key returned. If the address already has an OpenAlex account, copy the key from "
          "openalex.org/settings/api-key into ~/.config/citegraph/openalex_api_key.")
