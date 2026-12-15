# Synology Overly Comprehensive Dashboard (OCD)

A complete Docker stack to run a Grafana Dashboard on a Synology NAS.

Grafana | Prometheus | cAdvisor | Speedtest Exporter | Node Exporter | SNMP Exporter | UPS stats

## 💖 Support the Project
If you find this tool helpful, consider supporting its development:

[![Buy Me A Coffee](https://img.shields.io/badge/Buy%20Me%20A%20Coffee-wozniakpawel-orange?style=flat-square&logo=buy-me-a-coffee)](https://www.buymeacoffee.com/wozniakpawel) [![GitHub Sponsor](https://img.shields.io/badge/GitHub-wozniakpawel-green?style=flat-square&logo=github)](https://github.com/sponsors/wozniakpawel)

Your support helps maintain and improve this free, open-source tool!

<img src="./dashboard_showcase.png" width="384" height="1171">

## How it fits together

- **Main NAS** (`main-nas/compose.yaml`): Grafana, Prometheus, Node Exporter, SNMP Exporter, cAdvisor and the speedtest exporter. Its Prometheus stores the data for every NAS.
- **Each additional NAS** (`additional-nas/compose.yaml`, optional): Node Exporter, plus cAdvisor and the speedtest exporter if you want them. The main NAS's Prometheus scrapes it over the network and reads its SNMP data with the main NAS's SNMP Exporter. No database runs there and nothing is written to its disks.
- Every target in `prometheus.yml` carries a `host` label (`primary`, `secondary`, ...). The dashboard's **NAS:** drop-down picks one of them.

| Service | Main NAS | Additional NAS | When you want it on an additional NAS |
|---|---|---|---|
| Grafana, Prometheus | yes | no | never: the main NAS stores and shows everything |
| SNMP Exporter | yes | no | never: the main NAS reads the other NAS's SNMP over the network |
| Node Exporter | yes | yes (default) | always: CPU, disk I/O and temperatures |
| cAdvisor | yes | optional, `--profile docker` | only if that NAS runs containers you want to see in the Docker row |
| Speedtest exporter | yes | optional, `--profile speedtest` | only if that NAS is on a different internet line from the main NAS |

Panels for a service that a NAS does not run stay empty when that NAS is selected.

### Pinned versions

Every image in the compose files has a fixed version, so an update never arrives by surprise and a working setup keeps working. [Renovate](https://docs.renovatebot.com/) (`renovate.json`) checks the images, the Go modules and the GitHub Actions once a quarter (on the first day of January, April, July and October) and opens one pull request with all updates, so the pinned versions stay current. To update your NAS, take the new tags from this repository and rebuild the project in Container Manager.

## Setup of the main NAS

Before you start, make sure you have the Container Manager package installed via the Synology DSM.

### Firewall

Check if your Firewall is enabled: **Control Panel** -> **Security** -> **Firewall**

If the **Enable firewall** checkbox is not ticked, move to the next section.

If the checkbox *is* ticked, do the following:

1. Under **Firewall Profile** click the **Edit Rules** button

2. Under **Firewall Rules** click the **Create** button

3. Set **Ports** to **All**

4. Under **Source IP** select Specific IP and click the **Select** button

5. Choose the Subnet option and enter IP address `172.22.0.0` and Subnet mask `255.255.0.0` and press **OK**

6. Set the **Action** to **Allow**, make sure the Enabled checkbox is ticked, and click **OK**

7. Make sure this newly created rule is on top of all the other Firewall Rules. Drag and drop it to the top.

### SNMP

1. Open **Control Panel** -> **Terminal and SNMP** -> **SNMP** and tick the **Enable SNMP service** checkbox.

2. Tick the **SNMPv3 service** checkbox. Set the username to `exporter`, protocol to `MD5`, and pick a password.

3. Tick the **Enable SNMP privacy** checkbox. Set protocol to DES and pick a second, different password.

4. Edit the `snmp.yml` file and replace the `snmpv3_password_placeholder` and `snmp_priv_password_placeholder` with the passwords you just picked. Keep the quotation marks around the password.

`snmp.yml` asks the NAS only for what the dashboard shows: interfaces, disks, volumes, memory, system status, UPS and active sessions. That keeps each scrape short, which matters most for an additional NAS read over the network. It is made by `tools/trim_snmp.py` from the full generator output, which also has SMART attributes, iSCSI LUNs, storage/space I/O, load average, swap and the rest of the UPS tables. If you build your own panels on those, the full file is in this repository's history: `git show 51323da:snmp.yml > snmp.yml` (then put your passwords in again). After you change the dashboard, `python3 tools/trim_snmp.py` rebuilds the trimmed file from it and keeps your passwords.

### Prometheus

Edit `prometheus.yml` and replace the `your_real_host_ip` placeholder with your own local NAS IP (for example 192.168.1.10). Do not add any port number after it, just the IP address is enough.

Leave the job names as they are: the dashboard looks for them by name. The `host: primary` labels name this NAS in the dashboard; you can rename `primary` to anything you like, as long as you use the same name on every target of this NAS.

### Docker compose

Now, pick a user you'd like to dedicate for running Docker on your NAS. It can be an existing user, or you can create a brand new user just for that.

You will need to enable SSH and then SSH into your system and check the user's gid and uid. You can do that by running the command `id username`. For example, if I have a user called `dockeruser`, I will run `id dockeruser` and see the output `uid=1028(dockeruser) gid=100(users) groups=100(users)`.

Open `main-nas/compose.yaml` in an editor and replace all instances of the `user_id:group_id` placeholder with the uid and gid, for example `1028:100`.

### File structure

In this step, you will need to make sure all the necessary directories and files are in place.

1. Using the DSM File Station, navigate to the docker shared folder. Inside the docker share, create an empty directory called `metrics`. Inside the `metrics` directory you just created, create three more empty directories: `grafana`, `prometheus`, and `snmp`.

2. Upload your modified `prometheus.yml` and `snmp.yml` files into the `metrics` directory.

3. Your final file structure should look something like this:

```
volume1
└── docker
    └── metrics
        ├── prometheus.yml
        ├── snmp.yml
        ├── prometheus
        ├── grafana
        └── snmp
```

### Docker setup

1. Open **Container Manager** -> **Project** and click **Create**

2. Enter the **Project name** `metrics`

3. Set the **Path** to `/docker/metrics`

4. Upload the `main-nas/compose.yaml` file.

5. Deploy the project!

### Grafana setup

1. Go to http://your-nas-ip:3340/ (replace `your-nas-ip` with your actual NAS IP address or domain name)

2. Log in to Grafana with the default user `admin` and password `admin`

3. You will be prompted to select a new password. Make sure you write it down somewhere!

4. Go to **Home** -> **Connections** -> **Add new connection**

5. Search for **Prometheus**

6. Click **Add new data source** on the top right

7. Enter a name (e.g. `prometheus`) and set the **Prometheus server URL** to `http://prometheus:9090`

8. Set **Scrape interval** (under *Interval behaviour*) to `15s`, leave everything else as default and click **Save & test**

### Import the Dashboard

1. Open Grafana (http://your-nas-ip:3340/) and on the left side menu select Dashboards

2. On the top right click **New** -> **Import**

3. Click **Upload dashboard JSON file** and upload the `Synology_Dashboard.json` file

4. Click **Import**. You should see your Dashboard now!

Pick the NAS in the **NAS:** drop-down at the top. If your targets have no `host` label (older setups), the drop-down only offers **All**, which shows everything in the selected data source, exactly as before.

The **Volume:** drop-down picks the volume (or storage pool) for the storage pie chart. The **Monitoring** menu at the top right lists every dashboard tagged `monitoring`; tag your other dashboards the same way to reach them from here.

## Adding another NAS

Do this on each additional NAS. It needs exactly one container: **Node Exporter**, which provides the CPU, RAM-pressure, temperature and disk I/O panels. SNMP needs no container on this NAS: the main NAS reads it over the network. cAdvisor (Docker panels) and the speedtest exporter are optional extras behind the compose profiles `docker` and `speedtest` (step 3).

1. **SNMP**: enable SNMP exactly as in the [SNMP](#snmp) section above, with the **same** username (`exporter`), protocols and passwords as on the main NAS. The main NAS's SNMP Exporter uses one set of credentials for all of them.

2. **Node Exporter**: edit `additional-nas/compose.yaml`, replace `user_id:group_id` as described in [Docker compose](#docker-compose), then in **Container Manager** -> **Project** -> **Create** make a project (for example `metrics`, path `/docker/metrics`) from that file and deploy it. It listens on port 9100.

3. **Optional services** (see the table in [How it fits together](#how-it-fits-together)): cAdvisor (port 8080) and the speedtest exporter (port 9877) are in the same file behind the compose profiles `docker` and `speedtest`, so a plain deploy does not start them. To start them, either run `sudo docker compose --profile docker --profile speedtest up -d` over SSH in the project folder (name only the profiles you want), or delete the `profiles:` line of the service you want before you create the project in Container Manager.

4. **Firewall**: the exporters have no password, and cAdvisor can read this NAS's whole filesystem and Docker socket (read-only), so only the main NAS may reach them. In **Control Panel** -> **Security** -> **Firewall**, enable the firewall if it is off and, in this order at the top of the rules:
   - **Allow** source IP = the **main NAS's IP address**, ports TCP `9100` (Node Exporter), UDP `161` (SNMP), and TCP `8080` / `9877` if you run cAdvisor / the speedtest exporter.
   - **Deny** every other source for TCP `9100`, `8080` and `9877` (and UDP `161`).

   The ports listen on every network address of this NAS. To listen on one LAN address only (for example when the NAS also has a VPN or a second network), create a file `.env` next to `compose.yaml` in the project folder containing `EXPORTER_BIND=192.168.1.2` (this NAS's own IP), then rebuild the project. That address must be fixed (a DHCP reservation or a static IP), or the containers fail to start when it changes.

5. **Prometheus** (on the main NAS): in `prometheus.yml`, uncomment the example targets under the `nodeexporter` and `snmp` jobs, and under `cadvisor` / `speedtest` if you started those, and put in the IP address of this NAS (for example `192.168.1.2:9100` and `192.168.1.2`). Give each a `host` label with a name for this NAS, for example `secondary`, the same name in every job. Then restart the Prometheus container.

6. Open the dashboard and pick the new NAS in the **NAS:** drop-down (reload the page if it is not listed yet).

## Speedtest exporter

`speedtest-exporter/` holds a small exporter (one Go file) built on the maintained [speedtest-go](https://github.com/showwin/speedtest-go) library. Every time Prometheus scrapes it (once an hour, see `prometheus.yml`) it runs a speedtest.net test, which takes about 30 seconds and uses your full bandwidth while it runs.

The compose files use the image `ghcr.io/wozniakpawel/synology-speedtest-exporter` at a fixed release (for example `1.0.0`), which GitHub Actions builds from this folder for amd64 and arm64 NAS models whenever a `speedtest-exporter-vX.Y.Z` tag is pushed. To build it yourself instead, upload the `speedtest-exporter` folder next to `compose.yaml` and use the commented `build:` lines in `main-nas/compose.yaml`. Keep `network: host` there: DSM's Docker uses the legacy builder, which cannot download the Go modules from the default build network. By hand, that is `sudo docker build --network=host -t synology-speedtest-exporter:local speedtest-exporter`.

It replaces `ghcr.io/aaronmwelborn/speedtest_exporter` and `ghcr.io/danopstech/speedtest_exporter`, which stopped working, and keeps their port (9877) and metric names, so the dashboard and old data still work. Download and upload speeds are reported in bits per second (the old exporter overstated them by about 5%). Your public IP address is not recorded.

Settings (environment variables in `main-nas/compose.yaml`):

- `SPEEDTEST_SERVER_ID`: speedtest.net server to test against; `0` (default) picks the nearest one.
- `SPEEDTEST_MIN_INTERVAL_SECONDS`: a scrape within this time of the last test returns the cached result instead of running a new test (default `300`).
- `SPEEDTEST_TIMEOUT_SECONDS`: give up on a test after this long (default `90`).

## Upgrading from the master/slave setup

Earlier versions ran a second, full Prometheus on each extra NAS (`slave/compose.yaml`) and added it to Grafana as a second data source. That still works with this dashboard (the **Server:** drop-down still picks the data source), but the new layout is simpler and stops the second NAS writing to its disks:

1. On the main NAS, update `prometheus.yml` from this repository (keep your IP address) and add the second NAS's targets with a `host` label as in [Adding another NAS](#adding-another-nas). Replace `master/compose.yaml` with `main-nas/compose.yaml` (it also swaps the old speedtest image, which no longer works, for the new one).
2. On the second NAS, replace the project with `additional-nas/compose.yaml`. Its old Prometheus data is not moved; keep the old `prometheus` folder if you still want it.
3. Re-import `Synology_Dashboard.json` (choose **Overwrite**), then remove the second NAS's data source from Grafana.
