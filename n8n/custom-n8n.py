#!/usr/bin/env python3
"""Wazuh -> n8n integration.

Wazuh's integrator runs this for every alert at or above <level> and passes:
  argv[1] = path to a file holding the alert JSON
  argv[2] = <api_key> (unused)
  argv[3] = <hook_url> (the n8n webhook URL)

The full alert is POSTed as JSON, unchanged, so the n8n workflow decides
what to keep, enrich and turn into a new Wazuh alert. Alerts that n8n
created itself are skipped to avoid a loop. Standard library only.
"""
import json
import sys
import urllib.request

LOG_FILE = "/var/ossec/logs/integrations.log"


def log(msg):
    try:
        with open(LOG_FILE, "a") as f:
            f.write(f"custom-n8n: {msg}\n")
    except OSError:
        pass


def main(argv):
    if len(argv) < 4:
        log(f"bad arguments: {argv}")
        return 2
    alert_file, hook_url = argv[1], argv[3]
    with open(alert_file) as f:
        alert = json.load(f)

    # Alerts that n8n itself created (rules 100200-100203, group "n8n") must not
    # be sent back to n8n, or every alert would loop forever.
    if "n8n" in (alert.get("rule") or {}).get("groups", []):
        return 0

    req = urllib.request.Request(
        hook_url,
        data=json.dumps(alert).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            if resp.status >= 300:
                log(f"n8n answered HTTP {resp.status}")
    except Exception as exc:  # never crash integratord
        log(f"could not reach n8n at {hook_url}: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
