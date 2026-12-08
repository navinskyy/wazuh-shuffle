<div align="center">

# 🛡️ Wazuh × Shuffle SOAR Integration Lab

**Automated alerting pipeline: Wazuh detects an attack → Shuffle orchestrates → alerts land on a custom web dashboard.**

![Wazuh](https://img.shields.io/badge/Wazuh-4.12-3b82f6?style=for-the-badge&logo=wazuh&logoColor=white)
![Shuffle](https://img.shields.io/badge/Shuffle-SOAR-f97316?style=for-the-badge)
![Rocky Linux](https://img.shields.io/badge/Rocky_Linux-9.5-10b981?style=for-the-badge&logo=rockylinux&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-Compose-2496ed?style=for-the-badge&logo=docker&logoColor=white)
![AlertBoard](https://img.shields.io/badge/AlertBoard-Python-ffd43b?style=for-the-badge&logo=python&logoColor=black)

</div>

---

## 📖 Table of Contents

1. [Overview](#-overview)
2. [Architecture](#-architecture)
3. [Lab Environment](#-lab-environment)
4. [Part 1: Prepare the VM](#-part-1--prepare-the-vm)
5. [Part 2: Install Wazuh](#-part-2--install-wazuh-all-in-one)
6. [Part 3: Install Docker](#-part-3--install-docker)
7. [Part 4: Install Shuffle](#-part-4--install-shuffle-soar)
8. [Part 5: Create the Shuffle Workflow](#-part-5--create-the-shuffle-workflow)
9. [Part 6: Connect Wazuh to Shuffle](#-part-6--connect-wazuh-to-shuffle)
10. [Part 7: Build the AlertBoard Dashboard](#-part-7--build-the-alertboard-dashboard)
11. [Part 8: Brute-Force Attack Test](#-part-8--brute-force-attack-test)
12. [Part 9: n8n Creates Alerts in Wazuh (optional)](#-part-9-n8n-creates-alerts-in-wazuh-optional)
13. [Part 10: Shuffle Creates Tickets in DFIR-IRIS](#-part-10-shuffle-creates-tickets-in-dfir-iris)
14. [Troubleshooting](#-troubleshooting)
15. [Lessons Learned](#-lessons-learned)
16. [Next Labs](#-next-labs)

---

## 🔎 Overview

This lab connects **Wazuh** (an open-source SIEM/XDR) to **Shuffle** (an open-source SOAR platform). Every Wazuh alert above a chosen severity is pushed to a Shuffle **webhook**. A Shuffle **workflow** then forwards the alert to **AlertBoard**, a small self-hosted web dashboard built for this lab, so analysts see alerts on a live page instead of watching the raw Wazuh console.

Instead of a third-party notifier like Discord or Slack, the alerts are sent to a **custom Python dashboard** running on the same VM. It needs no external accounts, works entirely on the lab network, and demonstrates exactly how a SOAR tool can hand data to any HTTP endpoint you control.

| Component | Role in the lab |
|---|---|
| **Wazuh Manager** | Collects logs, matches detection rules, and generates alerts |
| **Wazuh Indexer / Dashboard** | Stores alerts and provides the web UI |
| **Shuffle** | Receives alerts through a webhook and runs automation workflows |
| **AlertBoard** | Custom Python web dashboard that stores and displays the alerts |

> [!NOTE]
> In this lab Wazuh, Shuffle and AlertBoard all run on the **same VM** to save resources. In production they would normally run on separate servers.

---

## 🧭 Architecture

```mermaid
flowchart LR
    A[👤 Attacker<br/>SSH brute force] -->|failed logins| B[🖥️ Rocky Linux VM<br/>sshd logs]
    B --> C[🛡️ Wazuh Manager<br/>rules 5710 / 5712]
    C -->|integration: shuffle<br/>alert JSON| D[🔗 Shuffle Webhook<br/>:3001]
    D --> E[⚙️ Shuffle Workflow<br/>Http POST $exec]
    E -->|POST /api/alerts| F[📊 AlertBoard<br/>:8088]
    C --> G[(📊 Wazuh Indexer<br/>:9200)]
    G --> H[🖥️ Wazuh Dashboard<br/>:443]
```

### Port map (single VM)

| Service | Port | Notes |
|---|---|---|
| Wazuh Dashboard | `443/tcp` | `https://<VM_IP>` |
| Wazuh agent connection | `1514/tcp` | Agents send events here |
| Wazuh agent enrollment | `1515/tcp` | |
| Wazuh API | `55000/tcp` | Used later for active response |
| Wazuh Indexer | `9200/tcp` | ⚠️ Conflicts with Shuffle's OpenSearch |
| Shuffle UI (HTTP) | `3001/tcp` | Webhook endpoint used by Wazuh |
| Shuffle UI (HTTPS) | `3443/tcp` | `https://<VM_IP>:3443` |
| Shuffle OpenSearch | `9201/tcp` | **Remapped** from 9200 to avoid the conflict |
| **AlertBoard** | `8088/tcp` | `http://<VM_IP>:8088` — custom dashboard |
| n8n (optional) | `5678/tcp` | `http://<VM_IP>:5678` — see [Part 9](#-part-9-n8n-creates-alerts-in-wazuh-optional) |
| DFIR-IRIS | `8443/tcp` | `https://<VM_IP>:8443` — ticketing, see [Part 10](#-part-10-shuffle-creates-tickets-in-dfir-iris) |

---

## 🧪 Lab Environment

| Item | Value |
|---|---|
| Hypervisor | VMware Workstation |
| Guest OS | Rocky Linux 9.5 (Blue Onyx) |
| CPU | 4 vCPU |
| RAM | **16 GB** (Wazuh + Shuffle together; never more than the host has) |
| Disk | **60 GB** recommended (30 GB fills up quickly) |
| Network | NAT |
| Example VM IP | `<VM_IP>` (replace with your own everywhere below) |

> [!IMPORTANT]
> Disk space matters. Wazuh's indexer, Shuffle's OpenSearch and Shuffle's app images all grow over time. When the disk passes **~90%**, OpenSearch switches to **read-only**, Shuffle can no longer save workflows, and Wazuh can stop recording new alerts. This lab started on a 30 GB disk and had to be expanded to 60 GB — see [Troubleshooting → Expanding the VM disk](#-troubleshooting).

---

## 🧰 Part 1: Prepare the VM

### 1.1 Find the VM's IP address
```bash
ip -br -4 a
```
Use the address on the real interface (for example `ens160`). Ignore `lo`, `docker0`, `br-*` and `veth*`.

### 1.2 Kernel and swap settings (required by OpenSearch)
```bash
sysctl -w vm.max_map_count=262144
echo "vm.max_map_count=262144" >> /etc/sysctl.conf
swapoff -a
```

### 1.3 Basic tools
```bash
dnf install -y git curl nano
```

---

## 🛡️ Part 2: Install Wazuh (all-in-one)

Install Wazuh **before** Shuffle. Shuffle's optional `tenzir-node` container also wants port `1514`, and Wazuh must own that port.

```bash
cd ~
curl -sO https://packages.wazuh.com/4.12/wazuh-install.sh
bash wazuh-install.sh -a
```

- Takes about **10–20 minutes**.
- A warning that Rocky Linux is not a "recommended system" is expected and harmless.
- At the end, the installer prints the dashboard credentials. **Save the password.**

```text
INFO: --- Summary ---
INFO: You can access the web interface https://<VM_IP>:443
    User: admin
    Password: <generated-password>
INFO: Installation finished.
```

Lost the password? Recover it with:
```bash
tar -O -xvf wazuh-install-files.tar wazuh-install-files/wazuh-passwords.txt
```

### 2.1 Verify
```bash
systemctl is-active wazuh-manager wazuh-indexer wazuh-dashboard
```
All three should print `active`. Open `https://<VM_IP>` and log in as `admin`.

> [!TIP]
> Dashboard times out but the services are `active`? firewalld is probably blocking port 443. See [Troubleshooting](#-troubleshooting) → *Wazuh dashboard times out, but Shuffle (3443) works*.

---

## 🐳 Part 3: Install Docker

```bash
dnf install -y dnf-plugins-core
dnf config-manager --add-repo https://download.docker.com/linux/rhel/docker-ce.repo
dnf install -y docker-ce docker-ce-cli containerd.io docker-compose-plugin
systemctl enable --now docker
docker --version
```

### 3.1 Open the firewall (do this **before** starting Shuffle)
```bash
systemctl enable --now firewalld
firewall-cmd --permanent --add-port={443,1514,1515,55000,3001,3443,8088}/tcp
firewall-cmd --reload
systemctl restart docker
firewall-cmd --list-ports
```
Port `8088` is opened here for the AlertBoard dashboard built in Part 7.

> [!WARNING]
> Starting or restarting `firewalld` while Docker is running **wipes Docker's network rules**. The Shuffle UI still loads, but it can't reach its backend ("Failed to save the workflow. Is the network down?"). **Always run `systemctl restart docker` after touching firewalld.**

---

## ⚙️ Part 4: Install Shuffle SOAR

### 4.1 Clone Shuffle
```bash
cd ~
git clone https://github.com/Shuffle/Shuffle.git
cd Shuffle
```

### 4.2 Fix the port conflict with Wazuh
Shuffle's OpenSearch publishes port `9200`, which the Wazuh Indexer already uses. Remap **only the OpenSearch service** to `9201`:

```bash
sed -i 's/9200:9200/9201:9200/' docker-compose.yml
grep -n -E '920|FRONTEND_PORT' docker-compose.yml
```

Expected result:
```text
28:      - "${FRONTEND_PORT}:80"
29:      - "${FRONTEND_PORT_HTTPS}:443"
109:      - 9201:9200
```

> [!CAUTION]
> Don't edit the `frontend:` ports. Replacing `"${FRONTEND_PORT}:80"` removes port **3001**, which Wazuh needs to reach the webhook.

### 4.3 Start Shuffle
```bash
docker compose up -d
docker ps --format '{{.Names}}  {{.Status}}'
```
`shuffle-frontend`, `shuffle-backend`, `shuffle-opensearch`, `shuffle-orborus` and `shuffle-security` should all be `Up`.

> [!NOTE]
> Orborus may log errors about `tenzir-node` failing to bind `0.0.0.0:1514`. That's expected: Wazuh owns 1514. Tenzir only powers Shuffle's optional *Pipelines* feature and isn't needed here. The Admin → Locations page may show Orborus as **Stopped** — the basic Webhook → Http workflow still runs without it.

### 4.4 Open the UI
Go to `https://<VM_IP>:3443`, accept the self-signed certificate, and create the admin account.

---

## 🔗 Part 5: Create the Shuffle Workflow

1. Go to **Workflows → Create Workflow**, name it `wazuh alerts`, and click **Create from scratch**.
2. In the left panel under **Triggers**, drag **Webhook** onto the canvas.
3. Click the webhook node:
   - Copy the **Webhook URI**.
   - Click **Start** so it listens.
4. Click **Save**.

The URI looks like:
```text
https://<VM_IP>:3443/api/v1/hooks/webhook_xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx
```

> [!TIP]
> For Wazuh, change the start of the URL to **`http://<VM_IP>:3001`**. Wazuh's integration script can fail on Shuffle's self-signed HTTPS certificate, and plain HTTP on 3001 avoids that.

---

## 🤝 Part 6: Connect Wazuh to Shuffle

Wazuh ships with a built-in `shuffle` integration. Point it at the webhook.

### 6.1 Back up and edit the manager config
```bash
cp /var/ossec/etc/ossec.conf /var/ossec/etc/ossec.conf.bak
nano /var/ossec/etc/ossec.conf
```

### 6.2 Add the integration block
Paste it on the empty line **right below the first `<ossec_config>`**:

```xml
<ossec_config>
  <integration>
    <name>shuffle</name>
    <hook_url>http://<VM_IP>:3001/api/v1/hooks/webhook_<YOUR-WEBHOOK-ID></hook_url>
    <level>5</level>
    <alert_format>json</alert_format>
  </integration>

  <global>
    ...
```

| Tag | Meaning |
|---|---|
| `name` | Must be `shuffle` (uses `/var/ossec/integrations/shuffle`) |
| `hook_url` | Your Shuffle webhook, on one line |
| `level` | Minimum rule level to forward. `3` = everything (noisy), `5` = good for demos, `7`+ = medium to critical only |
| `alert_format` | Must be `json` |

Save with **Ctrl+O → Enter → Ctrl+X**.

> [!CAUTION]
> Three edits break the manager and stop it restarting: leaving the placeholder `<VM_IP>` / `<YOUR-WEBHOOK-ID>` angle brackets in, breaking the top comment's closing `-->`, or pasting a **second** `<global>` block. Keep only one `<global>` section, and replace every placeholder with real values.

### 6.3 Restart and verify
```bash
systemctl restart wazuh-manager && systemctl is-active wazuh-manager
```

### 6.4 Confirm alerts arrive
In Shuffle, open the workflow and click **Debug**. Every Wazuh alert creates a new **run** with a webhook icon, and the webhook node's counter goes up.

### 6.5 What Wazuh sends
```json
{
  "severity": 2,
  "pretext": "WAZUH Alert",
  "title": "sshd: Attempt to login using a non-existent user",
  "text": "Invalid user fakeuser from 127.0.0.1 port 51234",
  "rule_id": "5710",
  "timestamp": "2026-10-26T14:32:45.076+0800",
  "id": "1792737165.1810307",
  "all_fields": {
    "rule":  { "level": 5, "id": "5710", "groups": ["sshd", "authentication_failed"] },
    "agent": { "id": "000", "name": "localhost.localdomain" },
    "data":  { "srcip": "127.0.0.1", "srcuser": "fakeuser" }
  }
}
```

Use any field in later actions with `$exec`:

| Variable | Example value |
|---|---|
| `$exec.title` | `sshd: Attempt to login using a non-existent user` |
| `$exec.all_fields.rule.level` | `5` |
| `$exec.all_fields.agent.name` | `localhost.localdomain` |
| `$exec.all_fields.data.srcip` | `127.0.0.1` |
| `$exec.all_fields.data.srcuser` | `fakeuser` |
| `$exec.timestamp` | `2026-10-26T14:32:45.076+0800` |

### 6.6 Understanding agents: `000` (the manager) vs enrolled agents

Every alert in Wazuh belongs to **one agent**, and an agent is **a monitored machine** — it reports what happens *on itself*, not who attacked it.

| Agent | Machine | How it got there | What it reports |
|---|---|---|---|
| `000` | The Rocky VM (the **manager**) | **Automatic** — the manager always monitors itself | VM log sources, including **SSH login attempts** |
| `001` | A Windows PC (e.g. `WINHACKER-42`) | **Enrolled** with the Wazuh agent installer | Windows logons (event 4625), registry/FIM, etc. |

Key points this lab makes clear:

- **Agent `000` is not something you install.** Installing the Wazuh manager (Part 2) automatically creates it. That's why SSH alerts work before any agent is enrolled.
- **The alert lands on the *target* machine, not the attacker.** When the Windows PC (`208.8.8.1`) brute-forces the VM's SSH, the alert is logged under **agent `000`** (the VM), because the failed login happened *on the VM*. The attacker is identified by the **`data.srcip`** field, not by the agent.
- **Agent `000` is not in the "Explore agent" picker.** That picker only lists *enrolled* agents (like the Windows PC). To see the manager's own events, open **☰ menu → Threat Hunting** (the global view, not the per-agent page). If an `agent.id` filter is **pinned**, click the 📌 pin icon next to the agent name (top right) to unpin it first.

> [!TIP]
> Quick search to see the SSH authentication failures on the manager:
> ```
> rule.groups:authentication_failed
> ```
> The *Top 5 agents* panel will show `localhost.localdomain` (agent `000`), and *Top MITRE* will show **Password Guessing / SSH** (T1110).

<details>
<summary><b>Enrolling another agent (Windows / Linux)</b></summary>

**Windows** (PowerShell as Administrator):
```powershell
msiexec.exe /i wazuh-agent-4.12.0.msi /q WAZUH_MANAGER="<VM_IP>" WAZUH_AGENT_NAME="WINHACKER-42"
NET START WazuhSvc
```

**Linux**:
```bash
sudo WAZUH_MANAGER="<VM_IP>" rpm -ihv wazuh-agent-4.12.0-1.x86_64.rpm
sudo systemctl enable --now wazuh-agent
```

The new agent then appears under **☰ menu → Agents** as `active`. To generate a Windows authentication-failure test (event 4625 → rule 60122) with fake users so no real account locks:
```powershell
1..10 | ForEach-Object { cmd /c "net use \\127.0.0.1\IPC`$ /user:hacker$_ Wrong_Pass_123! 1>nul 2>nul" }
```
</details>

---

## 📊 Part 7: Build the AlertBoard Dashboard

AlertBoard is a small web dashboard that receives alerts from Shuffle and displays them live. It is a single Python file ([`alertboard.py`](alertboard.py)) that uses only the standard library — nothing to `pip install` — and stores alerts in a local SQLite database.

**Features**
- Severity count cards (Critical / High / Medium / Low) using Wazuh's level ranges.
- A table of time, level, rule ID, description, agent, source IP, user and MITRE technique.
- Live search and a "Clear all" button; the page auto-refreshes every 5 seconds.
- Click a row to see the full raw alert JSON.

### 7.1 Deploy the script
Copy [`alertboard.py`](alertboard.py) to the VM, then:
```bash
mkdir -p /opt/alertboard && mv alertboard.py /opt/alertboard/
```

### 7.2 Run it as a service
```bash
cat > /etc/systemd/system/alertboard.service <<'EOF'
[Unit]
Description=AlertBoard
After=network.target

[Service]
ExecStart=/usr/bin/python3 /opt/alertboard/alertboard.py
Restart=always

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable --now alertboard
```

### 7.3 Confirm it's up
```bash
curl -s localhost:8088/health        # -> {"ok": true}
```
Open **`http://<VM_IP>:8088`** in a browser (plain HTTP, not HTTPS). Port `8088` was opened in [Part 3](#-part-3--install-docker).

### 7.4 Point the Shuffle workflow at AlertBoard
1. Drag **Http** from *Your Apps* onto the canvas.
2. Connect **Webhook 1 → Http 1**.
3. Click **Http 1**, then the **🏁 flag** icon to make it the **start node**.
4. Configure it:

| Field | Value |
|---|---|
| Action | `POST` |
| url | `http://<VM_IP>:8088/api/alerts` |
| headers | `Content-Type: application/json` |
| body | `$exec` |

> [!TIP]
> The body is literally `$exec` — the whole Wazuh alert. AlertBoard extracts the fields itself (level, rule, source IP, user, MITRE), so there's no message template to maintain.

5. Click **Save**, then reload the page (F5) and confirm the url, headers and body are still there.

### 7.5 Test the endpoint directly
```bash
curl -X POST http://<VM_IP>:8088/api/alerts \
  -H "Content-Type: application/json" \
  -d '{"all_fields":{"rule":{"level":10,"id":"5712","description":"test"},"agent":{"name":"demo"},"data":{"srcip":"203.0.113.9","srcuser":"admin"}}}'
```
A new row should appear on the dashboard within ~5 seconds.

---

## 🔥 Part 8: Brute-Force Attack Test

### 8.1 Simulate an SSH brute force
Run this on the VM itself (the source IP will be `127.0.0.1` / `::1`):
```bash
for i in $(seq 20); do
  ssh -o BatchMode=yes -o StrictHostKeyChecking=no user$i@localhost exit
done
```

Or from another machine on the same network (the source IP will be that machine's):
```bash
for u in root admin oracle test guest ubuntu postgres ftpuser support jenkins; do
  ssh -o BatchMode=yes -o ConnectTimeout=5 "$u@<VM_IP>" exit
done
```

### 8.2 Expected detections

| Rule ID | Level | Description |
|---|---|---|
| `5710` | 5 | sshd: Attempt to login using a non-existent user |
| `5712` | 10 | sshd: brute force trying to get access to the system (non-existent user) |
| `5760` | 5 | sshd: authentication failed |

> [!NOTE]
> Wazuh's `shuffle` integration **skips** rule `5710` (single failed logins) by design — see `/var/ossec/integrations/shuffle.py`. The alert that reaches AlertBoard is the **5712 brute-force** composite, which fires after ~8 failed logins from the same IP within ~2 minutes. Wazuh also suppresses repeat 5712 alerts from the same IP for a short window, so re-running the test immediately may add nothing — wait a few minutes, or attack from a different source IP.

### 8.3 Verify the full pipeline

| Step | Where | What you should see |
|---|---|---|
| 1 | Wazuh Dashboard → *Threat Hunting* (set time range!) | `rule.id:5712` alerts |
| 2 | Shuffle → workflow → *Debug* | New runs with green status |
| 3 | Shuffle → run → *Http 1* | `status: 201` (AlertBoard accepted the alert) |
| 4 | AlertBoard (`http://<VM_IP>:8088`) | A level-10 row with **Rule 5712**, **Source IP** and **User** filled in |

✅ **Result:** an attack is detected by Wazuh and automatically reported to a self-hosted dashboard through Shuffle, with no manual steps and no third-party service.

> [!TIP]
> Source IP and User only appear for alerts that involve a network login (SSH rules). File-integrity (rule `750`/`594`) and system alerts (`531`/`1007`) have no IP or user, so those columns show `-` — that's expected, not missing data.

---

## 🔁 Part 9: n8n Creates Alerts in Wazuh (optional)

[n8n](https://n8n.io) is a self-hosted, drag-and-drop automation tool. In this part it replaces both Shuffle and AlertBoard: Wazuh sends its alerts to n8n, and n8n creates **new alerts back in Wazuh** that you see in the Wazuh dashboard. You change the logic by editing nodes in n8n, and nobody creates alerts by hand.

```mermaid
flowchart LR
    C[🛡️ Wazuh Manager] -->|integration: custom-n8n<br/>alert JSON| N[🔁 n8n Webhook<br/>:5678]
    N --> X[Normalize alert] --> F{Level ≥ 5?}
    F -->|yes| B[Build Wazuh event] --> T[Get API token] --> E[POST /events<br/>Wazuh API :55000]
    E -->|rules 100200-100203| C
    F -->|no| I[Ignore]
```

How it works:
1. `custom-n8n` (a Wazuh integration) POSTs each alert to the n8n webhook.
2. The n8n workflow filters it and decides the severity and title. For example, SSH brute force (rule `5712`) becomes **high**: *Brute force from 208.8.8.1 as admin against localhost*.
3. n8n sends a JSON event to the Wazuh API's [`POST /events`](https://documentation.wazuh.com/current/user-manual/api/use-cases.html) endpoint.
4. Wazuh decodes it, and the rules in `n8n_rules.xml` raise an alert with group `n8n`: level 3 for low, 7 for medium, 12 for high and 15 for critical.
5. `custom-n8n` never sends `n8n` alerts back to n8n, so alerts can't loop.

| File | What it is |
|---|---|
| [`n8n/docker-compose.yml`](n8n/docker-compose.yml) | Runs n8n on port `5678` with a persistent volume |
| [`n8n/custom-n8n.py`](n8n/custom-n8n.py) | Wazuh integration that POSTs each alert to n8n (standard library only) |
| [`n8n/n8n_rules.xml`](n8n/n8n_rules.xml) | Wazuh rules `100200`–`100203` for the alerts n8n creates |
| [`n8n/wazuh-to-wazuh-workflow.json`](n8n/wazuh-to-wazuh-workflow.json) | Workflow to import: Webhook → Normalize → Level filter → Build event → Wazuh API |

### 9.1 Start n8n
```bash
firewall-cmd --permanent --add-port=5678/tcp && firewall-cmd --reload && systemctl restart docker
cd ~/wazuh-shuffle/n8n
echo "N8N_HOST=<VM_IP>" > .env
docker compose up -d
```
Open **`http://<VM_IP>:5678`** and create the owner account.

### 9.2 Install the Wazuh rules
```bash
cp n8n/n8n_rules.xml /var/ossec/etc/rules/n8n_rules.xml
chown wazuh:wazuh /var/ossec/etc/rules/n8n_rules.xml
```

### 9.3 Install the integration
Custom integrations must be named `custom-*`. Reuse the `shuffle` launcher, which runs the `.py` file of the same name with Wazuh's bundled Python:
```bash
cp n8n/custom-n8n.py /var/ossec/integrations/custom-n8n.py
cp /var/ossec/integrations/shuffle /var/ossec/integrations/custom-n8n
chown root:wazuh /var/ossec/integrations/custom-n8n*
chmod 750 /var/ossec/integrations/custom-n8n*
```

Add this block to `/var/ossec/etc/ossec.conf` (back it up first, same rules as [Part 6](#-part-6--connect-wazuh-to-shuffle)):
```xml
  <integration>
    <name>custom-n8n</name>
    <hook_url>http://<VM_IP>:5678/webhook/wazuh-alert</hook_url>
    <level>3</level>
    <alert_format>json</alert_format>
  </integration>
```
**Remove the Shuffle `<integration>` block** if you no longer use Shuffle. Otherwise Wazuh keeps trying it and fills `ossec.log` with errors. Then restart:
```bash
systemctl restart wazuh-manager && systemctl is-active wazuh-manager
```

### 9.4 Import the workflow
1. In n8n: **Workflows → Create Workflow → ⋯ → Import from File** and pick `n8n/wazuh-to-wazuh-workflow.json`.
2. Open **Get Wazuh API token** → *Credential for Basic Auth* → **Create new**. Use a Wazuh API user, for example `wazuh-wui` with its password from `wazuh-passwords.txt` (see [Part 2](#-part-2--install-wazuh-all-in-one)). Save.
3. **Save** the workflow and flip **Active** on (top right). Only active workflows listen on the production URL `http://<VM_IP>:5678/webhook/wazuh-alert`.

> [!TIP]
> The API nodes call `https://host.docker.internal:55000`, which is the VM itself as seen from the n8n container. If Wazuh runs on another machine, change both URLs.

### 9.5 Test it, layer by layer
**1. The rules alone.** This test needs no n8n. Run `/var/ossec/bin/wazuh-logtest`, paste the line below, and expect **rule 100202, level 12**, *n8n [high]: Test alert from n8n*:
```json
{"integration":"n8n","srcip":"203.0.113.9","n8n":{"severity":"high","title":"Test alert from n8n","source_rule_id":"5712"}}
```
Press Ctrl+C to quit.

**2. Wazuh API → alert.** This checks that the API accepts events:
```bash
TOKEN=$(curl -sk -u 'wazuh-wui:<PASSWORD>' -X POST "https://localhost:55000/security/user/authenticate?raw=true")
curl -sk -X POST https://localhost:55000/events -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"events":["{\"integration\":\"n8n\",\"n8n\":{\"severity\":\"high\",\"title\":\"API test\"}}"]}'
grep '"n8n"' /var/ossec/logs/alerts/alerts.json | tail -1
```
Expect `"All events were forwarded to analisysd"` and an alert line with `API test`.

**3. n8n → Wazuh.** Send a fake brute-force alert to the n8n webhook:
```bash
curl -X POST http://<VM_IP>:5678/webhook/wazuh-alert -H "Content-Type: application/json" \
  -d '{"rule":{"level":10,"id":"5712","description":"sshd: brute force","groups":["sshd"]},"agent":{"name":"localhost"},"data":{"srcip":"203.0.113.9","srcuser":"admin"}}'
```
In n8n's **Executions** tab, every node should be green. In the Wazuh dashboard → **Threat Hunting** (set the time range!), search `rule.groups:n8n`. You should see *n8n [high]: Brute force from 203.0.113.9 as admin against localhost*.

**4. End to end.** Rerun the SSH brute force from [Part 8](#-part-8--brute-force-attack-test). The real `5712` alert goes to n8n, and a matching `n8n [high]` alert appears under `rule.groups:n8n` a few seconds later. If nothing arrives, check `tail /var/ossec/logs/integrations.log` (`custom-n8n` logs only on errors) and `grep -i n8n /var/ossec/logs/ossec.log`.

### 9.6 Extend it by dragging nodes
Change the logic in **Build Wazuh event**, or add nodes before it. For example, an **HTTP Request** to AbuseIPDB can raise an IP with a bad reputation to `critical`, a **Switch** can send High/Critical alerts to **Send Email** or **Telegram** as well, and an extra API call to Wazuh's active response can block the IP.

---

## 🎫 Part 10: Shuffle Creates Tickets in DFIR-IRIS

Until now Shuffle only copied each alert somewhere else, so Wazuh and the destination held the same data. In this part Shuffle does real SOAR work: it **filters** the alerts, **summarizes** each important one, and opens a **ticket** in [DFIR-IRIS](https://dfir-iris.org), a free, self-hosted incident response platform. The analyst then works the ticket in IRIS: assign it, add notes, and close it or escalate it to a case. Repeat hits from the same attacker go into the ticket that's already open instead of creating new ones.

```mermaid
flowchart LR
    C[🛡️ Wazuh Manager] -->|integration: shuffle<br/>level ≥ 5| W[🔗 Shuffle Webhook<br/>:3001]
    W --> S[🧮 build_summary<br/>filter + summary]
    S --> T[🎫 iris_ticket]
    T -->|open ticket for this IP?| Q{IRIS search}
    Q -->|no| N[POST /alerts/add<br/>new ticket]
    Q -->|yes| M[comment on<br/>open ticket]
    N --> I[(🗂️ DFIR-IRIS<br/>:8443)]
    M --> I
```

| What Shuffle adds | How |
|---|---|
| **Filter** | Only rule level **10+** (or rule `5712`) becomes a ticket. Level 5–9 alerts stay in Wazuh only. |
| **Summary** | Title like *sshd: brute force … from 203.0.113.9 on localhost*, plus severity, rule, host, user, MITRE technique, time and the raw log line. |
| **Severity mapping** | Wazuh level 7–9 → Medium, 10–12 → High, 13+ → Critical. |
| **De-duplication** | A ticket is keyed by source IP (or by rule + host when there's no IP). While that ticket is *New*, *Assigned*, *In progress* or *Pending*, repeats are added to it as comments. Once you close it, the next hit opens a new ticket. |
| **IOC and asset** | The source IP is attached as an `ip-src` IOC and the host as an asset, so IRIS can link related tickets. |

| File | What it is |
|---|---|
| [`iris/build_summary.py`](iris/build_summary.py) | Code for the **build_summary** node: filter, severity, summary and de-dup key |
| [`iris/iris_ticket.py`](iris/iris_ticket.py) | Code for the **iris_ticket** node: finds an open ticket or creates one through the IRIS API |

> [!NOTE]
> IRIS has two levels: **alerts** (the ticket queue, under *Alerts*) and **cases** (full investigations, with timeline, IOCs, tasks and notes). Shuffle creates alerts. When one is real, click **Escalate** in IRIS to turn it into a case, or **Merge** it into an existing case.

> [!IMPORTANT]
> IRIS adds about **2 GB of RAM** (PostgreSQL, RabbitMQ, the web app, a worker and nginx) and about **3 GB of disk** for the images. Check `free -h` and `df -h /` first. You want at least 3 GB of RAM *available* before you start it.

### 10.1 Install DFIR-IRIS

Wazuh's dashboard already owns port `443`, so IRIS runs on **`8443`**. Run each line on its own:

```bash
free -h
```
```bash
df -h /
```
```bash
cd ~
```
```bash
git clone https://github.com/dfir-iris/iris-web.git
```
```bash
cd ~/iris-web
```
```bash
git checkout v2.4.29
```
```bash
cp .env.model .env
```

Set the port, replace the default secrets, and choose the admin password and API key:

```bash
sed -i 's/^INTERFACE_HTTPS_PORT=.*/INTERFACE_HTTPS_PORT=8443/' .env
```
```bash
sed -i "s/^POSTGRES_PASSWORD=.*/POSTGRES_PASSWORD=$(openssl rand -hex 16)/" .env
```
```bash
sed -i "s/^POSTGRES_ADMIN_PASSWORD=.*/POSTGRES_ADMIN_PASSWORD=$(openssl rand -hex 16)/" .env
```
```bash
sed -i "s/^IRIS_SECRET_KEY=.*/IRIS_SECRET_KEY=$(openssl rand -hex 32)/" .env
```
```bash
sed -i "s/^IRIS_SECURITY_PASSWORD_SALT=.*/IRIS_SECURITY_PASSWORD_SALT=$(openssl rand -hex 16)/" .env
```
```bash
echo "IRIS_ADM_PASSWORD=Iris-$(openssl rand -hex 6)" >> .env
```
```bash
echo "IRIS_ADM_API_KEY=$(openssl rand -hex 32)" >> .env
```

Check the result. You should see port `8443`, no `__MUST_BE_CHANGED__`, and one admin password and API key:

```bash
grep -E '^(INTERFACE_HTTPS_PORT|POSTGRES_PASSWORD|POSTGRES_ADMIN_PASSWORD|IRIS_ADM_PASSWORD|IRIS_ADM_API_KEY)=' .env
```

**Save the `IRIS_ADM_PASSWORD` and `IRIS_ADM_API_KEY` values.** You need the password to log in and the API key for Shuffle. IRIS reads both only on its **first** start.

Pull the images and start IRIS (the pull takes a few minutes):

```bash
docker compose pull
```
```bash
docker compose up -d
```
```bash
docker compose ps
```

All five containers (`iriswebapp_app`, `iriswebapp_worker`, `iriswebapp_db`, `iriswebapp_rabbitmq`, `iriswebapp_nginx`) should be `Up`. The app needs about a minute to finish its first start. Follow it with `docker logs -f iriswebapp_app`, press **Ctrl+C** when you see it listening, then check the API:

```bash
KEY=$(grep '^IRIS_ADM_API_KEY=' ~/iris-web/.env | cut -d= -f2)
```
```bash
curl -sk -H "Authorization: Bearer $KEY" https://localhost:8443/api/ping
```

Expect `"message": "pong"` and `"status": "success"` in the reply.

Open **`https://<VM_IP>:8443`** in your browser, accept the self-signed certificate, and log in as **`administrator`** with the `IRIS_ADM_PASSWORD` value.

> [!TIP]
> There's no firewalld step. IRIS's nginx is a Docker container, and Docker-published ports bypass firewalld (see [Part 3](#-part-3--install-docker)). So you also don't need to restart Docker here.

### 10.2 Create a test ticket by hand

This proves the API works before Shuffle is involved. Run it in the same shell as `KEY` above:

```bash
curl -sk -X POST https://localhost:8443/alerts/add -H "Authorization: Bearer $KEY" -H "Content-Type: application/json" -d '{"alert_title":"API test ticket","alert_description":"Created with curl","alert_source":"curl","alert_severity_id":3,"alert_status_id":2,"alert_customer_id":1}'
```

Expect `"status": "success"` and an `alert_id`. In IRIS, open **Alerts** in the left menu, and *API test ticket* is there. You can delete it with the trash icon.

### 10.3 Add the two nodes to the Shuffle workflow

Open the `wazuh alerts` workflow from [Part 5](#-part-5--create-the-shuffle-workflow).

1. If you no longer use AlertBoard, delete the **Http 1** node: click it, then the trash icon.
2. In the left panel, search **Shuffle Tools** and drag it onto the canvas. Connect **Webhook 1 → Shuffle Tools 1**.
3. Click the new node and set:
   - **Name (label):** `build_summary` (exactly this; the next node refers to it by name)
   - **Find actions:** `Execute python`
   - **code:** paste the whole of [`iris/build_summary.py`](iris/build_summary.py)
4. Click the **🏁 flag** icon on `build_summary` so it's the **start node**.
5. Drag a second **Shuffle Tools** onto the canvas and connect **build_summary → Shuffle Tools 2**. Set:
   - **Name (label):** `iris_ticket`
   - **Find actions:** `Execute python`
   - **code:** paste the whole of [`iris/iris_ticket.py`](iris/iris_ticket.py)
6. In the `iris_ticket` code, change the two lines at the top to your values:

   ```python
   IRIS_URL = "https://208.8.8.33:8443"
   IRIS_API_KEY = "paste-the-IRIS_ADM_API_KEY-value-here"
   ```

7. Click **Save**, then reload the page (F5) and confirm both code fields are still there.

The quickest way to get the files on screen for copying is to open them on GitHub and click **Copy raw file**. Copy and paste in your host's browser, not the VMware console.

> [!CAUTION]
> Shuffle treats every `$` and every `{{` in a code field as its own variable or template. The only `$` in each file is the intentional one (`$exec` and `$build_summary.message`). If you change the code, don't add others.

> [!TIP]
> To change which alerts become tickets, edit the three settings at the top of `build_summary`: `MIN_LEVEL` (default `10`), `ALWAYS_RULES` (default `["5712"]`) and `SKIP_RULES`.

### 10.4 Test it, layer by layer

**1. Shuffle → IRIS with a fake alert.** Send a fake brute-force alert to the webhook. Replace `<ID>` with your webhook ID, and use the same webhook URL you put in `ossec.conf`:

```bash
curl -X POST http://<VM_IP>:3001/api/v1/hooks/webhook_<ID> -H "Content-Type: application/json" -d '{"all_fields":{"timestamp":"2026-12-08T13:00:00.000+0800","rule":{"level":10,"id":"5712","description":"sshd: brute force trying to get access to the system. Non existent user.","groups":["sshd"],"mitre":{"id":["T1110"],"tactic":["Credential Access"],"technique":["Brute Force"]}},"agent":{"id":"000","name":"localhost.localdomain"},"data":{"srcip":"203.0.113.9","srcuser":"admin"},"full_log":"sshd: Invalid user admin from 203.0.113.9 port 4444","id":"test-1"}}'
```

In Shuffle → workflow → **Debug**, open the new run:
- `build_summary` shows `"skip": false` and the summary.
- `iris_ticket` shows `"action": "created"` and an `alert_id`.

In IRIS → **Alerts**, there's a **High** ticket *sshd: brute force trying to get access to the system. Non existent user from 203.0.113.9 on localhost.localdomain*. Click it to see the summary, the `203.0.113.9` IOC, the host asset and the raw Wazuh alert.

**2. De-duplication.** Run the same `curl` again. This time `iris_ticket` shows `"action": "commented"` with the same `alert_id`, and the ticket in IRIS has a new comment (the 💬 icon) instead of a second ticket.

**3. Filter.** Send a low-level alert. `build_summary` shows `"skip": true`, and `iris_ticket` shows `"action": "skipped"`. Nothing new appears in IRIS:

```bash
curl -X POST http://<VM_IP>:3001/api/v1/hooks/webhook_<ID> -H "Content-Type: application/json" -d '{"all_fields":{"rule":{"level":5,"id":"5760","description":"sshd: authentication failed"},"agent":{"id":"000","name":"localhost.localdomain"},"data":{"srcip":"203.0.113.9"}}}'
```

**4. End to end.** Rerun the SSH brute force from [Part 8](#-part-8--brute-force-attack-test), ideally from another machine so the source IP is a real one. The `5712` alert reaches Shuffle and a ticket for that IP appears in IRIS within a few seconds.

**5. Work the ticket.** In IRIS, open the ticket, set the status to **In progress**, assign it to yourself, and add a note. When you're done, close it with a resolution such as *True Positive Without Impact*, or click **Escalate** to make it a case. After it's closed, the next brute force from that IP opens a new ticket.

### 10.5 Optional: notify someone too

`iris_ticket` prints `summary_text` and `link`, so a notification node can reuse them. Drag any Shuffle app after `iris_ticket` (Email, Slack, Teams, Telegram, or **Http** to a webhook you own) and use:

| Variable | Value |
|---|---|
| `$iris_ticket.message.action` | `created`, `commented` or `skipped` |
| `$iris_ticket.message.title` | Ticket title |
| `$iris_ticket.message.severity` | `High`, `Critical`, … |
| `$iris_ticket.message.summary_text` | The full multi-line summary |
| `$iris_ticket.message.link` | Link to the ticket in IRIS |

To notify only for new tickets, click the arrow into the notification node and add a **condition**: `$iris_ticket.message.action` *equals* `created`.

---

## 🩺 Troubleshooting

<details>
<summary><b>Shuffle shows "Waiting for the Shuffle database… connection refused"</b></summary>

OpenSearch is crashing. Check why:
```bash
docker logs shuffle-opensearch --tail 50
```
- `AccessDeniedException` → fix permissions and SELinux:
  ```bash
  chown -R 1000:1000 shuffle-database
  chcon -Rt svirt_sandbox_file_t shuffle-database
  docker restart shuffle-opensearch
  ```
- `max virtual memory areas vm.max_map_count` → `sysctl -w vm.max_map_count=262144`
</details>

<details>
<summary><b>Wazuh installer: "Port 1514 is being used by another process"</b></summary>

Shuffle's `tenzir-node` container holds 1514. Orborus recreates it, so stop Orborus during the install:
```bash
docker stop shuffle-orborus && docker rm -f tenzir-node
ss -tulnp | grep 1514            # should print nothing
bash wazuh-install.sh -a -o
docker start shuffle-orborus
```
</details>

<details>
<summary><b>wazuh-manager won't restart after editing ossec.conf</b></summary>

Almost always broken XML in `/var/ossec/etc/ossec.conf`:
- Placeholder angle brackets left in (`<VM_IP>`, `<YOUR-WEBHOOK-ID>`).
- The top comment's closing `-->` got merged into `<ossec_config>`.
- A **second** `<global>` block was pasted in (keep only one).

Check the first lines and the integration block:
```bash
head -n 12 /var/ossec/etc/ossec.conf
grep -n -A6 "<integration>" /var/ossec/etc/ossec.conf
```
Stuck? Restore the backup and redo the edit:
```bash
cp /var/ossec/etc/ossec.conf.bak /var/ossec/etc/ossec.conf
```
</details>

<details>
<summary><b>Wazuh dashboard times out, but Shuffle (3443) works</b></summary>

Docker publishes its ports through its own firewall rules, which bypass firewalld. Wazuh runs directly on the host, so firewalld blocks it unless the ports are open. firewalld also starts again automatically after a reboot. Check:
```bash
systemctl is-active wazuh-manager wazuh-indexer wazuh-dashboard   # all active
ss -tlnp | grep -E ':443 |:55000'                                  # Wazuh is listening
firewall-cmd --list-ports                                          # empty = blocked
```
Fix (restart Docker afterwards, because the reload can wipe its rules):
```bash
firewall-cmd --permanent --add-port={443,1514,1515,55000,3001,3443,8088}/tcp
firewall-cmd --reload
systemctl restart docker && cd ~/Shuffle && docker compose up -d
```
</details>

<details>
<summary><b>Wazuh dashboard: service is "failed" after a reboot</b></summary>

The dashboard often starts before the indexer is ready. Restart the indexer first, then the dashboard:
```bash
systemctl is-active wazuh-indexer wazuh-manager wazuh-dashboard
systemctl restart wazuh-indexer && sleep 30 && systemctl restart wazuh-manager wazuh-dashboard
```
</details>

<details>
<summary><b>Wazuh dashboard shows "No results" even though alerts exist</b></summary>

It's the **time filter**, not missing data. The range at the top right may be set to a single past instant. Set it to **Last 24 hours** and refresh. Almost every "logs gone" in the dashboard is this.
</details>

<details>
<summary><b>Disk full: AlertBoard stops updating / "File system full" flood</b></summary>

When `/` hits ~100%, Wazuh can't write new alerts, so nothing reaches AlertBoard, and it spams rule `1007` "File system full". Free space, then expand the disk:
```bash
df -h /
docker system prune -af --volumes
```
If OpenSearch went read-only, unlock Shuffle's indices:
```bash
curl -sk -u 'admin:<SHUFFLE_OPENSEARCH_PASSWORD>' -X PUT "https://localhost:9201/_all/_settings" \
  -H 'Content-Type: application/json' -d '{"index.blocks.read_only_allow_delete": null}'
```
</details>

<details>
<summary><b>Expanding the VM disk (Rocky Linux LVM)</b></summary>

This lab's 30 GB disk filled up and had to be grown to 60 GB.
1. Power off → VMware → *Hard Disk* → **Expand** to a larger size. (If **Expand** is greyed out, delete snapshots first.)
2. Boot, then:
   ```bash
   lsblk
   dnf install -y cloud-utils-growpart
   growpart /dev/nvme0n1 2
   pvresize /dev/nvme0n1p2
   lvextend -r -l +100%FREE /dev/rl/root
   df -h /
   ```
`NOCHANGE: partition could only be grown by -33` means the disk wasn't actually expanded in VMware.
</details>

<details>
<summary><b>Shuffle: "No startnode set"</b></summary>

The first action isn't the start node. Click the **Http** action and press the **🏁 flag** icon, then Save.
</details>

<details>
<summary><b>Shuffle webhook returns 400 / rejects the alert</b></summary>

The webhook isn't started. Click the **Webhook** node → **Start** (it should change to **Stop**) → **Save**. Then re-test:
```bash
curl -X POST http://<VM_IP>:3001/api/v1/hooks/webhook_<ID> \
  -H "Content-Type: application/json" -d '{"test":"hello"}'
```
A working webhook replies `{"success": true, ...}`.
</details>

<details>
<summary><b>"Runtime Location: Stopped" in the Shuffle UI</b></summary>

This badge reflects Orborus, which can't fully start because Wazuh owns port 1514. The basic Webhook → Http workflow still runs without it — confirm by checking that test alerts reach AlertBoard. Ignore the badge, or `docker start shuffle-orborus` if you want it green.
</details>

<details>
<summary><b>No alerts appear on AlertBoard</b></summary>

```bash
systemctl is-active alertboard                         # the dashboard service
curl -s localhost:8088/health                          # {"ok": true}
grep -iE "integrat|shuffle" /var/ossec/logs/ossec.log | tail
curl -X POST http://<VM_IP>:3001/api/v1/hooks/webhook_<ID> \
  -H "Content-Type: application/json" -d '{"test":"hello"}'
```
If `curl` to the webhook creates a Shuffle run but Wazuh alerts don't, check `<level>` and `hook_url` in `ossec.conf`.
</details>

<details>
<summary><b>DFIR-IRIS: no ticket appears</b></summary>

Open the run in Shuffle → **Debug** and read the `iris_ticket` output:
- `"action": "skipped"`: the alert was below `MIN_LEVEL`. That's the filter working.
- `could not read build_summary output`: the first node isn't labelled exactly `build_summary`, or it failed. Check its output.
- `HTTP 401` or `Permission denied`: wrong `IRIS_API_KEY`. Compare it with `grep IRIS_ADM_API_KEY ~/iris-web/.env`.
- `Connection refused` or a timeout: IRIS isn't up, or `IRIS_URL` is wrong. Check `docker compose ps` in `~/iris-web` and `curl -sk https://<VM_IP>:8443/api/ping` from the VM.

If `IRIS_ADM_PASSWORD` or `IRIS_ADM_API_KEY` was added to `.env` **after** the first start, IRIS ignored it. Copy the key from IRIS instead: top right → your user → **My settings** → **API Key**.
</details>

<details>
<summary><b>DFIR-IRIS: "port is already allocated" on start</b></summary>

Something else uses `8443`. Find it with `ss -tlnp | grep 8443`, pick another free port, change `INTERFACE_HTTPS_PORT` in `~/iris-web/.env`, and run `docker compose up -d` again. Don't use `443`, which belongs to the Wazuh dashboard.
</details>

---

## 🧠 Lessons Learned

- 🔌 **Port planning first.** Wazuh and Shuffle both want `9200`, and Shuffle's Tenzir wants `1514`. Remap Shuffle's OpenSearch to `9201` and let Wazuh keep `1514`.
- 🧱 **Edit the right service.** In `docker-compose.yml`, change only the `shuffle-opensearch` port, never the frontend.
- 🔥 **Firewalld vs Docker.** Docker's ports bypass firewalld; Wazuh's (and AlertBoard's) don't. Open them with `--permanent`, and restart Docker after touching firewalld.
- 💾 **Disk = uptime.** A full disk makes OpenSearch read-only, stops Wazuh recording alerts, and floods rule `1007`. Give the VM 60 GB+ and watch `df -h /`.
- 🧮 **RAM sanity.** Never assign the VM more RAM than the host has. 16 GB is enough for this lab.
- 🧪 **Test in layers.** Webhook received? → action ran? → HTTP status 201? → row on AlertBoard? Shuffle's *Debug* view shows each layer.
- 🧯 **Know your rules.** Single failed logins (5710) are intentionally skipped; the brute-force composite (5712) is what fires, and only after a burst. Repeats from one IP are rate-limited.
- 🛠️ **SOAR is glue.** Shuffle forwards the alert to whatever HTTP endpoint you own — Discord, Slack, or a dashboard you wrote yourself. AlertBoard proves you don't need a third-party service.

---

## 🚀 Next Labs

| # | Lab | New SOAR concept |
|---|---|---|
| 1 | Add the Windows agent: failed logons, new admin user | Branching by `rule.id` |
| 2 | AbuseIPDB / VirusTotal IP reputation enrichment | Enrichment before display |
| 3 | EICAR test file + VirusTotal hash lookup | Malware triage |
| 4 | Auto-block attacker IP via Wazuh API (active response) | Automated response |
| 5 | "Block this IP?" approval before blocking | Human-in-the-loop |
| 6 | Severity routing (critical → page, low → dashboard only) | Conditional actions |
| 7 | Daily alert summary via Schedule trigger | Scheduled automation |
| 8 | Add AbuseIPDB reputation to each IRIS ticket | Enrichment in the ticket |

---

## 📚 References

- [Wazuh documentation](https://documentation.wazuh.com/)
- [Wazuh integrations (`<integration>`)](https://documentation.wazuh.com/current/user-manual/manager/manual-integration.html)
- [Shuffle documentation](https://shuffler.io/docs)
- [Shuffle GitHub](https://github.com/Shuffle/Shuffle)
- [n8n Docker install](https://docs.n8n.io/hosting/installation/docker/)
- [DFIR-IRIS documentation](https://docs.dfir-iris.org/) and [iris-web on GitHub](https://github.com/dfir-iris/iris-web)
- [Python http.server](https://docs.python.org/3/library/http.server.html)

---

<div align="center">

Made as part of a SOC internship lab · ⭐ Star the repo if it helped!

</div>
