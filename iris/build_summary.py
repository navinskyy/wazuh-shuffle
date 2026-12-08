# Shuffle node "build_summary" (Shuffle Tools -> Execute Python).
# Paste this whole file into the "code" field.
#
# It reads the Wazuh alert that reached the Webhook, decides whether it is
# important enough for a ticket, and prints a clean summary as JSON. The next
# node (iris_ticket) reads that JSON as its input.
#
# Shuffle rules for this code: do not use the dollar sign or two curly braces
# in a row anywhere except the one webhook reference below, because Shuffle
# treats them as its own variables and templates.

import json

MIN_LEVEL = 10           # tickets only for Wazuh rule level >= this
ALWAYS_RULES = ["5712"]  # rule IDs that always get a ticket (5712 = SSH brute force)
SKIP_RULES = []          # rule IDs that never get a ticket

raw = r'''$exec'''
try:
    hook = json.loads(raw)
except Exception:
    hook = {}

# Wazuh's shuffle integration wraps the alert in "all_fields".
# A direct test POST may send the alert itself, so accept both.
alert = hook.get("all_fields") or hook
rule = alert.get("rule") or {}
agent = alert.get("agent") or {}
data = alert.get("data") or {}
mitre = rule.get("mitre") or {}

rule_id = str(rule.get("id", hook.get("rule_id", "")))
try:
    level = int(rule.get("level", 0))
except Exception:
    level = 0

if rule_id in SKIP_RULES or (level < MIN_LEVEL and rule_id not in ALWAYS_RULES):
    print(json.dumps({"skip": True, "reason": "rule " + rule_id + " level " + str(level) + " is below the ticket threshold"}))
    exit()

if level >= 13:
    severity, severity_id = "Critical", 6
elif level >= 10:
    severity, severity_id = "High", 5
elif level >= 7:
    severity, severity_id = "Medium", 4
else:
    severity, severity_id = "Low", 3

description = (rule.get("description") or hook.get("title") or "Wazuh alert").strip().rstrip(".")
host = agent.get("name") or "unknown-host"
srcip = data.get("srcip") or ""
srcuser = data.get("srcuser") or data.get("dstuser") or ""
techniques = ", ".join(mitre.get("id") or [])
technique_names = ", ".join(mitre.get("technique") or [])
tactics = ", ".join(mitre.get("tactic") or [])
event_time = alert.get("timestamp") or hook.get("timestamp") or ""
full_log = alert.get("full_log") or hook.get("text") or ""

title = description
if srcip:
    title = title + " from " + srcip
title = title + " on " + host

# Repeats with the same key are added to the open ticket instead of a new one.
if srcip:
    dedup_key = "wazuh-src:" + srcip
else:
    dedup_key = "wazuh-rule:" + rule_id + ":" + host

lines = [
    "Severity: " + severity + " (Wazuh level " + str(level) + ")",
    "Rule: " + rule_id + " - " + description,
    "Host: " + host + " (agent " + str(agent.get("id", "?")) + ")",
    "Source IP: " + (srcip or "-"),
    "User: " + (srcuser or "-"),
    "MITRE: " + (techniques or "-") + ((" " + technique_names) if technique_names else "") + ((" / " + tactics) if tactics else ""),
    "Time: " + (event_time or "-"),
    "Log: " + (full_log or "-"),
]

print(json.dumps({
    "skip": False,
    "title": title,
    "severity": severity,
    "severity_id": severity_id,
    "level": level,
    "rule_id": rule_id,
    "rule_description": description,
    "rule_groups": rule.get("groups") or [],
    "host": host,
    "agent_id": str(agent.get("id", "")),
    "srcip": srcip,
    "srcuser": srcuser,
    "mitre_ids": mitre.get("id") or [],
    "mitre_tactics": mitre.get("tactic") or [],
    "event_time": event_time,
    "full_log": full_log,
    "wazuh_alert_id": str(alert.get("id") or hook.get("id") or ""),
    "dedup_key": dedup_key,
    "summary_text": "\n".join(lines),
    "raw_alert": alert,
}))
