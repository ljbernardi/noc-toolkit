# NOC Automation Toolkit

[Português](README.md) · **English**

Network checks over SSH (read-only) for Huawei, Juniper, Cisco, Datacom and Extreme, and GPON OLTs from Huawei, ZTE, Nokia, FiberHome and Datacom, with HTML reports.

| Module | Command | What it checks | Platforms |
|---|---|---|---|
| BGP Health Check | `noc-toolkit bgp` / `bgp-discover` | BGP sessions IPv4/IPv6/VPNv4/VPNv6 | Huawei, Juniper, Cisco (IOS, IOS-XE, IOS-XR, NX-OS) |
| IGP & MPLS Health Check | `noc-toolkit ospf-mpls` / `ospf-mpls-discover` | OSPF, OSPFv3, IS-IS, LDP (sessions and adjacencies), RSVP-TE, SR-MPLS, SR-TE, VPLS, VPWS, EVPN | Huawei, Juniper, Cisco, **Datacom DmOS**, **Extreme EXOS** |
| System Health Check | `noc-toolkit system` | CPU, memory, disk/flash, recent logs and active alarms | Huawei, Juniper, Cisco (IOS, IOS-XE, IOS-XR, NX-OS), Datacom DmOS |
| Environment Health Check | `noc-toolkit environment` | Power supplies, fans, temperature per sensor, optics signal (GBIC/SFP), error rate and CRC | Huawei, Juniper, Cisco (IOS, IOS-XE, IOS-XR, NX-OS), Datacom, Extreme |
| GPON Health Check | `noc-toolkit gpon` | Offline ONUs (LOS, dying-gasp) and bad signal per PON; whole PON down; power outage in a region | Huawei OLTs (MA5600T/MA5800), ZTE (C300/C320/C600), Nokia ISAM, FiberHome (AN5516 RP1000+/AN6000), Datacom |
| BNG Health Check | `noc-toolkit bng` | PPPoE/IPoE subscribers and mass drops, IPv6 (subscribers and NA/PD pools), IP pools, RADIUS, licenses; optional CGNAT (NAT pools, ports, sessions, service cards) | Huawei ME60/NE40E/NE8000, Juniper MX (SPC3 and MS-MPC) |
| CGNAT Health Check | `noc-toolkit cgnat` | Dedicated CGNAT, dynamic NAT (PAT/PBA) and fixed NAT (deterministic/Fixed-NAT): pool port usage, translation failures, subscribers exceeding their block, standby pool, sessions and HA; on A10, % of port allocation failures per protocol, fixed NAT configuration (ports per subscriber) and L3V partitions | A10 Thunder CGN, Juniper SRX, Hillstone, F5 BIG-IP |
| Executive report | `noc-toolkit executive-report` | Outages per day, category, device and recurrence; CPU and disk trends; Rx evolution per link; subscribers per BNG (with % IPv6) and capacity of the IP pools and IPv6 prefixes | — (uses the local history) |

**Supported lines:** Huawei **NE** (routers), **S series** (switches) and SmartAX **OLT**; Juniper **MX** (routers), **QFX** and **EX** (switches). Cisco IOS/IOS-XE/IOS-XR/NX-OS, Datacom DmOS (routers/switches and OLTs), Extreme EXOS / Switch Engine, ZTE ZXA10 C300/C320/C600, Nokia ISAM and FiberHome AN5516 (RP1000+)/AN6000.

**Outages and flaps:** besides the current state, the toolkit compares each run with the previous one and points out what went down and came back, what disappeared and the drop counters that increased (see section 6).

**Languages:** the web panel, the operation manual and this README are available in Portuguese (Brazil) and English. Each panel user picks a language in My account; the system default is `general.language` in `config/settings.yaml` (`pt_BR` or `en`). Reports (HTML, PDF and the executive report), the issue messages stored in them, the command line (help and output), the help of the options in Settings → System, the PHP panel and the command reference ([docs/COMANDOS.en.md](docs/COMANDOS.en.md)) follow `general.language`; `--lang en` on the command line or `lang: en` in a schedule changes just that run. In the panel with login, opened reports and problem descriptions appear in the user's language. In the PHP panel, `'language'` in `web/config.php` (env `NOC_LANG`) takes priority. Log files (`logs/`) stay in Portuguese. Dates follow the language (31/12/2026 in Portuguese, 2026-12-31 in English). Switching languages keeps the handling marks: each problem is identified by its Portuguese text. To add a language, see [Translations](#translations).

Version history: [CHANGELOG.md](CHANGELOG.md) (in Portuguese).

