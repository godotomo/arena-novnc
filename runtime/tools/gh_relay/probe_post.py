#!/usr/bin/env python3
"""Post encrypted probe fixture to active public relay, without access to the key."""
import json
import os
import urllib.request

repo = os.environ["RELAY_REPO"]
token = os.environ["GH_TOKEN"]
base = "https://api.github.com/repos/" + repo + "/contents/"
def get(name):
    req = urllib.request.Request(base + name + "?ref=bus", headers={
        "Authorization": "Bearer " + token,
        "Accept": "application/vnd.github.raw", "User-Agent": "relay-probe"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read()
url = json.loads(get("status.json"))["url"]
req = urllib.request.Request(url + "/i", data=get("probe.json"), method="POST",
                             headers={"Content-Type": "application/json"})
with urllib.request.urlopen(req, timeout=30) as response:
    if response.status != 202:
        raise RuntimeError("relay tidak menerima probe")
    print("Probe diterima tunnel:", response.status)
