<div align="center">

# 🛡️ Wazuh → Shuffle → DFIR-IRIS

**Wazuh detects an attack, Shuffle summarizes it, and DFIR-IRIS gets a ticket for the analyst.**

![Wazuh](https://img.shields.io/badge/Wazuh-4.12-3b82f6?style=for-the-badge&logo=wazuh&logoColor=white)
![Shuffle](https://img.shields.io/badge/Shuffle-SOAR-f97316?style=for-the-badge)
![DFIR-IRIS](https://img.shields.io/badge/DFIR--IRIS-2.4-8b5cf6?style=for-the-badge)
![Rocky Linux](https://img.shields.io/badge/Rocky_Linux-9.5-10b981?style=for-the-badge&logo=rockylinux&logoColor=white)

</div>

---

## How it works

```mermaid
flowchart LR
    A[👤 Attacker<br/>SSH brute force] --> W[🛡️ Wazuh<br/>rule 5712]
    W -->|alert JSON| S[⚙️ Shuffle<br/>Build summary → Iris ticket]
    S -->|new ticket, or comment<br/>on the open one| I[🗂️ DFIR-IRIS<br/>Alerts]
```

1. **Wazuh** detects the attack and sends the alert to a Shuffle webhook.
2. **Shuffle** keeps only important alerts (level 10+), and writes a summary: rule, host, source IP, user, MITRE technique, time and log line.
3. **DFIR-IRIS** gets a ticket with that summary. If the same IP attacks again while its ticket is still open, Shuffle adds a comment to it instead of opening a new ticket.

Everything runs on one VM.

| Item | Value |
|---|---|
| OS | Rocky Linux 9.5 (VMware Workstation, NAT) |
| CPU / RAM | 4 vCPU / **16 GB** |
| Disk | **60 GB or more** (a 26 GB disk fills up and everything stops) |
| VM IP | `<VM_IP>`: replace it with your own everywhere below |

| Service | URL |
|---|---|
| Wazuh dashboard | `https://<VM_IP>` |
| Shuffle | `https://<VM_IP>:3443` |
| DFIR-IRIS | `https://<VM_IP>:8443` |

> [!TIP]
> Run every command **one line at a time**. Multi-line pastes into the VMware console get jumbled. All commands run as `root` (`sudo -i` first).

---

## Step 1: Prepare the VM

Find the VM's IP. Use the address on the real interface (for example `ens160`), not `lo`, `docker0` or `br-*`:
```bash
ip -br -4 a
```

OpenSearch (used by Wazuh and Shuffle) needs this kernel setting:
```bash
sysctl -w vm.max_map_count=262144
```
```bash
echo "vm.max_map_count=262144" >> /etc/sysctl.conf
```
```bash
dnf install -y git curl nano openssl
```

---

## Step 2: Install Wazuh

Install Wazuh **before** Shuffle so Wazuh owns port 1514. This takes 10–20 minutes:
```bash
cd ~
```
```bash
curl -sO https://packages.wazuh.com/4.12/wazuh-install.sh
```
```bash
bash wazuh-install.sh -a
```

At the end it prints the dashboard login. **Save the password.** If you lose it:
```bash
tar -O -xvf wazuh-install-files.tar wazuh-install-files/wazuh-passwords.txt
```

Check that all three services say `active`:
```bash
systemctl is-active wazuh-manager wazuh-indexer wazuh-dashboard
```

Open `https://<VM_IP>` and log in as `admin`.

---

## Step 3: Install Docker and open the firewall

```bash
dnf install -y dnf-plugins-core
```
```bash
dnf config-manager --add-repo https://download.docker.com/linux/rhel/docker-ce.repo
```
```bash
dnf install -y docker-ce docker-ce-cli containerd.io docker-compose-plugin
```
```bash
systemctl enable --now docker
```

Open Wazuh's ports. Docker containers (Shuffle, IRIS) don't need firewalld rules:
```bash
systemctl enable --now firewalld
```
```bash
firewall-cmd --permanent --add-port={443,1514,1515,55000}/tcp
```
```bash
firewall-cmd --reload
```
```bash
systemctl restart docker
```

> [!WARNING]
> Reloading firewalld wipes Docker's network rules. **Always run `systemctl restart docker` after touching firewalld.**

---

## Step 4: Install Shuffle

```bash
cd ~
```
```bash
git clone https://github.com/Shuffle/Shuffle.git
```
```bash
cd ~/Shuffle
```

Two fixes so Shuffle doesn't fight Wazuh for ports:

1. Shuffle's OpenSearch wants port 9200, which the Wazuh indexer already uses. Move it to 9201:
   ```bash
   sed -i 's/9200:9200/9201:9200/' docker-compose.yml
   ```
2. Shuffle's Orborus starts a `tenzir-node` container on port 1514, which steals Wazuh's agent port. Turn that feature off:
   ```bash
   echo "SHUFFLE_SKIP_PIPELINES=true" >> .env
   ```

Start Shuffle:
```bash
docker compose up -d
```
```bash
docker ps --format '{{.Names}}  {{.Status}}'
```

`shuffle-frontend`, `shuffle-backend`, `shuffle-opensearch` and `shuffle-orborus` should be `Up`, and there should be no `tenzir-node`.

Open `https://<VM_IP>:3443`, accept the certificate warning, and create the admin account.

---

## Step 5: Install DFIR-IRIS

Wazuh's dashboard already owns port 443, so IRIS runs on **8443**. It needs about 2 GB of RAM. Check `free -h` first.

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

Show the values. **Save the password and the API key.** IRIS reads them only on its first start:
```bash
grep -E '^(INTERFACE_HTTPS_PORT|IRIS_ADM_PASSWORD|IRIS_ADM_API_KEY)=' .env
```

Start IRIS. The first pull takes a few minutes:
```bash
docker compose pull
```
```bash
docker compose up -d
```

Wait about a minute, then check the API. It should answer `"message": "pong"`:
```bash
KEY=$(grep '^IRIS_ADM_API_KEY=' ~/iris-web/.env | cut -d= -f2)
```
```bash
curl -sk -H "Authorization: Bearer $KEY" https://localhost:8443/api/ping
```

Open `https://<VM_IP>:8443` and log in as **`administrator`** with the `IRIS_ADM_PASSWORD` value.

---

## Step 6: Build the Shuffle workflow

The workflow has three nodes: **Webhook → Build summary → Iris ticket**.

### 6.1 Webhook
1. In Shuffle, go to **Workflows → Create Workflow**, name it `wazuh to iris`, and pick **Create from scratch**.
2. Under **Triggers**, drag **Webhook** onto the canvas.
3. Click it, copy the **Webhook URI**, and click **Start**.

### 6.2 Build summary
1. Search **Shuffle Tools** in the left panel and drag it onto the canvas. Connect **Webhook → Shuffle Tools**.
2. Click it and set:
   - **Name:** `build_summary`. Shuffle displays it as *Build summary*. The next node finds it by this name, so type it exactly.
   - **Action:** `Execute python`
   - **code:** paste all of [`iris/build_summary.py`](iris/build_summary.py)
3. Click the **🏁 flag** icon to make it the start node.

### 6.3 Iris ticket
1. Drag another **Shuffle Tools** onto the canvas. Connect **Build summary → Shuffle Tools**.
2. Click it and set:
   - **Name:** `iris_ticket`. Shuffle displays it as *Iris ticket*.
   - **Action:** `Execute python`
   - **code:** paste all of [`iris/iris_ticket.py`](iris/iris_ticket.py)
3. In the code, change these two lines at the top:
   ```python
   IRIS_URL = "https://<VM_IP>:8443"
   IRIS_API_KEY = "<IRIS_API_KEY>"
   ```
   For example, `IRIS_URL = "https://208.8.8.33:8443"`. Type the colon before `8443`: without it the host becomes `208.8.8.338443` and the call fails. Put the `IRIS_ADM_API_KEY` value from Step 5 in `IRIS_API_KEY`.
4. Click **Save**. Reload the page (F5) and check that both code fields are still there.

> [!TIP]
> Copy the files from GitHub (**Copy raw file**) in your host's browser, not the VMware console. Don't add any `$` or `{{` to the code: Shuffle treats them as its own variables.

---

## Step 7: Connect Wazuh to Shuffle

Back up the config, then open it:
```bash
cp /var/ossec/etc/ossec.conf /var/ossec/etc/ossec.conf.bak
```
```bash
nano /var/ossec/etc/ossec.conf
```

Paste this on the line right after the first `<ossec_config>`:
```xml
  <integration>
    <name>shuffle</name>
    <hook_url>http://<VM_IP>:3001/api/v1/hooks/webhook_<YOUR-WEBHOOK-ID></hook_url>
    <level>10</level>
    <alert_format>json</alert_format>
  </integration>
```

- Use **`http://<VM_IP>:3001`**, not the `https://…:3443` address Shuffle shows. Wazuh rejects Shuffle's self-signed certificate.
- Replace both placeholders, including their `< >`.
- `level 10` sends only important alerts. SSH brute force (rule 5712) is level 10.

Save (**Ctrl+O → Enter → Ctrl+X**) and restart. It should print `active`:
```bash
systemctl restart wazuh-manager && systemctl is-active wazuh-manager
```

---

## Step 8: Test it

### 8.1 Fake alert
Send a fake brute-force alert to the webhook. Use your webhook URL:
```bash
curl -X POST http://<VM_IP>:3001/api/v1/hooks/webhook_<YOUR-WEBHOOK-ID> -H "Content-Type: application/json" -d '{"all_fields":{"rule":{"level":10,"id":"5712","description":"sshd: brute force trying to get access to the system. Non existent user.","mitre":{"id":["T1110"],"tactic":["Credential Access"],"technique":["Brute Force"]}},"agent":{"id":"000","name":"localhost"},"data":{"srcip":"203.0.113.9","srcuser":"admin"},"full_log":"sshd: Invalid user admin from 203.0.113.9 port 4444"}}'
```

- In Shuffle, open the workflow and click **Debug**, then the newest run. **Iris ticket** shows `"action": "created"`.
- In IRIS, click **Alerts** in the left menu. A **High** ticket for `203.0.113.9` is there. Tickets show under **Alerts**, not **Cases**.

Send the same command again. This time **Iris ticket** shows `"action": "commented"`, and the existing ticket gets a comment instead of a new ticket appearing.

### 8.2 Real SSH brute force
`ssh -o BatchMode=yes` never sends a password, so it doesn't trigger rule 5712. Use `sshpass` to send real wrong passwords:
```bash
dnf install -y epel-release
```
```bash
dnf install -y sshpass
```
```bash
for i in $(seq 1 12); do sshpass -p wrongpass ssh -o StrictHostKeyChecking=no -o PubkeyAuthentication=no fakeuser$i@<VM_IP> exit; done
```

About 8 failed logins within 2 minutes trigger rule **5712**. Within a few seconds:
1. Wazuh dashboard → **Threat Hunting** (set the time range to *Last 24 hours*): `rule.id:5712`.
2. Shuffle → **Debug**: a new run, with every node green.
3. IRIS → **Alerts**: a new ticket for the source IP.

Wazuh won't repeat 5712 for the same IP for a few minutes. If a rerun adds nothing, wait, or attack from another machine.

### 8.3 Work the ticket
In IRIS, open the ticket, assign it to yourself, set it to **In progress** and add a note. When you're done, close it with a resolution, or click **Escalate** to make it a full case. After you close it, the next attack from that IP opens a new ticket.

---

## Customize

- **Which alerts become tickets:** at the top of `build_summary`, set `MIN_LEVEL` (default `10`), `ALWAYS_RULES` (default `["5712"]`) and `SKIP_RULES`. Lower `<level>` in `ossec.conf` too if you want lower-level alerts.
- **Notifications:** add any app after **Iris ticket**, such as Email, Slack, Telegram or Http, and use `$iris_ticket.message.title`, `$iris_ticket.message.severity`, `$iris_ticket.message.summary_text` and `$iris_ticket.message.link`.

---

## Troubleshooting

<details>
<summary><b>No ticket in IRIS</b></summary>

Open the run in Shuffle → **Debug** and read the **Iris ticket** output:
- `"action": "skipped"`: the alert was below `MIN_LEVEL`.
- `could not read build_summary output`: the first node isn't named exactly `build_summary`.
- `Failed to resolve` or `Name or service not known`: `IRIS_URL` is wrong. It must be exactly `https://<VM_IP>:8443`, with the colon.
- `HTTP 401`: wrong `IRIS_API_KEY`. Compare it with `grep IRIS_ADM_API_KEY ~/iris-web/.env`. If you added the key after IRIS's first start, IRIS ignored it. Copy the key from IRIS instead: your user (top right) → **My settings** → **API Key**.
- `Connection refused`: IRIS isn't running. Run `cd ~/iris-web && docker compose ps`.
</details>

<details>
<summary><b>No run in Shuffle when Wazuh alerts</b></summary>

- The webhook isn't started: click **Webhook** → **Start** → **Save**.
- `hook_url` uses `https` or `3443`. It must be `http://<VM_IP>:3001/...`.
- Check Wazuh's log: `grep -iE "integrat|shuffle" /var/ossec/logs/ossec.log | tail`
</details>

<details>
<summary><b>wazuh-manager won't restart after editing ossec.conf</b></summary>

The XML is broken: a placeholder's `< >` is still there, or the block was pasted in the wrong place. Restore the backup and try again:
```bash
cp /var/ossec/etc/ossec.conf.bak /var/ossec/etc/ossec.conf
```
</details>

<details>
<summary><b>Port 1514 already in use / tenzir-node keeps coming back</b></summary>

`SHUFFLE_SKIP_PIPELINES=true` is missing from `~/Shuffle/.env`. Add it, then:
```bash
docker rm -f tenzir-node
```
```bash
cd ~/Shuffle && docker compose up -d
```
```bash
systemctl restart wazuh-manager
```
</details>

<details>
<summary><b>Wazuh dashboard times out after a reboot</b></summary>

firewalld came back and blocks 443, or the dashboard started before the indexer:
```bash
firewall-cmd --list-ports
```
```bash
systemctl restart wazuh-indexer && sleep 30 && systemctl restart wazuh-manager wazuh-dashboard
```
```bash
systemctl restart docker
```
</details>

<details>
<summary><b>Disk full: everything stops</b></summary>

When `/` passes about 90%, OpenSearch goes read-only, Shuffle can't save, and Wazuh stops recording alerts. Check with `df -h /`, free space with `docker system prune -af`, and grow the disk:
1. Power off → VMware → **Hard Disk → Expand** (delete snapshots first if it's greyed out).
2. Boot, then run:
   ```bash
   dnf install -y cloud-utils-growpart
   ```
   ```bash
   growpart /dev/nvme0n1 2
   ```
   ```bash
   pvresize /dev/nvme0n1p2
   ```
   ```bash
   lvextend -r -l +100%FREE /dev/rl/root
   ```
</details>

---

## Credits

Built and tested by [HayzeuMagic](https://github.com/HayzeuMagic): the Wazuh → Shuffle → DFIR-IRIS lab setup, its fixes and its documentation.

---

## References

- [Wazuh documentation](https://documentation.wazuh.com/)
- [Wazuh integrations](https://documentation.wazuh.com/current/user-manual/manager/manual-integration.html)
- [Shuffle documentation](https://shuffler.io/docs)
- [DFIR-IRIS documentation](https://docs.dfir-iris.org/)