Architecture and security details: [docs/ARQUITETURA.md](docs/ARQUITETURA.md).
Full reference of commands, options and examples: [docs/COMANDOS.en.md](docs/COMANDOS.en.md) (Portuguese: [docs/COMANDOS.md](docs/COMANDOS.md)).
Recurring operational questions: [15. FAQ](#15-faq).

Author: [Lucas José Bernardi](https://carreira.bernardi.inf.br/). License: [Apache-2.0](LICENSE) (authorship notices in [NOTICE](NOTICE)).
A [bernardi.inf.br](https://bernardi.inf.br) project. The name of the provider and the department that use the toolkit is
set in `general.organization` and `general.department` (see section 3).

## Contents

Day-to-day operation manual (panel screens, shift routine, common problems): [`noc_toolkit/web/MANUAL.en.md`](noc_toolkit/web/MANUAL.en.md), also in the panel through the **Manual** menu.

- [1. Requirements](#1-requirements)
- [2. Installation](#2-installation)
  - [2.1 Install the toolkit (common to both modes)](#21-install-the-toolkit-common-to-both-modes)
  - [2.2 Choose the mode](#22-choose-the-mode)
  - [2.3 Mode A — no authentication (command line + reports panel)](#23-mode-a--no-authentication-command-line--reports-panel)
  - [2.4 Mode B — with authentication (web panel with login)](#24-mode-b--with-authentication-web-panel-with-login)
- [3. Configuration](#3-configuration)
- [4. Usage](#4-usage)
- [5. Automatic peer discovery (`bgp-discover`)](#5-automatic-peer-discovery-bgp-discover)
- [6. IGP & MPLS Health Check (`ospf-mpls`)](#6-igp--mpls-health-check-ospf-mpls)
- [7. System Health Check (`system`)](#7-system-health-check-system)
- [8. Environment Health Check (`environment`)](#8-environment-health-check-environment)
- [9. GPON Health Check (`gpon`)](#9-gpon-health-check-gpon)
- [10. BNG and CGNAT (`bng`, `cgnat`)](#10-bng-and-cgnat-bng-cgnat)
- [11. Executive outage report (`executive-report`)](#11-executive-outage-report-executive-report)
- [12. Read-only user on the devices (recommended)](#12-read-only-user-on-the-devices-recommended)
- [13. Troubleshooting](#13-troubleshooting)
- [14. Structure](#14-structure)
- [15. FAQ](#15-faq)
  - [15.1 In which file is the device access credential registered?](#151-in-which-file-is-the-device-access-credential-registered)
  - [15.2 In which group and with which platform should OLTs be registered?](#152-in-which-group-and-with-which-platform-should-olts-be-registered)
  - [15.3 Which role to use for each device type and what does it change?](#153-which-role-to-use-for-each-device-type-and-what-does-it-change)
  - [15.4 Why does "Generate PDF" fail on Ubuntu with "cannot track application process"?](#154-why-does-generate-pdf-fail-on-ubuntu-with-cannot-track-application-process)
  - [15.5 On a new installation, check_panel.sh reports errors in Chromium, the reports folder, nginx and noc-toolkit. How to fix them?](#155-on-a-new-installation-check_panelsh-reports-errors-in-chromium-the-reports-folder-nginx-and-noc-toolkit-how-to-fix-them)
  - [15.6 I lost the phone with the authenticator app. How do I get back into the panel?](#156-i-lost-the-phone-with-the-authenticator-app-how-do-i-get-back-into-the-panel)
  - [15.7 How do I make a full backup and restore the application on another server?](#157-how-do-i-make-a-full-backup-and-restore-the-application-on-another-server)
  - [15.8 "SSH host key replaced" showed up. What should I do?](#158-ssh-host-key-replaced-showed-up-what-should-i-do)
- [Translations](#translations)

---

## 1. Requirements

- Python **3.10+** (CI tests from 3.10 to 3.14; on 3.14 and on Debian 12/13, with the lock dependencies verified by hash, as on the servers; every Monday, the locks are installed from scratch on each version)
- SSH access to the devices from the machine that runs the toolkit
- A read-only user on the devices (section 12)

## 2. Installation

The toolkit runs in two ways. **Both start the same** (2.1); then choose the mode (2.2).

### 2.1 Install the toolkit (common to both modes)

> **Install without cloning:** each [release](https://github.com/ljbernardi/noc-toolkit/releases) ships the `.whl` package and `noc-toolkit-X.Y.Z-arquivos.tar.gz`. After the first installation, updating is one command: `/opt/noc-toolkit/scripts/update.sh` (see `docs/COMANDOS.en.md`, section 24).

#### Linux (Fedora/RHEL/Debian/Ubuntu)

```bash
# Fedora: sudo dnf install python3 python3-pip git
# Debian/Ubuntu: sudo apt install python3 python3-venv python3-pip git
cd noc-toolkit
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
bash scripts/install_deps.sh -e .        # exact tested versions, each package verified by SHA-256 (--keyring: with keyring)
pip install -c requirements.lock -e ".[dev]"            # optional: pytest to run the tests
noc-toolkit --version
```

#### Windows (PowerShell)

```powershell
cd noc-toolkit
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -c requirements.lock -e ".[keyring,dev]"     # on Windows, without install_deps.sh (bash)
```

`requirements.lock` pins the exact versions of all dependencies (the same ones tested in the release). That way a new
library — like paramiko 5, which removed the SHA-1 SSH algorithms — only comes in when the lock is regenerated
(`scripts/lock_deps.sh`), tested and published. Without `-c requirements.lock`, pip takes the newest versions that
`pyproject.toml` allows.

Since 1.10.0, `requirements.hashes.lock` and `requirements-keyring.hashes.lock` have the same versions with the SHA-256
of each file published on PyPI. `scripts/install_deps.sh` (used by `update.sh`, `install_web.sh`, the release build
and CI) installs with `--require-hashes`: a package replaced in the index or on the way is refused before installing.
It detects an already installed keyring (or use `--keyring`). Releases also have a **provenance attestation**
(Sigstore, generated by the `release.yml` workflow): `update.sh` checks it with `gh attestation verify` when the GitHub
CLI is installed (`--require-attestation` requires it; `--skip-attestation` skips it, at your own risk, on a server
without access to `tuf-repo-cdn.sigstore.dev`).

#### Validate the installation without accessing the network

```bash
pytest -q                        # parser and rule tests
noc-toolkit bgp --demo --open        # BGP report with fictitious data
noc-toolkit ospf-mpls --demo --open  # OSPF/MPLS report with fictitious data
noc-toolkit system --demo --open     # CPU/memory/disk/logs/alarms report with fictitious data
noc-toolkit environment --demo --open  # power supplies, fans, temperature, optics and CRC with fictitious data
noc-toolkit gpon --demo --open       # OLTs: offline ONUs and signal per PON with fictitious data
noc-toolkit bng --demo --open        # BNGs with and without CGNAT with fictitious data
noc-toolkit cgnat --demo --open      # dedicated CGNAT (A10, SRX, Hillstone, F5) with fictitious data
noc-toolkit executive-report --demo --open   # executive outage report (14 fictitious days)
```

### 2.2 Choose the mode

| | **Mode A — no authentication** | **Mode B — with authentication** |
|---|---|---|
| What it is | Command line + **reports panel** (nginx + PHP, `web/index.php`), read-only | **Web panel with login** (`noc-toolkit web`, systemd + nginx) |
| Who uses it | Analysts with access to the server; panel for viewing on the internal network | The whole team through the browser, with profiles and groups |
| Panel access | No login: protect it with `allow`/`deny` per network and/or `auth_basic` in nginx | Username and password; **per-user 2FA** (authenticator app) |
| What can be done in the browser | View reports, generate PDF and executive report | Everything: devices, import, credentials, jump hosts, runs, schedules, settings, users, backup, audit |
| Runs and schedules | Through the command line and crontab | Through the panel (on-demand runs, schedules installed in crontab) or the command line |
| Installation | `sudo scripts/install_panel.sh -n <name>` | `sudo scripts/install_web.sh -n <name>` |

Both can be used at the same time (the PHP panel as a viewer without login on a restricted network), but **Mode B is
recommended** for team operation. The PHP panel of Mode A is in Portuguese only.

### 2.3 Mode A — no authentication (command line + reports panel)

After 2.1, configure (section 3) and run the modules from the command line (section 4) — the HTML reports go to
`reports/`. To view them in the browser, install the reports panel:

`web/index.php` lists all HTML reports in the `reports/` folder, with the same look as the reports:

- **Last run of each module**, with status (OK / WARNING / CRITICAL), date, "how long ago" and a warning when the module has not run for more than 24h.
- **Reports per day** (chart of the last 14 days; click a bar to filter the day).
- **Full list** grouped by day, with generation time, module, summary, size and links to the HTML, the PDF (when generated with `--pdf`) and the JSON; filters by text, module, status, period (24h / 7 / 30 days) and an option to hide demos.

**Light / dark theme:** the button in the corner of the header switches between **Automatic** (follows the system), **Light** and **Dark**. The choice stays in the browser and applies to the panel and to all reports opened through it (including in other tabs); reports opened directly from the file also have the button. Whoever has not chosen yet sees the **default theme**: `'theme' => 'dark'` in `web/config.php` (panel and reports opened through it) and `general.report_theme` in `settings.yaml` (reports opened directly from the file). When printed, it always comes out in the light theme.

**Generate PDF from the panel:** with Chromium installed on the server (`sudo apt install chromium`), each report in the list has **Generate PDF**: a pop-up asks for the **file name** (up to 50 characters; characters invalid on Windows/Linux — `< > : " / \ | ? *` — are blocked while typing, and reserved names like `CON` and `NUL` are refused) and the option "only devices in WARNING/CRITICAL". The name also goes as the title at the top of the PDF (e.g. "Ticket 12345 - Carrier X"). The PDF is generated in a temporary directory, downloaded and deleted — the `reports/` folder is not changed. One PDF at a time; turn it off with `'pdf_generate' => false` in `web/config.php`. No extra PHP extensions are needed; if something fails, the pop-up shows the reason and the detail goes to the PHP-FPM log (`journalctl -u "php*-fpm"`).

**Generate the executive report from the panel:** the **📊 Generate executive report** button (at the top) opens a pop-up with the
period (1, 7, 15, 30 or 90 days) and the module, runs `noc-toolkit executive-report` on the server and opens the result
in a new tab. It only reads the history (`state/events.jsonl`) and does not access the network. If PHP can write to the
reports folder, the file goes into the panel list; otherwise, it is only displayed. The button shows when the panel finds the toolkit
at `<installation>/.venv/bin/noc-toolkit` — the folder above `web/`; otherwise, the folder above the reports one (or `toolkit_dir`/`toolkit_bin` in `web/config.php`;
`'exec_generate' => false` turns it off). The PHP-FPM user (`www-data`) needs to **read** the history and `settings.yaml`.
For the history, the recommended way is the **group**, which works on any file system and is not lost: put
`state_group: www-data` under `general:` in `config/settings.yaml` (the toolkit writes `events.jsonl` with permission 640 and
that group) and, once, put the `state/` folder in the group with setgid (`scripts/install_panel.sh` already does this):

```bash
sudo chgrp www-data /opt/noc-toolkit/state /opt/noc-toolkit/state/events.jsonl
sudo chmod 2750 /opt/noc-toolkit/state && sudo chmod 640 /opt/noc-toolkit/state/events.jsonl
sudo apt install acl                       # setfacl (Debian does not install it by default)
sudo setfacl -m u:www-data:x /opt/noc-toolkit/config
sudo setfacl -m u:www-data:r /opt/noc-toolkit/config/settings.yaml
# for the file to show in the list, the reports folder must accept writes from www-data (optional):
sudo setfacl -m u:www-data:rwx /opt/noc-toolkit/reports
```

Without this read access, the pop-up shows the exact command. The `.env` (passwords) is not needed and does not need to be opened.

**Filter by tag mark:** reports run with `-t` (or `-c`, `-s`...) show the filters as labels in the summary
(`#regiao-sul`, `senha legado`) and the panel gets the **"All marks"** selector: choose a tag to see only the
reports run with it, or "No mark filter" for those of the whole inventory. The choice stays in the browser.

**Search by tag:** the panel's search box also searches the **device tags** of each report (and those
of the `-t` filter): `regiao` finds reports with `regiao-sul`, `regiao-norte`...; `#regiao-sul` brings only those with
exactly that tag. Applies to reports generated from v0.44.0 on (earlier ones do not keep the tags).

**TV / wall mode:** `http://panel/?tv=1` (or the "TV mode" link in the header) shows only the essentials for a fixed screen in the NOC — cards, last run of each module and the 10 latest reports (no demos), in a dark theme, larger font, with a clock and **automatic reload** every `tv_refresh` seconds (default 120; `?refresh=60` changes it in the URL, minimum 30). `?tv=1&theme=light` for light screens.

It is read-only: the reports are served by `index.php` itself (`?view=file.html`), with file name validation, so the `reports/` folder is not exposed in nginx.

#### Installing the reports panel (Debian/Ubuntu)

With the toolkit in `/opt/noc-toolkit`:

```bash
sudo apt install nginx php-fpm
# PHP-FPM (www-data) needs to read the reports (created with permission 640):
sudo chgrp -R www-data /opt/noc-toolkit/reports
sudo chmod 2750 /opt/noc-toolkit/reports        # setgid: new reports inherit the www-data group
sudo chmod 755 /opt/noc-toolkit /opt/noc-toolkit/web
cp /opt/noc-toolkit/web/config.example.php /opt/noc-toolkit/web/config.php   # edit title (the paths are already the installation ones)
sudo cp /opt/noc-toolkit/web/nginx.conf.example /etc/nginx/sites-available/noc-toolkit
sudo ln -s ../sites-available/noc-toolkit /etc/nginx/sites-enabled/noc-toolkit
# edit server_name (fastcgi_pass uses /run/php/php-fpm.sock, which follows the installed PHP version)
sudo nginx -t && sudo systemctl reload nginx
sudo /opt/noc-toolkit/scripts/check_panel.sh      # checks PHP-FPM, Chromium, permissions and nginx (read-only)
```

Shortcut: `sudo scripts/install_panel.sh -n <panel-name>` does all the steps above (asks before installing packages, downloading Chrome and disabling the `default` site; `--dry-run` only shows) and runs `check_panel.sh` at the end. See question 15.5.

`scripts/check_panel.sh` points out, one line per item (OK / AVISO / ERRO), what the panel is missing: `proc_open` blocked in `disable_functions` (no "Generate PDF"), `open_basedir`, Chromium missing or not opening as `www-data`, reports folder without read/setgid for PHP-FPM, `web/config.php`, the nginx site (without a site, it shows the `sed` that generates one from `nginx.conf.example` with the installation folder and the installed PHP-FPM version) and `fastcgi_pass` pointing to a socket that does not exist or to another PHP version (shows the right line). On Ubuntu, `/usr/bin/chromium-browser` only calls the Chromium **snap**, which does not run as `www-data` ("cannot track application process"): the script recognizes it and shows how to install the Google Chrome `.deb`; the panel and `--pdf` pick the `.deb` browser before the snap by themselves. For the **Generate executive report** button: whether `noc-toolkit` is found, whether `www-data` reads `state/events.jsonl` and `config/settings.yaml` (when it fails, it shows the **diagnosis**: the `namei -l` of the path and the folder that blocks the way, the `getfacl` of the file — `www-data` entry missing or **mask zeroed** by a `chmod` after `setfacl` —, file system mounted without ACL, and the command that fixes it, including through the group with `general.state_group`) and whether it writes to the reports folder; as root, it **generates a real executive report as `www-data`** (`--days 1`, in a temporary folder deleted right after) and shows the warnings of that run — the expected ones (`www-data` does not read `.env` nor write the log to a file) show as `OK`. Run it as root for the tests as `www-data`; `update.sh` runs it by itself at the end. In a `git clone` installation, run it after `git pull`.

The panel is at `http://<server>/`; reports open at `/?view=<file>.html`. Any other path (including `/index.php` and `/config.php`) answers 404. `index.php` loads the `panel_*.php` files in the same folder: to take the panel to another server, copy the whole `web/` folder.

**PHP version:** every change to the panel is tested on PHP 8.2 and 8.4 (Debian 12 and 13), 8.5 and 8.6. The site generated from the example uses `/run/php/php-fpm.sock`, a link that the Debian/Ubuntu PHP-FPM package keeps pointing to the version in use (the newest one, if there is more than one), so changing versions does not require editing nginx. For a site created earlier and tied to one version (e.g. `php8.5-fpm.sock`), change `fastcgi_pass` to `unix:/run/php/php-fpm.sock;` and run `sudo nginx -t && sudo systemctl reload nginx`.

**Fedora/RHEL:** `sudo dnf install nginx php-fpm`; the PHP-FPM user is `apache` (or `nginx`, depending on `/etc/php-fpm.d/www.conf`), the socket is `/run/php-fpm/www.sock` and there is no `snippets/fastcgi-php.conf` (use `include fastcgi_params;`; the example's `fastcgi_param SCRIPT_FILENAME` stays the same). With SELinux: `sudo chcon -R -t httpd_sys_content_t /opt/noc-toolkit/web /opt/noc-toolkit/reports`.

**Panel configuration** (`web/config.php` or environment variables of the PHP-FPM pool): `reports_dir` / `NOC_REPORTS_DIR` (same folder as `general.output_dir`; default: `<installation>/reports`, the folder next to `web/` — an installation in another path, like `/opt/sistemas/noc-toolkit`, works without editing; if the configured `reports_dir` does not exist and the default does, the panel uses the default and warns at the top), `title` / `NOC_TITLE`, `timezone` / `NOC_TIMEZONE`, `max_files` / `NOC_MAX_FILES`.

**Security:** the reports show IPs, names and the network topology. In `nginx.conf.example` there are `allow`/`deny` per network and `auth_basic`, commented out: **enable at least one** before exposing the panel. `general.output_dir` should point to an absolute folder (e.g. `/opt/noc-toolkit/reports`), so that reports generated from any directory show in the panel.

**Validate without nginx:** `NOC_REPORTS_DIR=reports php -S 127.0.0.1:8080 -t web` and open `http://127.0.0.1:8080`.

### 2.4 Mode B — with authentication (web panel with login)

The panel with login and two profiles — **read-only** and **full access** — does in the browser what the command line does:
device registration (one by one, in bulk or importing TXT/CSV), tags, credential profiles and passwords (saved only in
`.env`, never displayed), jump hosts, provider/department/logo, `settings.yaml` options, on-demand runs with a live
log, schedules installed in crontab, user and group management, backup and an audit log of every change. It runs as
the toolkit owner (systemd) on `127.0.0.1:8088`, behind nginx. The interface is in Portuguese (Brazil) and English.
The home screen, **Network**, shows a device-by-protocol matrix with the last reading of each device, with a filter by
device, site or tag.

Optional: **AI chat** (Claude, Gemini, ChatGPT or NVIDIA) through a floating button on every screen. It requires an API key
from the provider, saved in **Settings → AI integration** (where report access is also allowed), and outbound HTTPS from the server to the internet. See the manual, section 16.

**One-command installation** — panel dependencies, systemd service, nginx site, append-only audit log and
first administrator:

```bash
sudo scripts/install_web.sh -n <panel-IP-or-name> \
     --tls-cert /etc/ssl/certs/noc-toolkit.crt --tls-key /etc/ssl/private/noc-toolkit.key   # recommended: HTTPS
sudo scripts/install_web.sh -n <panel-IP-or-name>          # HTTP only (password and cookie in clear text on the network)
```

Options: `--dir FOLDER`, `--user USER` (service owner; default: owner of the folder, never root), `--port 8088`,
`--admin NAME`, `-y`, `--force` (recreates service and site), `--dry-run`, `--tls-cert FILE --tls-key FILE` (site with HTTPS:
port 80 only redirects to 443; template in `web/nginx-web-https.conf.example`, with the command to generate a
self-signed test certificate), `--allow-http` (with the certificate: serves HTTP **and** HTTPS, no redirect and no
HSTS; template in `web/nginx-web-dual.conf.example`). With HTTPS the panel marks the cookie as `Secure` and sends HSTS by itself
(`web.cookie_secure: auto`); without HTTPS, administrators see a warning at the top of the panel.

**After installing:**

1. Sign in at `http://<panel-IP-or-name>/` with the administrator you created.
2. **Two-step verification (2FA):** comes **off by default**. While the account has no 2FA, the top of the
   panel shows a warning recommending it. Each user enables it in **My account**; the administrator turns it on or
   off for each user in **Settings → Users** (**Enable 2FA / Disable 2FA** button) or with
   `noc-toolkit web-user 2fa-on|2fa-off NAME`. To require it from a whole team, tick **Require 2FA from
   members** in the group (Settings → Groups); from all full-access users, `web.require_2fa_admin: true`.
3. Create the users (Settings → Users; read-only or full-access profile, groups per module).
4. Register credentials, devices and schedules in the panel; the general options are in **Settings → System**.
5. Language: each user picks Portuguese or English in **My account → Language**; the default is `general.language`.

**Update:**

```bash
cd /opt/noc-toolkit && git pull && bash scripts/install_deps.sh -e .
sudo systemctl restart noc-toolkit-web
```

Details, profiles and security (application firewall, proxy/client IP, backup): `docs/COMANDOS.en.md`, section 19.

## 3. Configuration

```bash
cp config/settings.example.yaml config/settings.yaml
cp inventory/devices.example.yaml inventory/devices.yaml
cp .env.example .env && chmod 600 .env
```

- **settings.yaml**: identity, language, thresholds, timeouts, credential profiles, commands per platform.

**Provider and department identity** — at the start of `config/settings.yaml`:

```yaml
general:
  language: en                                     # pt_BR (default) | en
  organization: "Provider Name"                    # provider/company
  department: "NOC — Network Operations Center"    # department that runs the toolkit
  logo: config/logo.png                            # optional: PNG/JPG/SVG up to 256 KB
  favicon: config/favicon.png                      # optional: tab icon (PNG/ICO/SVG up to 64 KB); empty = the logo
```

Or with the command, which writes to `settings.yaml` itself (keeps comments, owner and ACL; with a backup):

```bash
noc-toolkit identity -i                                       # asks for provider and department
noc-toolkit identity -o "Provider Name" -d "NOC — Network Operations Center"
noc-toolkit identity --logo config/logo.png
noc-toolkit identity --favicon config/favicon.png             # tab icon different from the logo
```

`scripts/install_panel.sh` asks for the provider and department when `organization` is empty (or takes `--org` and
`--dept`) and allows the panel to read the logo. The logo goes **embedded** in each report (the HTML stays
a single file, with no external resource) and shows next to the name at the top of the reports, the PDFs and the panel. The browser
tab icon is the `favicon`; without it, it is the logo itself (a wide logo is usually unreadable at 16×16 —
use a square image).

The text "Provider · Department" shows at the top, in the tab title and in the footer of **all reports** (modules,
executive, unsaved configuration and the PDFs generated from them), in the **web panel** (title and footer, read from the
same `settings.yaml`; `title` in `web/config.php` or `NOC_TITLE` take priority), in the header of the suggested
command files and in `check-config`. Without `organization`, only the department shows. The old `report_header` key
still works as the department when `department` is not filled in. Reports already generated keep the header they
were created with.
- **devices.yaml**: devices, groups, sites, tags and BGP rules per device (`expected_peers`, `ignore_peers`, `min_prefixes`/`max_prefixes`).

Accepted platforms: `huawei`, `juniper`, `cisco_ios`, `cisco_xe`, `cisco_xr`, `cisco_nxos`, `datacom` (DmOS), `extreme_exos` (EXOS / Switch Engine) and, for OLTs, `huawei_olt`, `zte_c300`, `zte_c600`, `nokia`, `fiberhome_an5000`, `fiberhome_an6000`, `datacom_olt`.
For Huawei and Juniper, set the **series** (device line), which defines the features checked by default:

```yaml
  - {name: CORE-HW-01, host: 10.255.0.1, platform: huawei_ne}     # NetEngine (NE40E, NE8000...)
  - {name: SW-HW-01,   host: 10.255.0.71, platform: huawei_s}     # S series / CloudEngine S
  - {name: CORE-JN-01, host: 10.255.0.2, platform: juniper_mx}
  - {name: LEAF-01,    host: 10.255.0.81, platform: juniper_qfx}   # also: juniper_ex
  - {name: X, host: 10.0.0.1, platform: huawei, series: s}        # equivalent form
```
Each module skips, with a warning, devices of platforms it does not support.

### Generate the inventory from a list (TXT)

Instead of writing the YAML by hand, put together a TXT with **name, IP, platform, group, site, SSH port and, optionally,
tags and credential** (templates in `inventory/devices.example.txt` and, for spreadsheets, `inventory/devices.example.csv`;
separator `;`, tab, `,`, `|` or spaces):

```text
# name          ip             platform     group    site             port    tags                     credential
BORDA-JN-01     10.255.0.11    juniper_mx   borda    Matriz           2222    senha-legada+regiao-sul  legado
OLT-NORTE-01    10.30.0.2      zte_c300     olt      "Filial Norte"   22      regiao-norte
```

```bash
cp inventory/devices.example.txt inventory/equipamentos.txt      # edit it (stays out of git)
noc-toolkit inventory-import inventory/equipamentos.txt --dry-run   # preview
noc-toolkit inventory-import inventory/equipamentos.txt             # creates/updates devices.yaml (with a backup)
```

The **SSH port** is set per device (`port: 2222`) and is the one used to connect by all modules (without `port`, `defaults.port` applies, 22). Devices already registered only get the TXT fields updated; rules (`bgp`, `gpon`...), credentials and comments are kept. **From a spreadsheet (CSV):** open `inventory/devices.example.csv` in Excel/LibreOffice (columns `nome;ip;plataforma;grupo;
site;porta;tags;credencial`), fill it in, save it as CSV in `inventory/` and import it the same way. It accepts `;` (Excel's default in
Portuguese) or `,`, quotes for cells with the separator inside (`"Filial, Norte"`) and both UTF-8 and Excel's
"CSV (comma delimited)" (Windows-1252, accents preserved). Copies in `inventory/*.csv` stay out of git.

```bash
cp inventory/devices.example.csv inventory/equipamentos.csv          # edit it in the spreadsheet
noc-toolkit inventory-import inventory/equipamentos.csv --dry-run
noc-toolkit inventory-import inventory/equipamentos.csv
```

Lines with errors (invalid IP, platform or port, repeated name) cancel the write, unless `--skip-invalid` is used.

**Tags** are used to run the checks on only part of the devices — for example those with a specific
password or in a region. To tag devices that **are already registered** (by hand or by an earlier import), the name
and the tag are enough; nothing else about the device changes and the tags are added to the ones it already has (`--replace-tags` replaces them).
Tags are saved in lowercase, with `-` instead of `_`/`.`/space (`Regiao_Sul` → `regiao-sul`), and show
next to the name of each device in the HTML reports, where the search also filters by them:

```text
nome;tags;credencial
BORDA-HW-01;senha-legada;legado
SW-ACESSO-07;regiao-sul;
```

```bash
noc-toolkit inventory-import inventory/marcar.txt
noc-toolkit system -t regiao-sul             # only the ones tagged regiao-sul
noc-toolkit bgp -c legado                    # only the ones using the "legado" credential profile
noc-toolkit list-devices -t regiao-sul       # checks who has the tag (tags and credential of each one)
noc-toolkit check-config                     # how many per tag/profile; warns about similar tags and merged tags (tags: [a+b])
noc-toolkit tag-rename Regiao_Sul regiao-sul # unifies similar spellings across the whole inventory (with a backup)
noc-toolkit tag-remove senha-legada          # removes the tag from the whole inventory
noc-toolkit tag-fix --dry-run                # splits merged tags in devices.yaml ([a+b] → [a, b]); without --dry-run it saves
noc-toolkit schedule list                    # tasks per tag from config/schedule.yaml (time → modules → tags)
noc-toolkit schedule crontab                 # generates the cron for these tasks
scripts/add_known_hosts.sh -i -t regiao-sul  # host keys only for the tagged ones
```

Details: [docs/COMANDOS.en.md](docs/COMANDOS.en.md#14-inventory-import--build-the-inventory-from-a-txt).

### Credentials (from most to least recommended)

1. A dedicated **SSH key**. In the profile: `key_file: ~/.ssh/id_ed25519_noc`.

   > **Careful:** link a key to a profile only when the profile's user signs in **with a key on every device** that uses the profile. With a key and a password in the same profile, the toolkit offers the key first and only tries the password if the device keeps the connection open after refusing the key. Devices that disconnect at that moment (some Huawei S, for example) never receive the password and the login fails with "key ... refused and connection closed by the device; password not tried". For users who sign in with a password, use a separate profile, without a key.

2. **System keyring**, which keeps the password encrypted in the operating system's vault:
   ```bash
   noc-toolkit keyring-set default
   ```
3. **`.env` file** with `chmod 600`. The toolkit warns if the permission is open.
4. **Interactive prompt**: with nothing configured, the password is asked when running (it does not show on screen).

Passwords are **not** accepted in `settings.yaml` or in the inventory. The toolkit refuses the file.

**Careful:** `username_env` and `password_env` hold the **name of an environment variable**, not the user or the password. The user can go directly in the profile; the password goes in `.env` (or in the keyring):

```yaml
# config/settings.yaml
credentials:
  default:
    username: noc-ro                  # user (plain text) — or username_env: NOC_SSH_USER
    password_env: NOC_SSH_PASSWORD    # NAME of the variable; the value goes in .env
```
```bash
# .env (in the folder where noc-toolkit runs; chmod 600 .env)
NOC_SSH_PASSWORD=the_password_here
```
If `username_env`/`password_env` hold something that is not a variable name (uppercase letters, digits and `_`), the toolkit stops with a message explaining the fix, without showing the value.

### Host keys (MITM protection)

Host key checking is on. Before the first use, add the device keys to `known_hosts`.
From the panel (Devices → **Host Keys**) or with `noc-toolkit hostkeys`, which also **alerts when a device's key
changes** and lets the administrator replace it after checking — and runs by itself when importing devices or restoring a backup
(`hostkeys` section of [docs/COMANDOS.en.md](docs/COMANDOS.en.md); FAQ 15.8):

```bash
noc-toolkit hostkeys                       # saves the missing ones, alerts on replaced ones (no login on the devices)
noc-toolkit hostkeys list                  # pending replacements
```

Or with the script, which checks against a list of reference fingerprints (`-r`) and also handles old
devices (SHA-1 only) through the system's `ssh`:

```bash
scripts/add_known_hosts.sh -i              # takes from inventory/devices.yaml only the ones missing from known_hosts and adds them
# or keep the list by hand in inventory/to_ssh.txt (stays out of git): one device per line — "10.255.0.1", "10.255.0.11:2222",
# "10.255.0.11 2222" or the same format as inventory-import (name ip platform group site port)
scripts/add_known_hosts.sh                 # → ~/.ssh/known_hosts; -n simulates, -k another file, -T timeout (5 s)
scripts/add_known_hosts.sh -j 30 -T 3      # 30 devices in parallel (default 10)
scripts/add_known_hosts.sh -r inventory/fingerprints.txt   # only saves the keys that match the reference
```

With `-r`, the fingerprint check is automatic. The reference (stays out of git if it is a `.txt` in `inventory/`)
has the IP — or `[ip]:port` — and the fingerprint exported from the device, in any of these formats:

```text
10.255.0.1   SHA256:+ipQ7jeP2JjFvcQY9XZH6i61Pzzs+FrDF4H3g2WpVi0
10.255.0.11  MD5:3f:a2:...:9c          # or the 16 hex pairs, with or without ":"
10.255.0.31  e4:1b:...:07              # 32 hex pairs = SHA-256
10.30.0.1    ssh-rsa AAAAB3NzaC1yc2E...  # public key in OpenSSH format
```

Only the key that matches is saved. A fingerprint **different** from the reference is not saved and shows as
"ATENÇÃO" (device/key replaced or attack) — exit code 3. A device without a reference is not saved either,
unless `-a` is used (then check it by eye, as without `-r`).

Devices are queried in parallel (`-j`, default 10): a large list with many unreachable ones takes ~one
timeout per batch, not one per device. The report comes out in the file's order. For each line it skips what is already
in `known_hosts`, tries `ssh-keyscan` and, if the device does not answer,
connects with `ssh` with the SHA-1 algorithms enabled only for that connection. In that case it saves the host key and stops at
authentication: it does not try a password or key, but the device may log a failed login attempt by
user `noc-keyscan` (change it with `NOC_KEYSCAN_USER`). At the end it shows the fingerprint of each key to check, the
devices that only accept SHA-1 and the ones that failed. It can also be done by hand:

```bash
ssh noc-ro@10.255.0.1          # accept after checking the fingerprint against the one provided by the device
# or, in bulk (check the fingerprints afterwards):
ssh-keyscan -H 10.255.0.1 10.255.0.11 >> ~/.ssh/known_hosts
```

Old devices that only speak SSH with SHA-1 (`diffie-hellman-group14-sha1`, `ssh-rsa` key) may be left out of `ssh-keyscan`, because current OpenSSH no longer offers those algorithms — and the error disappears in `2>/dev/null`. Check with `ssh-keygen -F <ip>`; if it does not show, add it enabling the old algorithms only for this:

```bash
ssh -o KexAlgorithms=+diffie-hellman-group14-sha1,diffie-hellman-group1-sha1,diffie-hellman-group-exchange-sha1 \
    -o HostKeyAlgorithms=+ssh-rsa -o StrictHostKeyChecking=accept-new noc-ro@10.255.0.1 exit
```

To check the fingerprint on the device: Huawei `display ssh server-info` or `display rsa local-key-pair public`; Juniper `show system ssh host-key`; Cisco `show ip ssh`. Only turn off `strict_host_key_checking` in a lab.

### Check the configuration

```bash
noc-toolkit check-config
```

Besides settings, inventory and credentials, it lists the inventory devices **without a host key in `known_hosts`** —
add them before running (commands above). After a run, the **Negotiated SSH algorithms** section of each
report shows what each device negotiated and highlights those that still depend on **SHA-1**, to plan
the SSH upgrade on them.

## 4. Usage

```bash
noc-toolkit bgp                              # all devices in the inventory
noc-toolkit bgp --site Matriz --open         # filters by site and opens in the browser
noc-toolkit bgp --role borda --tag transito  # combined filters
noc-toolkit system -t regiao-sul -c legado   # only those tagged regiao-sul that use the "legado" password
noc-toolkit bgp -d BORDA-HW-01 --include-raw # one device, with raw outputs in the HTML
noc-toolkit bgp --platform juniper --json    # also exports JSON (history/executive report)
noc-toolkit bng -d BNG-HW-01 --pdf           # also generates the PDF (all modules; needs chromium)
noc-toolkit bgp --pdf-only-problems          # PDF only with the devices in WARNING/CRITICAL (for tickets)
noc-toolkit bgp --pdf-only-problems --pdf-title "Ticket 12345 - Carrier X"   # title at the top of the PDF
noc-toolkit cleanup --keep-days 90           # deletes HTML/PDF/JSON older than 90 days from the reports folder
noc-toolkit bgp --dry-run                    # shows targets and commands without connecting
noc-toolkit bgp -w 20                        # 20 simultaneous connections
noc-toolkit -v bgp                           # detailed logs on the console
noc-toolkit ospf-mpls -r core --open         # OSPF + LDP of the core (section 6)
noc-toolkit system -r core --open            # CPU, memory, disk, logs and alarms (section 7)
noc-toolkit environment -r core --open       # power supplies, fans, temperature, optics and CRC (section 8)
noc-toolkit gpon -r olt --open               # offline ONUs and bad signal per PON (section 9)
noc-toolkit bng -r bng --open                # BNG: subscribers, pools, RADIUS, CGNAT (section 10)
noc-toolkit cgnat --open                     # dedicated CGNAT: A10, SRX, Hillstone, F5 (section 10)
noc-toolkit executive-report --days 7 --open # outages and trends of the week for management (section 11)
```

Reports go to `reports/bgp_health_YYYYMMDD_HHMMSS.html`. Logs go to `logs/noc-toolkit.log`, rotated and with masked passwords.

**Exit codes:** `0` OK · `1` warning · `2` critical · `3` execution error. They are meant for scheduling (cron/systemd).

### Commands run by default

| Platform | Commands |
|---|---|
| Huawei | `display bgp peer` · `display bgp ipv6 peer` · `display bgp vpnv4 all peer` · `display bgp vpnv6 all peer` |
| Juniper | `show bgp summary \| display xml` |
| Cisco IOS / IOS-XE | `show bgp all summary` |
| Cisco IOS-XR | `show bgp all all summary` |
| Cisco NX-OS | `show bgp all summary vrf all` |

The commands can be changed in `settings.yaml` (`modules.bgp.commands`) or per device (`bgp.commands`). Only `show`/`display` are accepted.

In **all modules**, Huawei VRP (NE, S series, CloudEngine — not the OLTs) also run `compare configuration`
(read-only): a running configuration different from the saved one becomes a **CRITICAL** "Unsaved configuration" occurrence, and the
report's "Saved configuration" section lists those devices. On each `system` run, if there are any,
an HTML with only them is also produced (`config-nao-salva_health_<date>.html`, shown in the panel as "Unsaved configuration
(Huawei)"); with none, the file is not generated. Turn it off with `general.check_saved_config: false`.

### Evaluation rules

| Situation | Severity |
|---|---|
| Session not Established (Idle, Active, Connect...) | CRITICAL |
| Session brought down by maximum-prefix (`PfxCt`) | CRITICAL |
| Peer listed in `expected_peers` does not exist on the device | CRITICAL |
| Device unreachable, authentication failure or unknown host key | CRITICAL |
| Uptime below `flap_threshold_minutes` | WARNING |
| Established without prefixes, or outside `min_prefixes`/`max_prefixes` | WARNING |
| OutQ greater than `max_out_queue` | WARNING |
| Remote AS different from the inventory's `remote_as` | WARNING |
| Administrative shutdown, unsupported AF/command | INFO |
| **Peer without description** (IPv4 and IPv6), neither in the configuration nor in the inventory's `expected_peers` | INFO (one occurrence per device, with the list) |
| Peer with `status: disabled` in the inventory | does not alarm (shows as DISABLED) |

The description comes from the configuration: `display current-configuration configuration bgp | include description` (Huawei) and
`show running-config | include description` (Cisco IOS/XE), only the description lines; on Juniper it already comes in the summary.
IOS-XR and NX-OS are not checked (they show under "No description check"). The report gets the **Peers
without description** card (IPv4 · IPv6) and the section with the list; the panel shows a card with the count from the last `bgp`.
Turn it off with `modules.bgp.check_descriptions: false`.

**Suggested commands:** when there are pending items, `bgp` and `environment` save next to the report the file
`<module>_health_<date>.descricoes.txt`, with the commands to describe each peer/interface in the vendor's format
(Huawei VRP, Cisco IOS/XE/XR/NX-OS, Juniper, Datacom, Extreme) and `<DESCRICAO>` to fill in. It is just a draft for the
maintenance window — the toolkit **applies nothing**. The report and the panel ("Commands", in the report list) have the
link. Turn it off with `description_commands: false` in the module.

## 5. Automatic peer discovery (`bgp-discover`)

Connects to the device, collects **all** IPv4, IPv6, VPNv4 and VPNv6 peers (including those in VPN-instance/VRF) and saves them in `bgp.expected_peers` of `devices.yaml`:

- `status: disabled`: peer with no connection (not Established) for **more than 30 days**. The health check stops alarming.
- `status: enabled`: all the others, including those down for less time. They keep alarming.

```bash
noc-toolkit bgp-discover -d BORDA-HW-01 --dry-run   # shows what would change, without saving
noc-toolkit bgp-discover -d BORDA-HW-01             # saves (creates devices.yaml.bak-<date>)
noc-toolkit bgp-discover --role borda --days 45     # several devices, another limit
noc-toolkit bgp-discover --all                      # whole inventory (requires --all on purpose)
noc-toolkit bgp-discover --demo                     # example without accessing the network
```

Example of what is saved:

```yaml
    bgp:
      expected_peers:
        - address: 10.255.0.2
          remote_as: 65000
          afi: [ipv4, vpnv4, vpnv6]
          status: enabled
          discovery: Established (2026-12-06)
        - address: 2001:db8:cafe::2
          vrf: CLIENTE-CORP
          remote_as: 64512
          afi: [ipv6]
          status: disabled
          discovery: Idle há 45d 20h20m (2026-12-06)
```

Behavior when saving:

| Situation | What happens |
|---|---|
| New peer | Added at the end of `expected_peers` |
| Existing peer (same address + VRF) | Updates `remote_as`, `afi`, `status` and `discovery`; keeps `description`, `min_prefixes`, `max_prefixes` and other manual fields |
| `pin_status: true` in the entry | The status is never changed by discovery (useful for manual exceptions) |
| Peer in the inventory that disappeared from the device | Kept and listed in the output with `?`. The health check alarms it as "expected peer not found"; remove it by hand if it was decommissioned |
| Unreachable device | Not changed |
| File | Comments and formatting preserved, automatic backup, atomic write, original permission kept |

Limits of each platform:
- **Unknown down time** (e.g. Cisco `never`): the peer stays `enabled`, since the 30 days cannot be proven. The reason shows in `discovery`.
- **Juniper:** a down peer does not report its family or VRF in `show bgp summary`. It is saved without `afi`; complete it by hand if needed.

The default days limit is in `settings.yaml`: `modules.bgp.discover_disable_after_days`.

## 6. IGP & MPLS Health Check (`ospf-mpls`)

One command, 10 features: **OSPF, OSPFv3, IS-IS, LDP** (sessions and adjacencies), **RSVP-TE, SR-MPLS, SR-TE, VPLS, VPWS and EVPN**. Each platform and series has a default set; `-F` restricts the run.

```bash
noc-toolkit ospf-mpls                                # everything, default features per platform/series
noc-toolkit ospf-mpls -r core --open                 # core
noc-toolkit ospf-mpls -F ospf -F isis -F ldp         # IGP + LDP only
noc-toolkit ospf-mpls -r pe -F vpls -F vpws          # L2VPN only on the PEs
noc-toolkit ospf-mpls -p huawei_s                    # Huawei S series switches
noc-toolkit ospf-mpls --demo --open                  # example: NE, S, MX, QFX, XE, XR, Datacom, Extreme
```

| Feature | Main alerts |
|---|---|
| OSPF / OSPFv3 / IS-IS | Stuck adjacency (Init, ExStart, Exchange, Loading, Down), with a hint of the cause; expected neighbor missing; possible flap |
| LDP | Session not Operational; **IGP Full without an LDP session**; **link with an IGP adjacency without an LDP adjacency** (label blackhole risk) |
| RSVP-TE | Head-end LSP down; **LSP on the protection path** (primary unavailable) |
| SR-MPLS | Expected prefix-SID missing from the label table |
| SR-TE | Policy down; **policy on a lower-preference candidate path** (main path unavailable) |
| VPLS / VPWS | Service or PW down; **PW with a recent drop**; **unstable PW** (many transitions to Up) |
| EVPN | BGP EVPN session not Established; EVPN instance down or **degraded** (Junos) |
| All | **History:** went down and came back, disappeared or new drops since the last check |

Commands per vendor, feature matrix, full rules and configuration: [docs/COMANDOS.en.md](docs/COMANDOS.en.md#6-ospf-mpls--igp--mpls-health-check).

**Validation level per vendor:**
- **Huawei (NE/S), Juniper (MX/QFX/EX) and Cisco:** known formats of these systems, covered by samples and tests.
- **Extreme EXOS:** formats from Extreme's official documentation. RSVP-TE and IS-IS still need validation.
- **Datacom DmOS:** own SSH driver (Netmiko has no DmOS driver) and commands with `| nomore`. OSPF and LDP follow confirmed commands. The VPLS/VPWS `show` commands have no public documentation, so they are an assumption to validate. OSPFv3, IS-IS and RSVP-TE come off until validated.
- **Protection against false OK:** if an output has data and the parser recognizes nothing, the device gets a WARNING "unrecognized output". **Validate with `--include-raw` on first use.**
- **Device clocks:** PW uptime on Huawei and Junos is calculated from dates, so the devices need NTP.

### Automatic discovery (`ospf-mpls-discover`)

Without expected items in the inventory, the toolkit only sees what is in the output: a neighbor, PW or LSP that **disappeared** without ever being registered goes unnoticed. `ospf-mpls-discover` solves this like `bgp-discover`: it saves OSPF/OSPFv3/IS-IS neighbors, LDP peers, RSVP-TE LSPs, prefix-SIDs, SR-TE policies, VPLS/VPWS services and EVPN instances/peers as expected.

```bash
noc-toolkit ospf-mpls-discover -r core --dry-run   # shows what would change
noc-toolkit ospf-mpls-discover -r core             # saves (with a backup)
noc-toolkit ospf-mpls-discover -r pe -F vpls -F vpws --days 15
```

Manual fields and comments are preserved; objects down for more than 30 days (when the device reports the time) come in as `disabled`. Details: [docs/COMANDOS.en.md](docs/COMANDOS.en.md#7-ospf-mpls-discover--igp-mpls-and-service-discovery).

### History between runs (outages and flaps)

`bgp` and `ospf-mpls` save the state and uptime of each object in `state/history.json` and compare them with the next run. That way, a session or PW that went down and came back **between** two manual checks shows as a WARNING, along with objects that disappeared and drop counters that increased. Use `--no-history` for a one-off test that should not affect the history.

Each change is also appended to `state/events.jsonl`, the basis of the executive report (section 11).

## 7. System Health Check (`system`)

CPU, memory, disk/flash, recent logs and active alarms, in a single run.

```bash
noc-toolkit system                               # whole inventory
noc-toolkit system -C cpu -C memory -C disk      # resources only
noc-toolkit system -C logs --hours 4 -d PE-XR-01 # logs of the last 4 hours
noc-toolkit system --demo --open                 # example
```

| Item | Main alerts (default) |
|---|---|
| CPU / memory / disk | Current usage: warning at 70% / 80% / 80%; critical at 90%. Adjustable in `settings.yaml` and per device |
| CPU peak (Huawei `Max`) | Peak ≥ 90%: **critical** if it happened in the last 4h, **warning** up to 24h, **information** after that (device clock; `cpu_peak_*` in `settings.yaml`) |
| CPU consumers (Huawei) | With CPU above the warning limit, the occurrence and the report show the 5 biggest consumers at the moment (VRP8 `ServiceName/UseRate` table or VRP5 `TaskName`, without idle tasks) |
| Logs (24h) | crit/alert/emerg events; 20+ errors in the window; hardware events (FAN, POWER, PSU, TEMP...); device restart |
| Active alarms | Critical/Major = critical; Minor/Warning = warning; `alarm_ignore` list for known noise |
| Management plane (Huawei, Cisco IOS/XE, Juniper) | Telnet, HTTP or HTTPS enabled = **critical**; SSH/VTY or SNMP without a source ACL = warning. Read-only commands; the SNMP configuration does not go into the report. Severity adjustable per device (`severity_overrides`). Details in `docs/COMANDOS.en.md` |

- **Junos:** syslog carries no severity, so it is inferred from keywords (marked with `*` in the report). On disk, only `/`, `/var`, `/config` and `/tmp` are evaluated (read-only packages always show 100%).
- **Logs that never finish arriving:** if the device does not answer the logs command within `ssh.read_timeout`, or rejects it (Juniper without permission), the logs become a WARNING and CPU, memory, disk and alarms are checked as usual.
- **Datacom:** commands and formats not yet validated on a real device (generic parser); disk is not checked. **Validate with `--include-raw` on first use.**
- The command block now accepts `dir` and filter pipes (`| include`, `| match`, `| last N`...). Pipes that write or redirect the output (`save`, `redirect`, `tee`, `append`) remain blocked.

Commands per vendor, rules and configuration: [docs/COMANDOS.en.md](docs/COMANDOS.en.md#8-system--system-health-check).

## 8. Environment Health Check (`environment`)

Hardware and the physical layer in one run: **power supplies**, **fans**, **temperature per sensor**, **optical modules** (Rx, Tx, temperature, voltage, current) and **errors/CRC** of the physical interfaces.

```bash
noc-toolkit environment                                  # whole inventory
noc-toolkit environment -C power -C fans -C temperature  # hardware only
noc-toolkit environment -C optics -t borda               # optical signal only
noc-toolkit environment -C errors -d PE-XR-01            # errors/CRC since the last run
noc-toolkit environment --demo --open                    # example
```

| Item | Main alerts |
|---|---|
| Power supplies / fans | Failure = critical; absent = warning (adjustable); 0 rpm rotation (IOS-XR) = failure |
| Temperature | The device's own thresholds (Minor/Major/Fatal, Upper, Crit Hi...); without a reported threshold: 70/85 °C |
| Optics (GBIC/SFP/QSFP) | Rx/Tx/temperature beyond the module's own **alarm** (critical) or **warning** (warning) thresholds; Rx less than 2 dB from the low alarm; **no light**; worst lane in multi-lane modules |
| Errors and CRC | **New CRCs** and **error rate** since the last run (counters are kept in `state/`); on the first run, only the accumulated total (INFO) |
| **Active interfaces without description** | WARNING (one occurrence per device, with the list): **up** interface without a description, physical ports and aggregates (Eth-Trunk, ae, Port-channel, Bundle-Ether); loopback, Vlanif, management and subinterfaces are left out. Uses the same output as the counters (`display interface`, `show interfaces`); the VRP default description (`HUAWEI, ... Interface`) counts as no description. Card in the report and in the panel. `check_descriptions: false` turns it off; `description_exclude` (regex) adjusts what is left out |

- **Counters:** the error rate is only calculated from the **second** run on; run it often (e.g. every shift) so the interval is short and CRC shows early.
- **Logical interfaces** (Eth-Trunk, Port-channel, Bundle-Ether, ae, Vlanif, subinterfaces) are left out: the errors show on the physical ports.
- **To validate on a real device:** Datacom commands and `display interface transceiver verbose` on the NE40E. **On IOS-XR**, configure the optics per port (`show controllers optics R/S/I/P`) in `modules.environment.commands.cisco_xr.optics`.

Commands per vendor, rules and configuration: [docs/COMANDOS.en.md](docs/COMANDOS.en.md#9-environment--environment-health-check).

## 9. GPON Health Check (`gpon`)

Offline ONUs and optical signal per PON, separating a customer's problem from a network problem (feeder, splitter, OLT port).

```bash
noc-toolkit gpon                                 # all OLTs in the inventory
noc-toolkit gpon -C status                       # offline ONUs only (fast)
noc-toolkit gpon -d OLT-CENTRO-01 --port 0/1/3   # one PON
noc-toolkit gpon --demo --open                   # example
```

| Situation | Severity |
|---|---|
| PON with no ONU online | CRITICAL — fiber break, splitter or port |
| 4+ ONUs in LOS on the same PON (or half of it) | CRITICAL — feeder/splitter |
| 4+ ONUs with dying-gasp on the same PON | WARNING — power outage in the region |
| 20% / 50% of the PON's ONUs down | WARNING / CRITICAL |
| 30%+ of the PON's ONUs with bad signal | CRITICAL — widespread bad signal |
| Isolated ONUs with Rx ≤ −26 / −28 dBm, saturation ≥ −8 dBm or Rx at the OLT ≤ −28 / −30 dBm | WARNING on the PON, with the worst ONU |

- **Inventory:** `platform: huawei_olt`, `zte_c300`, `zte_c600`, `nokia`, `fiberhome_an5000`, `fiberhome_an6000` or `datacom_olt`.
- **Two-round collection:** the ONU list reveals the PONs, and the signal is queried per PON (up to 64; pin them with `gpon.ports` in the inventory or `--port`).
- **Validation:** Huawei, ZTE and Nokia use known formats. **FiberHome and Datacom** use a generic table parser and commands not yet validated on a real device: **run with `--include-raw` on first use** and adjust `modules.gpon.commands` if needed.

Commands, rules and configuration: [docs/COMANDOS.en.md](docs/COMANDOS.en.md#10-gpon--gpon-health-check).

## 10. BNG and CGNAT (`bng`, `cgnat`)

### BNG Health Check (`bng`)

Subscriber concentrators from **Huawei** (ME60, NE40E, NE8000 — `huawei_ne`) and **Juniper MX** (`juniper_mx`), **with or without CGNAT**.

```bash
noc-toolkit bng -r bng                       # BNGs in the inventory
noc-toolkit bng -r bng -C subscribers        # subscribers only (fast)
noc-toolkit bng -r bng --cgnat -C cgnat      # CGNAT only
noc-toolkit bng --demo --open                # example
```

| Item | Main alerts |
|---|---|
| Subscribers | **Sharp drop** since the previous run (15% warning / 30% critical) = mass disconnection; expected minimum; Junos: sessions stuck outside ACTIVE |
| IP pools | Exhausted pool (critical); usage ≥ 80/90% |
| RADIUS | All servers in the group down (critical); some down (warning, no redundancy) |
| Licenses | BAS users / `scale-subscriber` / CGN sessions ≥ 80/90% |
| IPv6 | Drop only of IPv6 subscribers (DHCPv6/PD, RA); IPv6 at zero; NA and PD pools/prefixes ≥ 80/90% |
| CGNAT | Addresses and **ports** of the NAT pools ≥ 80/90%; service card down or with high CPU; drop in NAT sessions; zero sessions with subscribers online |

The module only handles devices marked as BNG/CGNAT (`bng:` section in the inventory, or role/tag `bng`, `bras`, `cgnat`); core and border routers are left out. **CGNAT per device**, in the inventory: `bng: {cgnat: true}` (on the box itself), `cgnat_card: spc3` or `msmpc` (Juniper) and `subscribers: false` for a dedicated CGNAT. Huawei's CGNAT commands and Junos's IP pool command still **need validation on a real device**: run with `--include-raw` on first use. Details: [docs/COMANDOS.en.md](docs/COMANDOS.en.md#11-bng--bng-health-check-with-and-without-cgnat).

### Dedicated CGNAT (`cgnat`)

CGNAT devices **A10 Thunder CGN** (`a10`), **Juniper SRX** (`juniper_srx`), **Hillstone** (`hillstone`) and **F5 BIG-IP** (`f5`), with **dynamic NAT** (PAT/PBA) and **fixed NAT** (deterministic / Fixed-NAT / static).

```bash
noc-toolkit cgnat                            # all dedicated CGNATs
noc-toolkit cgnat -p a10 -C counters         # only failures and limits of the A10s
noc-toolkit cgnat --demo --open              # example
```

| Item | Main alerts |
|---|---|
| Pools (dynamic NAT) | Port or block usage ≥ 80/90% |
| Failures (dynamic NAT) | Increase in "port unavailable"/translation failures since the previous run = pool without a free port |
| Fixed NAT | Increase in "port unavailable"/"quota exceeded" = **subscriber exceeding their own block**; use of the standby pool (F5 backup members) |
| Quota | Subscribers reaching the maximum of ports/blocks |
| Sessions | Table ≥ 80/90%; failures creating sessions |
| HA | Device or pair not active/standby, missing pair, failover since the last run |

Counters accumulate on the device: the alarm is about the **increase between runs** (the first one only records). The commands come from the vendors' documentation and **need validation on a real device**; unrecognized output is already attached to the report. CGNAT on a router card (Huawei CGN/VSU, MX SPC3/MS-MPC) stays in `bng`. Details: [docs/COMANDOS.en.md](docs/COMANDOS.en.md#12-cgnat--cgnat-health-check-a10-juniper-srx-hillstone-f5).

## 11. Executive outage report (`executive-report`)

Reads `state/events.jsonl` and generates an HTML report for management: total outages in the period with the change over the previous period, chart of outages per day, outages per category (BGP, OSPF, LDP, VPWS, Power supply, Optics...), top devices, **recurring** objects and a filterable list of events.

With `system` runs in the period, it also shows the **CPU and disk trend**: the network's maximum and average per day, a ranking per device with the change and a mini chart and, for disk, **in how many days each device reaches 90%** at the current pace. The **CPU peaks (≥ 90%)** section counts,
per device, the week's occurrences with day and time — the peak recorded by the device itself (Huawei `Max`) and
the toolkit's measurements above the limit —, shows the distribution by hour of the day and day of the week and marks as a
**pattern** the device with half or more of its peaks at the same hour (backup, BGP flap, SNMP polling). Each peak
that coincides with a **BGP, OSPF, LDP... outage** on the same device gets the label `↯ BGP peer ... went down and came back
~02:12`, and the **"Who uses CPU when it is high"** table shows, per device, the service that appears most often
among the biggest consumers in the measurements with high CPU. The **"BGP peers that always drop at the same time"** section lists
sessions with 3+ drops and half or more of them at the same time of day (±45 min), with the days of the week and whether there was
a CPU peak along with them — without a peak, the cause tends to be on the other side (maintenance window, routine). The time of the
BGP drop comes from the session's "Up/Down" (real time), including for sessions that are down.

With `bgp` and `environment` runs, the **"Standardization — BGP peers and interfaces without description"** section shows the
current total of each, the change in the period (**falling** = standardization moving forward), the **week by week** table and the
devices with the most pending items, with a mini chart. Each device counts by its last measurement up to the day, so a
tag-filtered run does not look like a drop. Recorded in the history from v0.51.0 on.

With `environment` and `gpon` runs, it shows the **Rx evolution per link** (each optic and the median of each PON): change in the period, trend in dB/day, margin to the limit and **in how many days it reaches the alarm**, to catch a degrading fiber or connector before it goes down.

With `bng` and `cgnat` runs, it shows the **online subscribers per BNG** (change in the period, biggest drop between checks and **in how many days it reaches the license limit**) and the **capacity of the IP pools** (groups of the same domain or `link` chain added together, usage per domain reported by Huawei, IPv6 PD and ND/RA prefixes, and ports of the CGNAT dynamic NAT pools; suspension/debt pools are left out): growth in the period, points per day and **in how many days it runs out**.

```bash
noc-toolkit executive-report --open                      # last 7 days
noc-toolkit executive-report --days 30 --json            # month
noc-toolkit executive-report --days 7 --pdf              # week, with a PDF for e-mail (sudo apt install chromium)
noc-toolkit executive-report --since 2026-11-01 --until 2026-11-30 -m bgp
noc-toolkit executive-report --demo --open               # example
```

The report depends on how often the checks run: run `bgp`, `ospf-mpls`, `system`, `environment` and `gpon` every shift to capture the outages between runs and have enough points for the trends.

## 12. Read-only user on the devices (recommended)

**Juniper**
```
set system login class noc-toolkit permissions view
set system login class noc-toolkit allow-commands "show log"
set system login user noc-ro class noc-toolkit authentication ssh-ed25519 "ssh-ed25519 AAAA..."
```
The predefined `read-only` class only has the `view` permission, and `show log` requires `trace`: with it, the `system` module gets no logs (WARNING "The device rejected the command"). `allow-commands` grants only `show log`, without the rest of the `trace` permission.

**Huawei VRP**
```
aaa
 local-user noc-ro password irreversible-cipher <password>
 local-user noc-ro privilege level 1
 local-user noc-ro service-type ssh
ssh user noc-ro authentication-type password
ssh user noc-ro service-type stelnet
```
The `display bgp` commands usually work at level 1. If one is denied, adjust the level with `command-privilege` according to the VRP version — including `compare configuration` (saved configuration check), which on some versions requires a higher level; when denied, it shows as INFO "Could not check".

**Cisco**: IOS/XE with a `privilege 1` user (or a parser view restricted to `show bgp`, `show ip ospf`, `show mpls ldp`, `show processes`, `show logging` `show file systems`, `show environment` and `show interfaces`); NX-OS with the `network-operator` role; IOS-XR with a read-only usergroup (e.g. `read-only-tg`).

**Extreme EXOS**
```
create account user noc-ro
```
`user` accounts, unlike `admin`, only run `show`. The password is asked by the device itself.

**Datacom DmOS**: create a local user in a group without configuration permission. In the versions we know, the group is `audit`; confirm in the documentation of the version in use:
```
config
aaa user noc-ro password <password> group audit
commit
```

## 13. Troubleshooting

The messages below are shown in the reports in the language of `general.language`: in Portuguese as listed, in English as in parentheses.

| Symptom | Likely cause |
|---|---|
| `Host key desconhecida` (unknown host key) | Device not in known_hosts (section 3) |
| `Timeout` | ACL/firewall, route or SSH disabled; test with `ssh -v` |
| `Falha de autenticação` (authentication failure) ... `sem acesso` (no access) | The login was refused and no command was run: wrong credential, incorrect `credential` profile in the inventory, empty user at the prompt, or a TACACS/RADIUS refusal. Check with `noc-toolkit check-config` and look up the reason on the TACACS/RADIUS server |
| `Falha de autenticação` on only some devices, and one at a time (`-w 1`) they log in | TACACS/RADIUS may be refusing because of too many logins: limit them with `ssh.max_logins_per_credential` (e.g. 5) or reduce the `workers` |
| `Login aceito, mas sem permissão` (login accepted, but no permission) or WARNING `Sem permissão` | The login passed and the device denied the command: allow it for the toolkit user (TACACS/RADIUS authorization or privilege level). `noc-toolkit <module> -d NAME --dry-run` lists the commands |
| "`username_env`/`password_env` deve conter o NOME de uma variável" (must contain the NAME of a variable) | The user or the password was put in these fields: use `username:` for the user and leave the password in `.env` (`NOC_SSH_PASSWORD=...`) or in the keyring |
| `Algoritmos SSH incompatíveis` (incompatible SSH algorithms) / with `-v`: "Incompatible ssh peer (no acceptable kex algorithm)" | The device only accepts SHA-1 algorithms and the environment has **paramiko 5**, which removed them. Run `pip install -c requirements.lock -e .` (the toolkit requires `paramiko<5`); `noc-toolkit check-config` shows the version. If it persists, upgrade the device's SSH |
| Old device does not negotiate SSH | Adjust `ssh.disabled_algorithms` or upgrade the device's SSH |
| Very large VPNv4 times out | Increase `ssh.read_timeout` |
| `'...' não retornou dados` (returned no data) (INFO) | AF not configured on the device; remove the command from the list |
| Juniper "sem rpc-reply" (no rpc-reply) | Command without `\| display xml` |
| Datacom hangs at `--More--` / timeout | DmOS version without `\| nomore`: adjust the commands in `modules.ospf-mpls.commands.datacom` |
| `ospf-mpls` without neighbors on a Datacom | Different output layout: run with `--include-raw` and compare with `noc_toolkit/modules/ospf_mpls/samples/` |
| LDP column "NÃO" (NO) on a link without MPLS on purpose | Add the router-id to `ldp.sync_exclude` or the interface to `ldp.sync_exclude_interfaces` |
| WARNING "saída não reconhecida" (unrecognized output) | Layout different from the expected one: run with `--include-raw`, adjust the command in `commands` or send the sample so the parser can be adjusted |
| Negative, missing or odd PW uptime (Huawei/Junos) | Device clock out of sync: configure NTP |
| Many INFO "comando não retornou dados" (command returned no data) | Feature not used on that device: turn it off with `features:` in the inventory or in `settings.yaml` |
| History reporting drops after a device replacement | Delete `state/history.json` (or only the device's entry) |
| `system`: logs outside the window or empty | Device clock out of sync (NTP) or small log buffer; increase the buffer or the window with `--hours` |
| `system`: a known alarm always present | Add the text to `modules.system.alarm_ignore` (or `system.alarm_ignore` on the device) |
| `system`: Cisco IOS `show logging` slow | Large buffer; use `modules.system.commands.cisco_ios.logs: ["show logging \| include %"]` |
| `environment`: optic "sem luz" (no light) on an unused port | Add the port to `ignore_interfaces` or use `no_light_severity: info` (settings or on the device) |
| `environment`: power supply absent on purpose | `ignore_components: ["PWR2"]` on the device or `absent_severity: info` |
| `environment`: CRC only as INFO | First run (no baseline) or `--no-history`: run again to see the delta |
| `gpon`: "saída não reconhecida" (unrecognized output) (FiberHome/Datacom) | Different command or layout in your version: run with `--include-raw`, adjust `modules.gpon.commands` and send the sample so the parser can be adjusted |
| `gpon`: Huawei without signal (Rx "—") | `display ont info summary` does not exist in the version: change `signal_port` in `modules.gpon.commands.huawei_olt` |
| `gpon` slow on a large OLT | Limit the 2nd round with `max_ports` or pin the PONs in `gpon.ports`; or run `-C status` |
| Panel: "Pasta de relatórios não encontrada" (reports folder not found) | Wrong `reports_dir` in `web/config.php` (or `NOC_REPORTS_DIR`), or PHP-FPM without read permission on the folder |
| Panel lists the folder, but not the new reports | Reports generated in another folder (use an absolute `general.output_dir`) or without the PHP-FPM group (`chmod 2750` + `chgrp` on the folder) |
| `nginx -t`: "try_files directive is duplicate" | Old example (v0.9.0): remove `try_files` from `location = /`, since `snippets/fastcgi-php.conf` already sets it. Use the current `web/nginx.conf.example` |
| Panel: 502 Bad Gateway | Wrong PHP-FPM socket in `fastcgi_pass` (see `ls -l /run/php/`; after changing the PHP version, use `/run/php/php-fpm.sock`) or service stopped (`systemctl status php*-fpm`) |
| `bng`: subscriber drop right after planned maintenance | Expected: the comparison is with the previous run. Run again after the return, or use `--no-history` during the window |
| `bng`: CGNAT does not show | Missing `bng: {cgnat: true}` on the device (or use `--cgnat`); on Juniper, check `cgnat_card` (`spc3` or `msmpc`) |
| Authentication failure only on some devices (e.g. A10), with the same password that works with `ssh` | The device only accepts the password through keyboard-interactive: the toolkit already tries this method (`ssh.keyboard_interactive: true`). If it persists, test on the server: `ssh -o PreferredAuthentications=keyboard-interactive user@IP` |
| "Login aceito, mas o equipamento não mostrou o prompt esperado" (login accepted, but the device did not show the expected prompt) | The login passed and the session hung at `enable` or at paging. Run with `-v` on one device (`noc-toolkit <module> -d NAME -v`): the terminal shows the dialog with the device (passwords masked) |
| `% Command authorization failed` (A10 with TACACS) | The driver already repeats `enable` and the command. If it persists, TACACS does not authorize the user: allow `enable` and the CGNAT `show` commands for them |
| `cgnat`: SRX skipped | The SRX needs `platform: juniper_srx` (or `series: srx`); an MX with CGNAT stays in `bng` |
| `cgnat`: counters without change | First run (only records) or `--no-history`; the change shows from the second run on |
| `executive-report` empty | There is no `state/events.jsonl` yet: run `bgp`/`ospf-mpls` without `--no-history` |

## 14. Structure

```
noc-toolkit/
├── config/settings.example.yaml
├── inventory/devices.example.yaml · devices.example.txt · devices.example.csv (templates for inventory-import)
├── CHANGELOG.md
├── docs/ARQUITETURA.md · docs/COMANDOS.md · docs/COMANDOS.en.md
├── noc_toolkit/
│   ├── cli.py         reads the command line and calls the command
│   ├── commands/      one file per subject: collect, reports, inventory, ssh, config, schedule, backup, web
│   ├── web/           panel with login (screens in web/routes/)
│   ├── core/          settings, inventory, credentials, connection, drivers, runner, report, history,
│   │                  executive (outage report), yamledit (inventory editing), i18n (languages), models
│   ├── i18n/          translation catalogs (en.json); the source text is Portuguese
│   ├── modules/
│   │   ├── base.py    module contract
│   │   ├── bgp/       module, parsers, evaluator, discovery, samples/
│   │   ├── ospf_mpls/ module, parsers (IGP/LDP), te_sr, srte_evpn, l2vpn, evaluator, discovery, samples/
│   │   ├── system/    module, parsers (CPU, memory, disk, logs, alarms), samples/
│   │   ├── environment/ module, parsers (power supplies, fans, sensors, optics, counters), samples/
│   │   ├── gpon/      module, parsers (Huawei, ZTE, Nokia, FiberHome, Datacom), samples/
│   │   ├── bng/       module, parsers (subscribers, pools, RADIUS, license, CGNAT), samples/
│   │   └── cgnat/     module, parsers (A10, SRX, Hillstone, F5; dynamic and fixed NAT), samples/
│   ├── templates/     base, bgp_health, ospf_mpls_health, system_health, environment_health, gpon_health, bng_health, cgnat_health, executive
│   └── web/           panel (app.py, templates/, MANUAL.md, MANUAL.en.md)
├── web/                index.php and panel_*.php (reports panel), config.example.php, nginx.conf.example
├── scripts/check_docs.py   checks that docs/COMANDOS.md and docs/COMANDOS.en.md cover the whole CLI
├── scripts/i18n_check.py   translatable texts and what is missing in each catalog
└── tests/
```

## 15. FAQ

This section gathers recurring operational questions, with the answer and the commands to check. Each question
refers to the README sections and to [docs/COMANDOS.en.md](docs/COMANDOS.en.md), where the full detail is.

- [15.1 In which file is the device access credential registered?](#151-in-which-file-is-the-device-access-credential-registered)
- [15.2 In which group and with which platform should OLTs be registered?](#152-in-which-group-and-with-which-platform-should-olts-be-registered)
- [15.3 Which role to use for each device type and what does it change?](#153-which-role-to-use-for-each-device-type-and-what-does-it-change)
- [15.4 Why does "Generate PDF" fail on Ubuntu with "cannot track application process"?](#154-why-does-generate-pdf-fail-on-ubuntu-with-cannot-track-application-process)
- [15.5 On a new installation, check_panel.sh reports errors in Chromium, the reports folder, nginx and noc-toolkit. How to fix them?](#155-on-a-new-installation-check_panelsh-reports-errors-in-chromium-the-reports-folder-nginx-and-noc-toolkit-how-to-fix-them)
- [15.6 I lost the phone with the authenticator app. How do I get back into the panel?](#156-i-lost-the-phone-with-the-authenticator-app-how-do-i-get-back-into-the-panel)
- [15.7 How do I make a full backup and restore the application on another server?](#157-how-do-i-make-a-full-backup-and-restore-the-application-on-another-server)
- [15.8 "SSH host key replaced" showed up. What should I do?](#158-ssh-host-key-replaced-showed-up-what-should-i-do)

### 15.1 In which file is the device access credential registered?

The credential has three parts, each in a different place. For security, **no password is accepted in a
YAML file**: `settings.yaml` and the inventory only keep references, and the toolkit refuses a file that contains
a password.

| Part | Where it lives | What it contains |
|---|---|---|
| Credential profile | `config/settings.yaml`, `credentials:` section | Profile name, user and the **name** of the variable that holds the password |
| Password | `.env` in the toolkit folder (`chmod 600`) or the system keyring | The password value (and the enable password, when there is one) |
| Link to the device | `inventory/devices.yaml` (`credential:` field) or the `credencial` column of `inventory-import` | Which profile each device uses |

**1. Profile in `config/settings.yaml`.** The profile name is free and is the same one entered in the inventory. The
`username_env` and `password_env` fields take the **name of an environment variable**, never the user or the password:

```yaml
credentials:
  default:                                   # default profile (used by devices that do not set credential)
    username_env: NOC_SSH_USER
    password_env: NOC_SSH_PASSWORD
  senha-nova:                                # additional profile
    username: noc-ro                         # user as text, or username_env: NOC_SENHA_NOVA_USER
    password_env: NOC_SENHA_NOVA_PASSWORD    # name of the variable that holds the password
    # enable_password_env: NOC_SENHA_NOVA_ENABLE   # only if the device requires enable
```

Without `enable_password_env` (or `enable_password`), the enable password is sent empty. For SSH key
authentication, use `key_file` instead of `password_env` (section 3, "Credentials").

**2. Password in `.env`** (in the folder where `noc-toolkit` runs, with restricted permission):

```bash
NOC_SENHA_NOVA_PASSWORD=the-password-here
```

```bash
chmod 600 .env
```

As an alternative to the file, the password can be stored encrypted in the operating system keyring (requires
`pip install 'noc-toolkit[keyring]'`):

```bash
noc-toolkit keyring-set senha-nova
```

**3. Link in the inventory.** Set the profile on each device, or on the group so it applies to all its
members. Devices without `credential` use the profile set in `defaults` (usually `default`):

```yaml
# inventory/devices.yaml
  - name: SWTD.SC-SNX-PPS.HW-6720.01
    host: 192.168.200.143
    platform: huawei_s
    credential: senha-nova
```

To link several registered devices at once, use `inventory-import` with a file containing
only the name and the profile — the device's other fields are not changed:

```text
nome;credencial
SWTD.SC-SNX-PPS.HW-6720.01;senha-nova
SWTD.SC-SNX-PPS.HW.5720.01;senha-nova
```

```bash
noc-toolkit inventory-import inventory/credenciais.txt --dry-run
noc-toolkit inventory-import inventory/credenciais.txt
```

**Check.**

```bash
noc-toolkit check-config                 # profile 'senha-nova' (N device(s)): user set, password/key set
noc-toolkit list-devices -c senha-nova   # devices that use the profile
```

`check-config` shows **ERRO** when the inventory references a profile that does not exist in `settings.yaml` (and suggests
the similar name) and **INFO** when a profile is defined but not used by any device. To run
the checks only on the devices of one profile, use the `-c` filter: `noc-toolkit system -c senha-nova`.

### 15.2 In which group and with which platform should OLTs be registered?

**Platform.** This is what defines how the toolkit talks to the OLT. The `gpon` module selects the
devices **by platform**, not by group. Use the value that matches the model:

| Vendor / model | `platform` | Note |
|---|---|---|
| Huawei MA5600T, MA5800, EA5800 (SmartAX) | `huawei_olt` | Also accepted: `huawei_ma5800` |
| ZTE ZXA10 C300, C320 | `zte_c300` | Ports in the `gpon-onu_1/2/1:1` format |
| ZTE ZXA10 C600, C650, C620 | `zte_c600` | Ports in the `gpon_onu-1/1/1:1` format |
| Nokia ISAM 7360 FX, 7342 | `nokia` | Also accepted: `isam`, `nokia_isam` |
| FiberHome AN5516 (firmware RP1000 or later) | `fiberhome_an5000` | |
| FiberHome AN6000 | `fiberhome_an6000` | |
| Datacom DM4610, DM4612, DM4615 (DmOS) | `datacom_olt` | |

Careful with generic platforms:

- **`huawei` without the series** (or `huawei_ne`/`huawei_s`) makes the toolkit treat the OLT as a VRP router/switch:
  `gpon` does not select it and the other modules try commands the SmartAX CLI does not have. Always use `huawei_olt`.
- **`datacom` without the series** identifies DmOS routers and switches; the Datacom OLT needs `datacom_olt`.
- **`zte` and `fiberhome` without the series** are accepted and assume C300 and AN5000, respectively. Set the series for
  C600/C650 and AN6000, whose commands and port formats are different.

**Group.** The group is free and does not affect selection by `gpon`; it is used to apply common values (role,
tags, credential) to several devices. The **`olt`** group is recommended, with role `olt`, which is the default
of the templates and what `inventory-import` creates automatically:

```yaml
# inventory/devices.yaml
groups:
  olt:
    role: olt
    tags: [olt]
    # credential: olt     # if the OLTs use their own password (see 15.1)

devices:
  - name: OLT-CENTRO-01
    host: 10.30.0.1
    platform: huawei_olt
    group: olt
    site: Matriz
    gpon:
      ports: ["0/1/0-15"]   # optional: without it, the PONs are discovered from the ONUs
```

With `inventory-import` (TXT or CSV), just enter `olt` in the group column:

```text
nome;ip;plataforma;grupo;site
OLT-CENTRO-01;10.30.0.1;huawei_olt;olt;Matriz
OLT-NORTE-01;10.30.0.2;zte_c600;olt;Filial Norte
```

**Check.**

```bash
noc-toolkit list-devices -r olt          # registered OLTs, with the platform of each one
noc-toolkit gpon --dry-run               # OLTs the gpon module will query and the commands of each one
```

If an OLT does not show as a target in `gpon --dry-run`, it is listed on the line "Ignorados — não atendidos por 'gpon'" (skipped — not handled by 'gpon'),
with the platform in parentheses (e.g. `OLT-X (huawei)`). The cause is almost always the platform: change it to one of the
values in the table above.

### 15.3 Which role to use for each device type and what does it change?

The `role` (the `funcao` column in `inventory-import` and in `list-devices`) is free text that classifies the
device. The standard below is recommended, used in the templates and created automatically by `inventory-import`
from the group:

| Device | `role` | Suggested group |
|---|---|---|
| Border / transit router | `borda` | `borda` |
| Core router / route reflector | `core` | `rr` |
| PE router | `pe` | `pe` |
| BNG / BRAS | `bng` | `bng` |
| Dedicated CGNAT | `cgnat` | `cgnat` |
| Aggregation switch | `agregador` | `agg` |
| Access switch | `acesso` | `acesso` |
| OLT | `olt` | `olt` |

**What the role changes.** In most modules, **nothing in what is run**: which modules run on each device and
which commands are sent are defined by the **platform** (`huawei_olt`, `huawei_s`, `juniper_mx`...), not by the
role. The role is used to:

- **filter** runs and listings: `noc-toolkit system -r acesso`, `noc-toolkit list-devices -r olt`, and the
  `role` field of the `config/schedule.yaml` tasks;
- **identify** the device in the report and in the `funcao` column of `list-devices`.

**Exception: the `bng` module.** `bng` only queries Huawei NE or Juniper MX routers marked as BNG/CGNAT, so that
core and border routers of the same platform do not receive subscriber and pool commands. The device is
considered a BNG when it meets **at least one** of the criteria:

- `role` (or one of the tags) equal to `bng`, `bras`, `cgnat`, `nat` or `cgn`;
- a `bng:` section in the device's inventory entry.

A BNG NE40 registered with another role (for example `borda`) and without any of these tags is **skipped** by `bng`.
Dedicated CGNAT (A10, Juniper SRX, Hillstone, F5) is selected by platform in the `cgnat` module; the `cgnat` role
on these devices is recommended only for filtering and identification.

**How to set or change it.** Set the role on the group so it applies to all its members:

```yaml
# inventory/devices.yaml
groups:
  acesso:
    role: acesso
    tags: [acesso]
```

or per device (`role: olt`), or in bulk with `inventory-import` using the `funcao` column:

```text
nome;ip;plataforma;funcao
BNG.SC-SNX-PPS.HW-NE40.01;172.24.250.254;huawei_ne;bng
```

**Check.**

```bash
noc-toolkit list-devices -r bng          # devices with the bng role
noc-toolkit bng --dry-run                # BNGs the module will query; the others show under "Ignorados" (skipped)
```

### 15.4 Why does "Generate PDF" fail on Ubuntu with "cannot track application process"?

**Symptom.** `scripts/check_panel.sh` (or the "Generate PDF" pop-up) shows:

```
ERRO   Chromium (/usr/bin/chromium-browser) não gerou PDF como www-data: internal error, please report:
       running "chromium" failed: cannot track application process
```

**Cause.** On Ubuntu, the `apt` package `chromium-browser` does not install the browser: `/usr/bin/chromium-browser` is a
script that only calls the Chromium **snap**. Snap confinement requires a user session and does not work for
service processes, like PHP-FPM (`www-data`) or `cron`. That is why the same command can work in the terminal and
fail in the panel.

**Solution.** Install a browser as a `.deb` package. On Ubuntu, use Google Chrome (amd64):

```bash
cd /tmp
wget https://dl.google.com/linux/direct/google-chrome-stable_current_amd64.deb
sudo apt install ./google-chrome-stable_current_amd64.deb
```

Or, all at once: `sudo scripts/install_panel.sh --chrome`. On Debian, the `chromium` package is already a `.deb`
(`sudo apt install chromium`).

Since v0.52.0, the panel and `--pdf` pick the `.deb` browser before the snap by themselves; there is no need to remove
`chromium-browser`. Since v0.60.0, this also applies to `/snap/bin/chromium` (a link to `/usr/bin/snap`) and
to a `pdf_browser` configured with the snap when a `.deb` is installed; with only the snap, the temporary file goes
to `~/snap/chromium/common`, the folder the snap can see. To pin the browser, set the path in `web/config.php`
(`'pdf_browser' => '/usr/bin/google-chrome-stable',`) and in `config/settings.yaml` (`general.pdf_browser`). To
check: `sudo scripts/check_panel.sh` should show `OK  Chromium (/usr/bin/google-chrome) gera PDF como www-data`.

### 15.5 On a new installation, check_panel.sh reports errors in Chromium, the reports folder, nginx and noc-toolkit. How to fix them?

**Symptom.** On a new server, mainly with the toolkit installed outside `/opt/noc-toolkit` (for example,
`/opt/sistemas/noc-toolkit`), `check_panel.sh` shows something like:

```
ERRO   Chromium (/usr/bin/chromium-browser) não gerou PDF como www-data: ... cannot track application process
ERRO   pasta de relatórios não existe: /opt/noc-toolkit/reports (ajuste reports_dir em web/config.php)
AVISO  nenhum site do nginx em /etc/nginx/sites-enabled aponta para /opt/sistemas/noc-toolkit/web
AVISO  noc-toolkit não encontrado em /opt/noc-toolkit/.venv/bin/noc-toolkit — o botão "Gerar relatório executivo" não aparece
```

**Causes and solutions.**

| Message | Cause | Solution |
|---|---|---|
| Chromium não gerou PDF ... `cannot track application process` (did not generate the PDF) | Chromium snap (see 15.4) | Google Chrome `.deb` (Ubuntu) or `chromium` (Debian) |
| pasta de relatórios não existe: `/opt/noc-toolkit/reports` (reports folder does not exist) | `web/config.php` copied with the path of another installation; `reports/` folder not created yet | Create `<installation>/reports` and remove the `reports_dir` line from `web/config.php` (since v0.52.0 the default is the installation folder); use the same folder in `general.output_dir` of `config/settings.yaml` |
| nenhum site do nginx aponta para `<instalação>/web` (no nginx site points to the installation) | nginx site not created or with the `root` of another installation | Generate the site from `web/nginx.conf.example` with the installation `root`, the installed PHP-FPM socket (`ls /run/php/`) and the `server_name` |
| noc-toolkit não encontrado em `/opt/noc-toolkit/.venv/...` (not found) | `toolkit_dir`/`toolkit_bin` pointing to another installation | Remove these lines from `web/config.php` (since v0.52.0 the default is the installation folder, if it has `.venv`) |

**Recommended way.** `scripts/install_panel.sh` applies all these adjustments. It is idempotent: what is already right
is skipped, and an existing nginx site is not overwritten without `--force`.

```bash
cd /opt/sistemas/noc-toolkit && git pull && bash scripts/install_deps.sh -e .
sudo scripts/install_panel.sh --dry-run -n noc.example.local    # only shows what it would do
sudo scripts/install_panel.sh -n noc.example.local              # applies and runs check_panel.sh at the end
```

It installs `nginx`, `php-fpm` and `acl` if missing; creates the reports folder with the PHP-FPM group and setgid (2750)
and allows passing through the folders above the installation; creates `web/config.php`; applies the read ACLs on
`state/events.jsonl` and `config/settings.yaml` for the executive report button; generates and enables the nginx site (`nginx -t` and
reload); and, with only the Chromium snap, installs the `.deb` browser. Before installing packages, downloading Chrome and
disabling nginx's `default` site, it asks (`-y` answers yes). It does not change `config/settings.yaml`: set
`general.output_dir` to the reports folder shown in step 2.

If `state/events.jsonl` does not exist yet (no module has run), run the script again after the first run
to apply the history ACL.

### 15.6 I lost the phone with the authenticator app. How do I get back into the panel?

**Context.** In the web panel with login, users with 2FA on sign in with the password and the 6-digit code from the
authenticator app (Google Authenticator, Authy etc.).

**Solution**, from the simplest to the most drastic:

1. **Recovery code:** on the code screen, enter one of the 8 codes shown when 2FA was enabled
   (format `abcde-fgh23`). Each one works once. After signing in, ask for a reset to enroll the new phone.
2. **Another administrator:** in **Users**, the **Reset 2FA** button of your user. On the next login, the panel shows
   a new QR code to enroll the app.
3. **On the server**, as the toolkit owner:

   ```bash
   cd /opt/noc-toolkit && .venv/bin/noc-toolkit web-user reset-2fa YOUR_USER
   ```

The reset closes the user's open sessions and is recorded in the audit log (`logs/web-audit.log`). Changed
phones with the old one at hand? Just export the accounts in the app itself (Google Authenticator and Authy have this
option) — the panel does not need to be changed.

### 15.7 How do I make a full backup and restore the application on another server?

**Backup.** In the panel, Settings → **Backup** (full access) → **Create backup now** → **Download** (asks for your password). Or on the
server: `.venv/bin/noc-toolkit backup`. The `.tar.gz` holds configuration, inventory, `.env` with the passwords, history and
panel users (with 2FA) — keep it as you would keep the passwords.

**Restore on another server:**

1. Install the same version (or a newer one) of the toolkit and run `sudo scripts/install_web.sh` (section 19 of
   [docs/COMANDOS.en.md](docs/COMANDOS.en.md)).
2. Sign in with the administrator created during installation, Settings → **Backup** → **Restore from a file**, upload the `.tar.gz`,
   type your password and `RESTAURAR`. From the CLI: `.venv/bin/noc-toolkit restore FILE.tar.gz`.
3. `sudo systemctl restart noc-toolkit-web` and sign in with the users **from the backup**.

The new server's audit log **is not replaced**: the restore only appends its own entry. The old server's audit
history stays inside the backup (`logs/web-audit.log`), for reference.

SSH host keys also go in the backup: on restore, the keys of devices the new server does not know yet go into its
known_hosts, and then all of them are checked (FAQ 15.8).

### 15.8 "SSH host key replaced" showed up. What should I do?

**Context.** The device presented an SSH key different from the one saved in known_hosts — detected in the check
(import, restore, the **Check** button or `noc-toolkit hostkeys`) or in a run. The toolkit **does not connect**
to that device until someone decides: it may be a replaced device or controller board, a factory reset,
a software upgrade that regenerated the key — or someone in the middle.

**Solution:**

1. In Devices → **Host Keys**, write down the **new** fingerprint (SHA256 and MD5).
2. Check it on the device itself, through a trusted path (console, another hop): Huawei
   `display ssh server-info` / `display rsa local-key-pair public`, Cisco `show crypto key mypubkey rsa`, Juniper
   `show system ssh host-keys`. Also confirm whether there was a planned change (RMA, upgrade).
3. Checked? **Replace in known_hosts** (asks for your password) or, on the server,
   `.venv/bin/noc-toolkit hostkeys accept -d NAME --fingerprint SHA256:...`. The toolkit fetches the key again and only
   replaces it if it is the same; the replacement goes to the **Audit** log.
4. It does not match? **Do not replace it**: treat it as a security incident (route, ARP/ND, who answers on the IP).

## Translations

The source text is Portuguese (Brazil). Each language is a JSON catalog in `noc_toolkit/i18n/<code>.json` that maps the
Portuguese text to the translation; the operation manual has one file per language (`noc_toolkit/web/MANUAL.<code>.md`).
The catalog covers the web panel, the reports, the command line, the PHP panel and the help of the `settings.yaml` options. The
command reference has its English version in `docs/COMANDOS.en.md` (a new language can get `docs/COMANDOS.<code>.md`).
Run log messages live in the catalog's `"_log"` section (the file stays in Portuguese; the panel shows them translated),
and `scripts/i18n_untranslated.py` points out Portuguese text in the code outside `_()` (see `docs/COMANDOS.en.md`, section 24).
To add a language (e.g. Spanish):

```bash
python3 scripts/i18n_check.py --template es      # creates noc_toolkit/i18n/es.json with all texts (empty values)
# fill in the values and "_meta": {"name": "Español"}
cp noc_toolkit/web/MANUAL.en.md noc_toolkit/web/MANUAL.es.md   # translate (keep the "N. Title" numbering)
python3 scripts/i18n_check.py                    # summary: translated, missing and placeholder mismatches
python3 scripts/i18n_check.py --missing es       # lists what is still missing
```

The language's date formats go in `"_meta": {"formats": {...}}` (keys `date`, `datetime`, `datetime_s`,
`date_short`, `datetime_short`, `datetime_short_s`, in `strftime` format); missing ones fall back to the Brazilian format.

The new language shows up by itself in the login screen links, in My account, in schedules and in `general.language`. Placeholders
(`{name}`, `{n}`...) and HTML tags inside the texts must be kept. The test suite fails if a catalog has a text with
different placeholders, and the English catalog must be complete.
