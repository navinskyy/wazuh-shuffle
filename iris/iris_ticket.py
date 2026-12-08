# Shuffle node "iris_ticket" (Shuffle Tools -> Execute Python).
# Paste this whole file into the "code" field, then set IRIS_URL and IRIS_API_KEY.
#
# It reads the summary from the build_summary node and creates a ticket
# (an alert) in DFIR-IRIS. If an open IRIS alert already exists for the same
# source IP (or the same rule and host), it adds a comment to that alert
# instead, so a brute force with 50 hits is one ticket, not 50.
#
# Shuffle rules for this code: do not use the dollar sign or two curly braces
# in a row anywhere except the one node reference below.

import json
import requests
import urllib3

IRIS_URL = "https://<VM_IP>:8443"      # DFIR-IRIS address, as seen from Shuffle
IRIS_API_KEY = "<IRIS_API_KEY>"        # from ~/iris-web/.env (IRIS_ADM_API_KEY)
CUSTOMER_ID = 1                        # 1 = IrisInitialClient, the default customer
OPEN_STATUSES = [2, 3, 4, 5]           # New, Assigned, In progress, Pending
STATUS_NEW = 2

IRIS_URL = IRIS_URL.strip().rstrip("/")
if "<" in IRIS_URL or "<" in IRIS_API_KEY or IRIS_URL.count(":") != 2:
    print(json.dumps({"action": "error", "reason": "Set IRIS_URL like https://192.168.1.10:8443 (with the colon before the port) and IRIS_API_KEY at the top of this node", "IRIS_URL": IRIS_URL}))
    exit()

urllib3.disable_warnings()
session = requests.Session()
session.verify = False                 # IRIS uses a self-signed certificate in the lab
session.headers.update({"Authorization": "Bearer " + IRIS_API_KEY,
                        "Content-Type": "application/json"})

raw = r'''$build_summary.message'''
try:
    s = json.loads(raw)
except Exception:
    print(json.dumps({"action": "error", "reason": "could not read build_summary output", "raw": raw[:500]}))
    exit()

if s.get("skip"):
    print(json.dumps({"action": "skipped", "reason": s.get("reason", "")}))
    exit()


def iris(method, path, **kwargs):
    r = session.request(method, IRIS_URL + path, timeout=20, **kwargs)
    try:
        body = r.json()
    except Exception:
        body = {"status": "error", "message": r.text[:300]}
    if r.status_code >= 400 or body.get("status") != "success":
        raise RuntimeError(path + " -> HTTP " + str(r.status_code) + ": " + str(body.get("message")) + " " + str(body.get("data", ""))[:300])
    return body.get("data")


def lookup_id(path, name_field, id_field, wanted):
    try:
        for item in iris("GET", path) or []:
            if str(item.get(name_field, "")).lower() == wanted.lower():
                return item.get(id_field)
    except Exception:
        pass
    return None


# 1. Is there already an open ticket for this attacker / rule?
existing = None
try:
    found = iris("GET", "/alerts/filter", params={"source_reference": s["dedup_key"], "per_page": 20, "sort": "desc"})
    for a in (found or {}).get("alerts", []):
        if a.get("alert_source_ref") == s["dedup_key"] and a.get("alert_status_id") in OPEN_STATUSES:
            existing = a
            break
except Exception as e:
    print(json.dumps({"action": "error", "reason": "IRIS search failed: " + str(e)}))
    exit()

if existing:
    alert_id = existing["alert_id"]
    comment = "Repeat Wazuh alert received.\n\n" + s["summary_text"]
    iris("POST", "/alerts/" + str(alert_id) + "/comments/add", json={"comment_text": comment})
    # Raise the ticket's severity if the new hit is worse.
    if s["severity_id"] > (existing.get("alert_severity_id") or 0):
        try:
            iris("POST", "/alerts/update/" + str(alert_id), json={"alert_severity_id": s["severity_id"]})
        except Exception:
            pass
    print(json.dumps({"action": "commented", "alert_id": alert_id,
                      "link": IRIS_URL + "/alerts?alert_ids=" + str(alert_id),
                      "title": existing.get("alert_title"), "severity": s["severity"],
                      "summary_text": s["summary_text"]}))
    exit()

# 2. No open ticket, so create one.
tags = ["wazuh", "rule-" + s["rule_id"]] + s.get("mitre_ids", [])
ticket = {
    "alert_title": s["title"],
    "alert_description": s["summary_text"],
    "alert_source": "Wazuh",
    "alert_source_ref": s["dedup_key"],
    "alert_source_link": "",
    "alert_source_content": s.get("raw_alert", {}),
    "alert_severity_id": s["severity_id"],
    "alert_status_id": STATUS_NEW,
    "alert_customer_id": CUSTOMER_ID,
    "alert_tags": ",".join(tags),
    "alert_note": "Created automatically by Shuffle from Wazuh alert " + s.get("wazuh_alert_id", ""),
    "alert_context": {
        "rule_id": s["rule_id"],
        "level": s["level"],
        "host": s["host"],
        "agent_id": s["agent_id"],
        "srcip": s["srcip"],
        "srcuser": s["srcuser"],
        "mitre": ", ".join(s.get("mitre_ids", [])),
        "wazuh_alert_id": s.get("wazuh_alert_id", ""),
    },
}
if s.get("event_time"):
    # IRIS wants an ISO time without the Wazuh "+0800" style offset.
    ticket["alert_source_event_time"] = s["event_time"][:19]

iocs = []
if s.get("srcip"):
    ioc_type = lookup_id("/manage/ioc-types/list", "type_name", "type_id", "ip-src")
    ioc = {"ioc_value": s["srcip"], "ioc_description": "Source IP from Wazuh rule " + s["rule_id"], "ioc_tlp_id": 2}
    if ioc_type:
        ioc["ioc_type_id"] = ioc_type
    iocs.append(ioc)

assets = []
asset_type = lookup_id("/manage/asset-type/list", "asset_name", "asset_id", "Linux - Server")
asset = {"asset_name": s["host"], "asset_description": "Wazuh agent " + s["agent_id"]}
if asset_type:
    asset["asset_type_id"] = asset_type
assets.append(asset)

try:
    created = iris("POST", "/alerts/add", json=dict(ticket, alert_iocs=iocs, alert_assets=assets))
except Exception as first_error:
    # If IRIS rejects an IOC or asset (for example an IPv6 like ::1), create the ticket without them.
    try:
        created = iris("POST", "/alerts/add", json=ticket)
    except Exception as e:
        print(json.dumps({"action": "error", "reason": str(e), "first_error": str(first_error)}))
        exit()

alert_id = created.get("alert_id")
print(json.dumps({"action": "created", "alert_id": alert_id,
                  "link": IRIS_URL + "/alerts?alert_ids=" + str(alert_id),
                  "title": s["title"], "severity": s["severity"],
                  "summary_text": s["summary_text"]}))
