# Command reference — NOC Automation Toolkit

> Português: [COMANDOS.md](COMANDOS.md)

All commands run from the project folder, with the virtual environment active:

```bash
cd noc-toolkit
source .venv/bin/activate        # Windows: .\.venv\Scripts\Activate.ps1
```

`python -m noc_toolkit` is the same as `noc-toolkit`. Help for any command: `noc-toolkit <command> --help`.

## Contents

1. [General structure](#1-general-structure)
2. [Global options](#2-global-options)
3. [Device selection filters](#3-device-selection-filters)
4. [`bgp` — BGP Health Check](#4-bgp--bgp-health-check)
5. [`bgp-discover` — peer discovery](#5-bgp-discover--peer-discovery)
6. [`ospf-mpls` — IGP & MPLS Health Check](#6-ospf-mpls--igp--mpls-health-check)
7. [`ospf-mpls-discover` — IGP, MPLS and service discovery](#7-ospf-mpls-discover--igp-mpls-and-service-discovery)
8. [`system` — System Health Check](#8-system--system-health-check)
9. [`environment` — Environment Health Check](#9-environment--environment-health-check)
10. [`gpon` — GPON Health Check](#10-gpon--gpon-health-check)
11. [`bng` — BNG Health Check (with and without CGNAT)](#11-bng--bng-health-check-with-and-without-cgnat)
12. [`cgnat` — CGNAT Health Check (A10, Juniper SRX, Hillstone, F5)](#12-cgnat--cgnat-health-check-a10-juniper-srx-hillstone-f5)
13. [`executive-report` — executive drop report](#13-executive-report--executive-drop-report)
14. [`inventory-import` — build the inventory from a TXT](#14-inventory-import--build-the-inventory-from-a-txt) (includes `tag-rename`)
15. [`cleanup` — delete old reports](#15-cleanup--delete-old-reports)
16. [`check-config` — validate the configuration](#16-check-config--validate-the-configuration) (includes `identity`)
17. [`keyring-set` — store a password in the keyring](#17-keyring-set--store-a-password-in-the-keyring)
18. [`list-modules` and `list-devices` — list modules and devices](#18-list-modules-and-list-devices--list-modules-and-devices)
19. [`web` and `web-user` — web panel with login](#19-web-and-web-user--web-panel-with-login)
20. [Environment variables](#20-environment-variables)
21. [Exit codes](#21-exit-codes)
22. [Generated files](#22-generated-files)
23. [Everyday recipes](#23-everyday-recipes) (includes `schedule` — tag-based scheduling)
24. [Maintaining this documentation](#24-maintaining-this-documentation)

---

## 1. General structure

```
noc-toolkit [global options] <command> [command options] [filters]
```

"Read-only" is enforced in the code: before sending, each command must be `show`/`display`/`dir` or
`compare configuration`, with at most two filter pipes (`include`, `exclude`, `section`, `no-more`, `display
xml/json/set`...). A command with `;` or any control character (`\r`, line break, tab, Ctrl-C) is blocked
and never reaches the device. `compare configuration` is the only exception and is valid only on Huawei VRP. The commands
that prepare the session (turning paging off, `enable`, A10 partition) also come from a closed list per platform.

| Command | What it does | Connects to devices? | Changes files? |
|---|---|---|---|
| `bgp` | Checks the health of BGP sessions and generates an HTML report | Yes (read-only) | Reports and history (`state/`) |
| `bgp-discover` | Discovers BGP peers and writes them to `expected_peers` in the inventory | Yes (read-only) | **Yes**: `devices.yaml` |
| `ospf-mpls` | Checks OSPF/OSPFv3/IS-IS, LDP (sessions and adjacencies), RSVP-TE, SR-MPLS, SR-TE, VPLS, VPWS and EVPN | Yes (read-only) | Reports and history (`state/`) |
| `inventory-import` | Builds or updates the inventory from a TXT (name, IP, platform, group, site, SSH port) | No | **Yes**: `devices.yaml` |
| `ospf-mpls-discover` | Discovers IGP neighbors, LDP peers, LSPs, SIDs, SR-TE policies and L2VPN/EVPN services and writes them as expected in the inventory | Yes (read-only) | **Yes**: `devices.yaml` |
| `system` | Checks CPU, memory, disk, logs and active alarms of the devices | Yes (read-only) | Reports and `state/events.jsonl` (includes metrics for the trend) |
| `environment` | Checks power supplies, fans, temperature per sensor, optical modules and interface errors/CRC | Yes (read-only) | Reports and `state/` (counters per interface, Rx per optic) |
| `gpon` | Checks offline ONUs and poor signal per PON on OLTs (Huawei, ZTE, Nokia, FiberHome, Datacom) | Yes (read-only) | Reports and `state/` (PONs, median Rx per PON) |
| `bng` | Checks Huawei and Juniper MX BNGs: subscribers, IP pools, RADIUS, licenses and CGNAT (optional) | Yes (read-only) | Reports and `state/` (subscribers and NAT sessions per run) |
| `executive-report` | Executive drop report per period, from the event log | No | Only the report |
| `check-config` | Validates settings, inventory, credentials, tags and known_hosts | No | No (only `--write-missing`) |
| `identity` | Shows or writes the provider, department and logo at the top of reports and the panel | No | **Yes**: `settings.yaml` (with backup), only with `-o`/`-d`/`--logo` |
| `keyring-set` | Stores a profile's password in the system keyring | No | No (writes to the OS keyring) |
| `list-modules` | Lists the available check modules | No | No |
| `list-devices` | Lists the inventory devices with tags and credential (accepts the filters) | No | No |
| `tag-rename` | Replaces a tag with another across the inventory (fixes similar spellings) | No | **Yes**: `devices.yaml` (with backup) |
| `tag-remove` | Removes a tag from the whole inventory | No | **Yes**: `devices.yaml` (with backup) |
| `tag-fix` | Splits tags merged in `devices.yaml` (`[a+b]`, `a, b`, `[a b]` → `[a, b]`) | No | **Yes**: `devices.yaml` (with backup) |
| `web` | Web panel with login (read-only and full access): reports, inventory, credentials, tags, identification, runs and schedules | Only through the runs it starts | **Yes** (admin): inventory, `settings.yaml`, `.env`, `schedule.yaml` and crontab — with backup and audit |
| `web-user` | Web panel users: `add`, `passwd`, `role`, `2fa-on`, `2fa-off`, `reset-2fa`, `del`, `list` | No | `state/web_users.json` (600) |
| `schedule` | Tag-based scheduling (`config/schedule.yaml`): `list`, `run`, `crontab` | `run`: yes (read-only) | Reports, like the modules |

Global options can come **before or after** the command. The three forms below are equivalent:

```bash
noc-toolkit -v --inventory inventory/lab.yaml bgp -r borda
noc-toolkit bgp -r borda -v --inventory inventory/lab.yaml
noc-toolkit -v bgp -r borda --inventory inventory/lab.yaml
```

If the same option appears in both places, **the one after the command wins**.

### Saved configuration on Huawei (all modules)

In every module that runs on a Huawei VRP (NE, S series, CloudEngine), collection ends with `compare configuration`,
which compares the running configuration with the startup file — read-only, it saves nothing. SmartAX OLTs
are left out (they don't have the command).

| Result | In the report |
|---|---|
| Same as the startup file | OK — "Saved configuration" section with the total checked |
| **Different** (or no startup file) | **CRITICAL** "Configuration not saved: running ≠ startup", with the number of different sections, in the issues table and in the "Saved configuration" section — a reboot loses the changes |
| Command denied/not recognized | INFO "Could not check" (e.g. user without the level for the command) |

On every `system` run, if there are Huawei devices with the configuration not saved, an HTML with only them is also generated:
`config-nao-salva_health_YYYYMMDD_HHMMSS.html` (in the same reports folder; it shows in the panel as
"Configuration not saved (Huawei)" and is included in `cleanup`). With no device in that situation, the file is not generated.

Turn it off with `general.check_saved_config: false` in `settings.yaml`. `--dry-run` shows the command on Huawei devices. The raw
output (which contains configuration lines) is not attached to the report or to `--include-raw`; only the result.

---

## 2. Global options

Accepted by any command, before or after it (except `--version`, which comes before).

| Option | Description | Default |
|---|---|---|
| `--settings FILE` | Settings file | `config/settings.yaml` (or `$NOC_TOOLKIT_SETTINGS`) |
| `--inventory FILE` | Inventory file | `inventory/devices.yaml` (or `$NOC_TOOLKIT_INVENTORY`) |
| `-v`, `--verbose` | Shows detailed logs on the console, including the SSH dialog with each device (what was sent and read, authentication methods; passwords masked). Use with `-d NAME` to troubleshoot a device (the log file is always written) | off |
| `--lang LANGUAGE` | Language of the reports (HTML, PDF, summary JSON), of the command-line output and of the messages of this run: `pt_BR` or `en`. In schedules, the task's `lang:` field does the same | `general.language` |
| `--version` | Shows the version and exits | — |
| `-h`, `--help` | Help | — |

Examples:

```bash
noc-toolkit --version
noc-toolkit bgp -d BORDA-HW-01 -v                          # troubleshoot one device
noc-toolkit bgp --inventory inventory/lab.yaml             # another inventory (e.g. lab)
noc-toolkit bgp --settings config/settings-noturno.yaml    # another set of thresholds
noc-toolkit check-config --inventory inventory/lab.yaml    # validate the lab inventory
noc-toolkit bgp --demo --lang en                           # report in English
```

---

## 3. Device selection filters

They apply to all commands that access devices (`bgp`, `bgp-discover`, `ospf-mpls`, `ospf-mpls-discover`, `system`, `environment` and `gpon`).

| Option | Inventory field | Rule |
|---|---|---|
| `-d`, `--device NAME` | `name` | exact name (case-insensitive) |
| `-s`, `--site SITE` | `site` | exact value (case-insensitive) |
| `-r`, `--role ROLE` | `role` | exact value (case-insensitive) |
| `-t`, `--tag TAG` | `tags` (from the device, the group and `defaults`, added up) | the device has **at least one** of the tags given |
| `-c`, `--credential PROFILE` | `credential` | exact credential profile — the devices that use that password |
| `-p`, `--platform PLAT` | `platform` (+ `series`) | `huawei`, `juniper`, `cisco_ios`, `cisco_xe`, `cisco_xr`, `cisco_nxos`, `datacom`, `extreme_exos`, `zte`, `nokia`, `fiberhome` or platform+series: `huawei_ne`, `huawei_s`, `huawei_olt`, `huawei_ma5800`, `juniper_mx`, `juniper_qfx`, `juniper_ex`, `zte_c300`, `zte_c600`, `fiberhome_an5000`, `fiberhome_an6000`, `datacom_olt` |

How they combine:

- **The same filter repeated** works as **OR**: `-d A -d B` picks A **or** B.
- **Different filters** add up as **AND**: `-r borda -s Matriz` picks edge routers **at** Matriz.
- **No filter:** `bgp` runs on the whole inventory. `bgp-discover` requires `--all` for that.

```bash
-d BORDA-HW-01                       # one device
-d BORDA-HW-01 -d BORDA-JN-01        # two devices
-s Matriz                            # everything at site Matriz
-s Matriz -s "Filial Norte"          # two sites (quote names with spaces)
-r borda                             # everything with role: borda
-r borda -r pe                       # edges and PEs
-t transito                          # everything with the transito tag
-t transito -t ix                    # tag transito OR ix
-t regiao-sul                        # tag imported by inventory-import (tags column)
-c legado                            # only those using the "legado" credential profile
-t regiao-sul -c legado              # in the south region AND with the legacy password
-p huawei                            # Huawei only
-p cisco_xe -p cisco_xr              # IOS-XE and IOS-XR
-p datacom -p extreme_exos           # Datacom DmOS and Extreme EXOS
-p huawei_s                          # Huawei S series switches only
-p juniper_mx -p juniper_qfx         # MX routers and QFX switches
-p huawei_olt -p zte -p nokia        # Huawei, ZTE and Nokia OLTs
-p huawei                            # all Huawei (NE, S and no series)
-r borda -p juniper                  # Juniper edges
-t transito -s Matriz -p huawei      # transit, at Matriz, Huawei
```

> To check the selection before running: `noc-toolkit bgp <filters> --dry-run`.
>
> Devices on a platform the module does not support are **skipped with a warning** (e.g. `datacom` and `extreme_exos` in `bgp`; `zte`, `nokia`, `fiberhome` and `huawei_olt` OLTs in every module except `gpon`).

---

## 4. `bgp` — BGP Health Check

Connects over SSH (`show`/`display` only), collects the BGP sessions, applies the rules and generates an HTML report.

```
noc-toolkit bgp [filters] [-w N] [-o DIR] [--json] [--include-raw] [--open] [--dry-run] [--demo] [-q]
```

| Option | Description | Default |
|---|---|---|
| *filters* | See [section 3](#3-device-selection-filters) | the whole inventory |
| `-w`, `--workers N` | Simultaneous SSH connections | `general.workers` (10) |
| `-o`, `--output-dir DIR` | Reports folder | `general.output_dir` (`reports`) |
| `--json` | Also exports JSON (basis for history and the executive report) | off |
| `--pdf` | Also generates the PDF (A4 landscape, light theme, devices expanded) with headless Chromium/Chrome — see [`executive-report`](#13-executive-report--executive-drop-report) | off |
| `--pdf-only-problems` | PDF with only the WARNING/CRITICAL devices in the details (summary and issues complete; implies `--pdf`) — for attaching to tickets | off |
| `--pdf-title` | Title at the top of the PDF, e.g. `"Ticket 12345 - Carrier X"` — up to 50 characters, without `< > : " / \ \| ? *` (implies `--pdf`) | — |
| `--include-raw` | Includes in the HTML (and JSON) the raw output of each command, in collapsible sections | off |
| `--open` | Opens the report in the browser at the end | off |
| `--dry-run` | Lists the devices, credential and commands that would be used, **without connecting** | off |
| `--demo` | Uses built-in sample data (5 devices, 1 unreachable); uses neither SSH nor the inventory | off |
| `-q`, `--quiet` | Does not show progress per device | off |
| `--no-history` | Neither compares nor writes the history between runs (see [History](#history-between-runs)) | history on |

Commands run on the devices:

| Platform | Commands |
|---|---|
| `huawei` | `display bgp peer` · `display bgp ipv6 peer` · `display bgp vpnv4 all peer` · `display bgp vpnv6 all peer` |
| `juniper` | `show bgp summary \| display xml` |
| `cisco_ios` / `cisco_xe` | `show bgp all summary` |
| `cisco_xr` | `show bgp all all summary` |
| `cisco_nxos` | `show bgp all summary vrf all` |

> `datacom` and `extreme_exos` are not supported by `bgp` (skipped with a warning).

> To change the commands: `modules.bgp.commands.<platform>` in `settings.yaml`, or `bgp.commands` on a device in the inventory.

### Variations

```bash
# General run
noc-toolkit bgp                                   # whole inventory
noc-toolkit bgp --open                            # and open it in the browser
noc-toolkit bgp -q --open                         # no progress, only the result

# By selection
noc-toolkit bgp -d BORDA-HW-01                    # one device
noc-toolkit bgp -r borda                          # all edges
noc-toolkit bgp -t transito -t ix                 # devices with transit or IX sessions
noc-toolkit bgp -s Matriz -p huawei               # Huawei at Matriz

# Outputs
noc-toolkit bgp --json                            # HTML + JSON
noc-toolkit bgp -o /srv/relatorios/bgp            # another folder
noc-toolkit bgp -d PE-CSC-01 --include-raw        # attach the raw outputs (incident analysis)
noc-toolkit bgp --json --include-raw              # JSON with raw outputs (evidence)

# Performance
noc-toolkit bgp -w 30                             # more parallel connections (large inventory)
noc-toolkit bgp -w 1 -d BORDA-JN-01               # sequential (sensitive device/high CPU)

# Without touching the network
noc-toolkit bgp --dry-run                         # targets and commands
noc-toolkit bgp -r borda --dry-run                # check a filter
noc-toolkit bgp --demo --open                     # sample report
noc-toolkit bgp --demo -p juniper                 # filtered demo

# History
noc-toolkit bgp --no-history -d BORDA-HW-01       # one-off test without touching the history

# Troubleshooting
noc-toolkit bgp -d BORDA-HW-01 -v                 # detailed logs on the console
```

### Evaluation rules

| Situation | Severity |
|---|---|
| Session outside Established (Idle, Active, Connect, OpenSent...) | CRITICAL |
| Session torn down by maximum-prefix (`PfxCt`) | CRITICAL |
| Peer from `expected_peers` (status enabled) missing on the device | CRITICAL |
| Device unreachable, authentication failure, unknown host key | CRITICAL |
| Uptime below `flap_threshold_minutes` (possible flap) | WARNING |
| Established with 0 prefixes (no `min_prefixes` set) | WARNING |
| Prefixes outside `min_prefixes` / `max_prefixes` | WARNING |
| OutQ above `max_out_queue` | WARNING |
| Remote AS different from the inventory's `remote_as` | WARNING |
| Administrative shutdown; command/AF not supported | INFO |
| Peer in `ignore_peers` | not evaluated (IGNORED) |
| Peer with `status: disabled` | no alarm (DISABLED) |
| Peer without a description (neither in the configuration nor in `expected_peers`), IPv4 and IPv6 — Huawei, Juniper, Cisco IOS/XE | INFO, one per device with the list (`check_descriptions`) |

With peers lacking a description, it writes `bgp_health_<date>.descricoes.txt` next to the report: per device, `bgp <AS>` (Huawei, with `ipv4-family`/`ipv6-family vpn-instance` in VRFs), `router bgp <AS>` (Cisco IOS/XE, with `address-family ... vrf`) or `set protocols bgp group <GROUP> ...` (Juniper), one `peer/neighbor <IP> description <DESCRICAO>` per peer and the save command. A draft: the toolkit applies nothing. `description_commands: false` turns it off.

### HTML report

- Overall status, indicator cards and the issues table (critical → warning)
- Details per device: peer, description, AS, AF, VRF, state, uptime, received/accepted prefixes, OutQ, flaps and notes
- Free search (peer, AS, description, VRF, device), an "only sessions with problems" option and expand/collapse buttons
- Automatic light/dark theme and a print version (Ctrl+P → PDF)
- **Negotiated SSH algorithms** (all modules): key exchange, host key, cipher, MAC and SSH version of each device. Those still depending on **SHA-1** (`*-sha1`, `ssh-rsa`, `ssh-dss`, `hmac-sha1`) come first, with the **SHA-1** badge — they are the ones that stop connecting when the SSH client is upgraded. Also in the JSON (`ssh` and `ssh_legacy` of each device)

---

## 5. `bgp-discover` — peer discovery

Collects IPv4, IPv6, VPNv4 and VPNv6 peers (including VPN-instance/VRF ones) and writes them to `bgp.expected_peers` in `devices.yaml`.

```
noc-toolkit bgp-discover [filters | --all] [--days N] [--dry-run] [--no-backup] [--demo] [-w N] [-q]
```

| Option | Description | Default |
|---|---|---|
| *filters* | See [section 3](#3-device-selection-filters). **Required** (or `--all`) | — |
| `--all` | Allows running on the whole inventory without filters | off |
| `--days N` | Days without a connection to mark it `disabled` | `modules.bgp.discover_disable_after_days` (30) |
| `--dry-run` | Collects and shows what would change, **without writing** | off |
| `--no-backup` | Does not create `devices.yaml.bak-YYYYMMDD_HHMMSS` | backup on |
| `--demo` | Uses sample data and only prints the generated YAML (never writes) | off |
| `-w`, `--workers N` | Simultaneous SSH connections | `general.workers` (10) |
| `-q`, `--quiet` | Does not show progress per device | off |

### Status rule

| Peer situation | `status` |
|---|---|
| Established in any AF | `enabled` |
| Down for **N days or less** | `enabled` |
| Down for **more** than N days | `disabled` |
| Down for an unknown time (e.g. Cisco `never`) | `enabled` (the N days cannot be proven) |
| Entry with `pin_status: true` | current status **kept** |

### Written format

```yaml
    bgp:
      expected_peers:
        - address: 10.255.0.2            # IPv6 is written normalized (lowercase, compressed)
          remote_as: 65000
          description: RR-01             # when the device reports it (Juniper)
          afi: [ipv4, vpnv4, vpnv6]      # families in which the peer exists
          status: enabled
          discovery: Established (2026-12-06)
        - address: 2001:db8:cafe::2
          vrf: CLIENTE-CORP              # only for VPN-instance/VRF peers
          remote_as: 64512
          afi: [ipv6]
          status: disabled
          discovery: Idle há 45d 20h20m (2026-12-06)
```

### What happens in each case

| Case | Result | Symbol in the output |
|---|---|---|
| New peer | Added to the end of the list | `+` |
| Existing peer (same address + VRF) | Updates `remote_as`, `afi`, `status`, `discovery`; keeps the manual fields | — |
| Status changed | Updated | `~` |
| `pin_status: true` | Status is not changed | `=` |
| In the inventory but not found on the device | Kept (remove it by hand if it was decommissioned) | `?` |
| Device unreachable | Not changed | `FALHA` |

### Variations

```bash
# Preview (recommended before the first write)
noc-toolkit bgp-discover -d BORDA-HW-01 --dry-run
noc-toolkit bgp-discover -r borda --dry-run

# Write
noc-toolkit bgp-discover -d BORDA-HW-01                 # one device
noc-toolkit bgp-discover -d BORDA-HW-01 -d BORDA-JN-01  # two devices
noc-toolkit bgp-discover -r borda                       # by role
noc-toolkit bgp-discover -t borda                       # by tag
noc-toolkit bgp-discover -s Matriz -p huawei            # Huawei at Matriz
noc-toolkit bgp-discover --all                          # whole inventory

# Days limit
noc-toolkit bgp-discover -r borda --days 45             # disabled only after 45 days
noc-toolkit bgp-discover -r pe --days 7                 # more aggressive for PEs

# Backup / sample
noc-toolkit bgp-discover -d BORDA-HW-01 --no-backup     # no backup (use with git)
noc-toolkit bgp-discover --demo                         # sample YAML, nothing is written
noc-toolkit bgp-discover --demo -d BORDA-JN-01          # demo for one device

# Another inventory
noc-toolkit bgp-discover --all --inventory inventory/lab.yaml
```

To undo a write, restore the backup:

```bash
ls inventory/devices.yaml.bak-*
cp inventory/devices.yaml.bak-20261206_214330 inventory/devices.yaml
```

### Limits

- **Juniper:** a down peer reports neither the family nor the VRF in `show bgp summary`. It is written without `afi` and as the global table.
- **Huawei and Cisco:** the summary does not include the peer description; fill in `description` by hand. It is preserved on the next runs.

---

## 6. `ospf-mpls` — IGP & MPLS Health Check

A single command checks 10 **features**:

| Feature | What it checks |
|---|---|
| `ospf` | OSPFv2 adjacencies: state, uptime, interface, area, role (DR/BDR) |
| `ospfv3` | OSPFv3 adjacencies |
| `isis` | IS-IS adjacencies: state, level, interface, time since the last change |
| `ldp` | LDP **sessions** and LDP **adjacencies** per interface, with IGP↔LDP synchronization |
| `rsvp` | Head-end RSVP-TE LSPs/tunnels: state and use of the protection path |
| `sr` | SR-MPLS: prefix-SIDs present in the label table |
| `srte` | SR-TE: policies (color + endpoint) and the active candidate path |
| `vpls` | VPLS services (VSI/VFI/bridge-domain/instance) and their PWs |
| `vpws` | Point-to-point PWs (l2vc, l2circuit, xconnect, l2transport) |
| `evpn` | EVPN: BGP sessions of the L2VPN-EVPN family and EVPN instances (interfaces and ESI) |

In all of them the toolkit looks for **drops and flaps**: object down, uptime below the threshold, transition counter (when the device reports one) and the [history between runs](#history-between-runs).

```
noc-toolkit ospf-mpls [filters] [-F FEATURE ...] [-w N] [-o DIR] [--json] [--include-raw] [--open]
                      [--dry-run] [--demo] [--no-history] [-q]
```

| Option | Description | Default |
|---|---|---|
| *filters* | See [section 3](#3-device-selection-filters) | the whole inventory |
| `-F`, `--feature FEATURE` | Checks **only** these features (repeatable): `ospf`, `ospfv3`, `isis`, `ldp`, `rsvp`, `sr`, `srte`, `vpls`, `vpws`, `evpn` | those of the platform/series |
| `-w`, `--workers N` | Simultaneous SSH connections | `general.workers` (10) |
| `-o`, `--output-dir DIR` | Reports folder | `general.output_dir` (`reports`) |
| `--json` | Also exports JSON | off |
| `--pdf` | Also generates the PDF (A4 landscape, light theme, devices expanded) with headless Chromium/Chrome — see [`executive-report`](#13-executive-report--executive-drop-report) | off |
| `--pdf-only-problems` | PDF with only the WARNING/CRITICAL devices in the details (summary and issues complete; implies `--pdf`) — for attaching to tickets | off |
| `--pdf-title` | Title at the top of the PDF, e.g. `"Ticket 12345 - Carrier X"` — up to 50 characters, without `< > : " / \ \| ? *` (implies `--pdf`) | — |
| `--include-raw` | Includes the raw outputs in the report | off |
| `--open` | Opens the report in the browser | off |
| `--dry-run` | Lists targets and commands without connecting | off |
| `--demo` | Sample data: 8 devices (Huawei NE and S, Juniper MX and QFX, Cisco XE and XR, Datacom, Extreme) | off |
| `--no-history` | Neither compares nor writes the history | history on |
| `-q`, `--quiet` | No progress on the terminal | off |

### Features per platform and series (default)

| Platform / series | ospf | ospfv3 | isis | ldp | rsvp | sr | srte | vpls | vpws | evpn |
|---|---|---|---|---|---|---|---|---|---|---|
| `huawei_ne` (NetEngine) / `huawei` | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| `huawei_s` (S series / CloudEngine S) | ✅ | ✅ | ✅ | ✅ | ✅ | — | — | ✅ | ✅ | — |
| `juniper_mx` / `juniper` | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| `juniper_qfx` | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | — | — | ✅ | ✅ |
| `juniper_ex` | ✅ | ✅ | ✅ | — | — | — | — | — | — | — |
| `cisco_xe` / `cisco_xr` | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| `cisco_ios` | ✅ | ✅ | ✅ | ✅ | ✅ | — | — | ✅ | ✅ | — |
| `cisco_nxos` | ✅ | ✅ | ✅ | ✅ | — | — | — | — | — | — |
| `extreme_exos` | ✅ | ✅ | ✅ | ✅ | ✅ | — | — | ✅ | ✅ | — |
| `datacom` | ✅ | — | — | ✅ | — | — | — | ✅ ⚠ | ✅ ⚠ | — |

⚠ = command/format not yet validated on a real device. — = off by default: the feature does not exist on that line or the command was not confirmed. It can be turned on (below).

A feature not configured on the device (e.g. no IS-IS) shows as INFO "command returned no data" and raises no alarm.

**Changing the features**, from the most specific to the most general:

```yaml
# inventory, per device
  - name: SW-HW-S-01
    platform: huawei_s
    features: [ospf, ldp, vpls]

# settings.yaml, per platform or platform_series
modules:
  ospf-mpls:
    features:
      huawei_s: [ospf, ldp, vpls, vpws]
      datacom: [ospf, ospfv3, ldp, vpls, vpws]
```

On the command line, `-F` **restricts** the features of the run (e.g. `-F vpls -F vpws`).

### Commands run

| Platform | ospf | ospfv3 | isis | ldp (sessions / adjacencies) |
|---|---|---|---|---|
| `huawei` | `display ospf peer` | `display ospfv3 peer` | `display isis peer` | `display mpls ldp session` / `display mpls ldp adjacency` |
| `juniper` | `show ospf neighbor extensive \| display xml` | `show ospf3 neighbor extensive \| display xml` | `show isis adjacency extensive \| display xml` | `show ldp session extensive \| display xml` / `show ldp neighbor \| display xml` |
| `cisco_ios` / `cisco_xe` | `show ip ospf neighbor detail` | `show ipv6 ospf neighbor detail` | `show clns neighbors detail` | `show mpls ldp neighbor` (adjacencies from the discovery sources) |
| `cisco_xr` | `show ospf neighbor detail` | `show ospfv3 neighbor detail` | `show isis adjacency` | `show mpls ldp neighbor` |
| `cisco_nxos` | `show ip ospf neighbors detail` | `show ospfv3 neighbors detail` | `show isis adjacency` | `show mpls ldp neighbor` |
| `datacom` | `show ip ospf neighbor \| nomore` | `show ipv6 ospf neighbor \| nomore` ⚠ | `show isis neighbors \| nomore` ⚠ | `show mpls ldp neighbor \| nomore` |
| `extreme_exos` | `show ospf neighbor detail` | `show ospfv3 neighbor detail` | `show isis adjacency` ⚠ | `show mpls ldp peer` (no adjacency per interface) |

| Platform | rsvp | sr | vpls | vpws |
|---|---|---|---|---|
| `huawei` | `display mpls te tunnel-interface` | `display segment-routing prefix mpls forwarding` | `display vsi verbose` | `display mpls l2vc` |
| `juniper` | `show mpls lsp ingress \| display xml` | `show route table inet.3` (L-ISIS/L-OSPF routes) | `show vpls connections \| display xml` | `show l2circuit connections \| display xml` |
| `cisco_ios` / `cisco_xe` | `show mpls traffic-eng tunnels brief` | `show mpls forwarding-table` (labels in the SRGB) | `show l2vpn vfi` | `show mpls l2transport vc detail` |
| `cisco_xr` | `show mpls traffic-eng tunnels brief` | `show isis segment-routing label table` | `show l2vpn bridge-domain` | `show l2vpn xconnect` |
| `cisco_nxos` | `show mpls traffic-eng tunnels brief` | — | — | — |
| `datacom` | `show mpls traffic-eng tunnels \| nomore` ⚠ | — | `show mpls l2vpn vpls-group \| nomore` ⚠ | `show mpls l2vpn vpws-group \| nomore` ⚠ |
| `extreme_exos` | `show mpls rsvp-te lsp` ⚠ | — | `show l2vpn vpls` | `show l2vpn vpws` |

| Platform | srte | evpn |
|---|---|---|
| `huawei` | `display sr-te policy` | `display bgp evpn peer` |
| `juniper` | `show spring-traffic-engineering lsp` | `show evpn instance extensive` |
| `cisco_ios` / `cisco_xe` | `show segment-routing traffic-eng policy all` | `show bgp l2vpn evpn summary` |
| `cisco_xr` | `show segment-routing traffic-eng policy` | `show bgp l2vpn evpn summary` |

On Junos, EVPN is checked through the **instances** (state and interfaces); on the others, through the **EVPN BGP sessions**.

Huawei NE and S series use the same commands (VRP). Juniper MX, QFX and EX do too (Junos). The series only changes the default features.

**Changing commands** (types: `ospf`, `ospfv3`, `isis`, `ldp`, `ldp_adj`, `te`, `sr`, `srte`, `vpls`, `vpws`, `evpn`):

```yaml
# settings.yaml, per platform
modules:
  ospf-mpls:
    commands:
      datacom:
        vpws: ["show mpls l2vpn vpws-group brief | nomore"]

# inventory, per device
  - name: AGG-DM-01
    commands:
      vpls: ["show mpls l2vpn vpls-group detail | nomore"]
```

**Protection against a false OK:** if an output has data (IP addresses) and the parser recognizes nothing, the device gets a WARNING "unrecognized output". An unexpected layout never passes as "all good".

### Variations

```bash
noc-toolkit ospf-mpls                                # whole inventory, default features
noc-toolkit ospf-mpls -r core --open                 # core
noc-toolkit ospf-mpls -F ospf -F isis -F ldp         # IGP and LDP only
noc-toolkit ospf-mpls -F vpls -F vpws -r pe          # L2VPN only on the PEs
noc-toolkit ospf-mpls -F rsvp -F sr -F srte          # traffic engineering only (RSVP-TE, SR, SR-TE)
noc-toolkit ospf-mpls -F evpn -p juniper_qfx         # EVPN on the QFX
noc-toolkit ospf-mpls -p huawei_s                    # Huawei S series switches
noc-toolkit ospf-mpls -p juniper_qfx -F isis         # IS-IS on the QFX
noc-toolkit ospf-mpls -p datacom --include-raw       # Datacom with raw outputs (validation)
noc-toolkit ospf-mpls -d CORE-HW-01 --json           # one device, with JSON
noc-toolkit ospf-mpls --no-history -d PE-XR-01       # one-off test without touching the history
noc-toolkit ospf-mpls --dry-run -p huawei_ne         # targets and commands, without connecting
noc-toolkit ospf-mpls --demo --open                  # sample with 8 devices
```

### Evaluation rules

**IGP (OSPF, OSPFv3, IS-IS)**

| Situation | Severity |
|---|---|
| OSPF in Init/ExStart/Exchange/Loading/Down/Attempt; IS-IS in Init/Initializing/Down (with a hint of the cause) | CRITICAL |
| Neighbor from `expected_neighbors` missing; fewer adjacencies than `min_neighbors` | CRITICAL |
| Adjacency newer than `flap_threshold_minutes` (possible flap/drop) | WARNING |
| Neighbor on an interface different from the expected `interface` | WARNING |
| No OSPF neighbor (with the `ospf` feature on) | WARNING |
| 2-Way (normal between DROthers); becomes CRITICAL with `two_way_is_ok: false` | INFO |

**LDP**

| Situation | Severity |
|---|---|
| Session outside Operational; peer from `ldp.expected_peers` missing; `ldp.required` without a session | CRITICAL |
| Session newer than `flap_threshold_minutes` | WARNING |
| **OSPF Full without an LDP session with the same router-id** | WARNING |
| **IGP adjacency (OSPF or IS-IS) on a link without an LDP adjacency** | WARNING |

Synchronization is only evaluated when the device has LDP (at least one session, or `ldp.required: true`). Exceptions go in `ldp.sync_exclude` (router-ids) and `ldp.sync_exclude_interfaces`. The per-interface check uses the LDP adjacency of each link: `display mpls ldp adjacency` (Huawei), `show ldp neighbor` (Junos) or the discovery sources of `show mpls ldp neighbor` (Cisco and Datacom). Interface names are normalized across commands (e.g. `GE0/3/1` = `GigabitEthernet0/3/1`, `Te0/0/0/0` = `TenGigE0/0/0/0`). On Huawei with the format without an interface (`SN SourceAddr PeerID VrfID AdjAge RcvdHello Type`), the match is by the **neighbor's address on the link** (SourceAddr = OSPF neighbor's address); only local adjacencies (Type L) count, and those marked with `*` (being removed) don't.

**RSVP-TE**

| Situation | Severity |
|---|---|
| Head-end LSP/tunnel down; LSP from `te.expected_lsps` missing | CRITICAL |
| LSP up on the protection path (secondary/hot-standby): primary unavailable | WARNING |
| LSP newer than `flap_threshold_minutes` (when the device reports it) | WARNING |
| Administratively disabled | INFO |

**SR-MPLS**

| Situation | Severity |
|---|---|
| Prefix from `sr.expected_prefixes` without a SID in the table; `sr.required` without any SID | CRITICAL |
| Fewer prefixes with a SID than `sr.min_prefixes` | WARNING |

On Cisco IOS-XE, SR prefixes are identified by the local label inside the SRGB (`modules.ospf-mpls.srgb`, default `[16000, 23999]`); adjust the SRGB if yours is different.

**SR-TE**

| Situation | Severity |
|---|---|
| Policy down; policy from `srte.expected_policies` missing | CRITICAL |
| Policy up on a candidate path with a **lower preference** than the best configured path (main path unavailable) | WARNING |
| Policy newer than `flap_threshold_minutes` (when the device reports it) | WARNING |
| Administratively disabled | INFO |

**EVPN**

| Situation | Severity |
|---|---|
| EVPN BGP session outside Established; EVPN instance down; item from `evpn.expected_instances` missing | CRITICAL |
| **Degraded** instance (some interfaces down) | WARNING |
| Session newer than `flap_threshold_minutes` | WARNING |

**VPLS / VPWS**

| Situation | Severity |
|---|---|
| Service (VSI/VFI/bridge-domain) down; PW down; service from `l2vpn.expected_services` missing | CRITICAL |
| PW newer than `flap_threshold_minutes` (recent drop) | WARNING |
| PW with `l2vpn_max_flaps` (default 5) or more transitions to Up (Junos) | WARNING |
| PW in standby (redundancy) or administratively disabled | INFO |

PW uptime comes from "last up time" (Huawei), "last-change" (Junos) and "last status change" (Cisco IOS/XE). In the first two the value is a date, so **the devices' clocks must be synchronized (NTP)**.

### Inventory configuration

```yaml
  - name: CORE-HW-01
    host: 10.255.0.1
    platform: huawei_ne
    features: [ospf, ospfv3, ldp, rsvp, sr, vpls, vpws]   # optional
    ospf:
      min_neighbors: 3
      expected_neighbors:
        - {router_id: 10.255.0.2, description: CORE-JN-01, interface: Eth-Trunk1}
      ignore_neighbors: [10.255.0.200]
    ospfv3:
      expected_neighbors: [10.255.0.2]
    isis:
      expected_neighbors:
        - {system_id: CORE-JN-01, interface: et-0/0/48.0}   # system-id or hostname
    ldp:
      required: true
      expected_peers: [{lsr_id: 10.255.0.2, description: CORE-JN-01}]
      sync_exclude: [10.255.0.90]
      sync_exclude_interfaces: [GE0/3/9]
    te:
      expected_lsps: [Tunnel1]
      ignore_lsps: [Tunnel99]
    sr:
      expected_prefixes: [10.255.0.2, 10.255.0.31]       # /32 implied
      min_prefixes: 10
    srte:
      expected_policies:
        - {name: POL-PEXR-GOLD, color: 100, endpoint: 10.255.0.31}
      ignore_policies: [POL-LAB]
    l2vpn:
      expected_services: [VPLS-CLIENTE-A]
      ignore_services: [VPLS-LAB]
    evpn:
      expected_instances: [EVPN-DC-100, 10.255.0.2]   # instance (Junos) or EVPN BGP peer
      ignore_instances: [EVPN-LAB]
```

Each `expected_*` item can be plain text or a dictionary. With `status: disabled`, the item stays documented, but its absence raises no alarm (this is what [`ospf-mpls-discover`](#7-ospf-mpls-discover--igp-mpls-and-service-discovery) writes for objects that have been down for a long time).

### `settings.yaml` configuration

```yaml
modules:
  ospf-mpls:
    flap_threshold_minutes: 60
    two_way_is_ok: true
    check_ldp_ospf_sync: true         # OSPF Full without an LDP session (router-id)
    check_ldp_interface_sync: true    # IGP without an LDP adjacency on the link
    l2vpn_max_flaps: 5
    discover_disable_after_days: 30   # ospf-mpls-discover: days down to mark disabled
    srgb: [16000, 23999]
    features: {}                      # see "Changing the features"
    commands: {}                      # see "Changing commands"
```

### HTML report

- **Cards:** devices OK, unreachable, IGP adjacencies, LDP sessions, IGP without LDP, TE LSPs, prefix-SIDs, SR-TE policies, PWs, EVPN, critical and warnings.
- **Per device:** features checked and a section for each: IGP adjacencies (with **LDP session** and **LDP adj.** columns), LDP sessions with interfaces, RSVP-TE LSPs, SR prefix-SIDs, SR-TE policies, L2VPN (services and PWs, with uptime and flaps) and EVPN.
- The series shows next to the platform (e.g. `huawei NE`, `juniper QFX`).

### History between runs

Applies to `bgp` and `ospf-mpls`. Since runs are manual, a session that drops and comes back between two checks would go unnoticed. So on every run the toolkit writes the state and uptime of each object (BGP peer, IGP adjacency, LDP session, LSP, SR-TE policy, service, PW and EVPN) to `state/history.json` (permission 600). On the next run, it compares:

| Situation since the last check | Severity |
|---|---|
| It was up and the current uptime is shorter than the interval: **went down and came back** | WARNING |
| The device's credential profile differs from the previous run (applies to all modules) | INFO + "credencial" event |
| The transition/flap counter increased: **N new drops** | WARNING |
| It was up and **disappeared** from the output | WARNING |
| It was down and is now up: **recovered** | INFO |

- **Unreachable device:** keeps the previous history.
- **Turning it off:** `--no-history` turns it off for that run, and `--demo` never uses history.
- **Folder:** `general.state_dir` (default `state`).
- **Event log:** every drop, return, recovery, unreachable device and every run (with totals) is appended to `state/events.jsonl` (permission 600, one JSON line per event; with `general.state_group: www-data`, permission 640 and that group, so the panel's executive button can read it without an ACL — the group comes from the `state/` folder with setgid or from the toolkit's own `chgrp`, if the user is a member of the group; without permission to change it, the log shows the `sudo chgrp ... && sudo chmod 2750 ...` that fixes it). It is the basis of [`executive-report`](#13-executive-report--executive-drop-report). The `system` module writes the run record and the unreachable devices. Since 1.28.0, events older than `general.events_archive_days` days (default 800; 0 = never) move to `state/events_arquivo/YYYY-MM.jsonl.gz`. Nothing is deleted: the executive report reads the monthly file when the requested period reaches it.

---

## 7. `ospf-mpls-discover` — IGP, MPLS and service discovery

Same idea as `bgp-discover`: collects what exists on the device today and writes it to the inventory as **expected**. After that, `ospf-mpls` flags any item that **disappears**, even if it was never registered by hand.

```
noc-toolkit ospf-mpls-discover [filters | --all] [-F FEATURE ...] [--days N] [--dry-run] [--no-backup]
                               [--demo] [-w N] [-q]
```

| Option | Description | Default |
|---|---|---|
| *filters* | See [section 3](#3-device-selection-filters). A filter or `--all` is **required** | — |
| `--all` | Allows running on the whole inventory without a filter | off |
| `-F`, `--feature FEATURE` | Discovers only these features (repeatable): `ospf`, `ospfv3`, `isis`, `ldp`, `rsvp`, `sr`, `srte`, `vpls`, `vpws`, `evpn` | those of the platform/series |
| `--days N` | Days down to write `status: disabled` | `discover_disable_after_days` (30) |
| `--dry-run` | Shows what would change, without writing | off |
| `--no-backup` | Does not create `devices.yaml.bak-<date>` | backup on |
| `--demo` | Uses sample data and only shows the generated YAML | off |
| `-w`, `--workers N` | Simultaneous connections | `general.workers` (10) |
| `-q`, `--quiet` | No progress on the terminal | off |

### What is written

| Feature | Section / list | Key | Extra fields |
|---|---|---|---|
| `ospf` / `ospfv3` | `ospf.expected_neighbors` / `ospfv3.expected_neighbors` | `router_id` | `interface`, `description` |
| `isis` | `isis.expected_neighbors` | `system_id` | `interface` |
| `ldp` | `ldp.expected_peers` | `lsr_id` | `description` |
| `rsvp` | `te.expected_lsps` | `name` | `destination` |
| `sr` | `sr.expected_prefixes` | `prefix` | `label` |
| `srte` | `srte.expected_policies` | `name` | `color`, `endpoint` |
| `vpls` / `vpws` | `l2vpn.expected_services` | `name` | `type`, `peers` |
| `evpn` | `evpn.expected_instances` | `name` | `kind` (`instance` or `bgp`) |

Every item gets `status` and `discovery` (state + collection date):

```yaml
    srte:
      expected_policies:
        - name: POL-PEXR-GOLD
          color: 100
          endpoint: 10.255.0.31
          status: enabled
          discovery: Up (2026-12-06)
```

### Merge rules

- **Status:** `enabled`, except when the device reports how long the object has been down and that exceeds `--days`; then it becomes `disabled`. `disabled` items raise no absence alarm.
- **Manual fields** (`description`, `interface`, `min_prefixes`...) are never overwritten; only empty fields are filled in.
- **`pin_status: true`** on an item prevents discover from changing its `status`.
- An item that is in the inventory and **was not found** on the device is kept and listed with `?` in the summary.
- YAML comments and order are preserved; the write is atomic and, by default, with a backup.
- An unreachable device is not changed.

### Variations

```bash
noc-toolkit ospf-mpls-discover -r core --dry-run          # preview on the core
noc-toolkit ospf-mpls-discover -r core                    # write
noc-toolkit ospf-mpls-discover -r pe -F vpls -F vpws      # only the PEs' L2VPN services
noc-toolkit ospf-mpls-discover -d PE-XR-01 -F srte -F evpn
noc-toolkit ospf-mpls-discover -p juniper_qfx --days 15
noc-toolkit ospf-mpls-discover --all --no-backup -q       # whole inventory, no backup
noc-toolkit ospf-mpls-discover --demo -d CORE-HW-01       # sample, only shows the YAML
```

---

## 8. `system` — System Health Check

Checks the health of the device itself: **CPU**, **memory**, **disk/flash**, recent **logs** and **active alarms**. Platforms: Huawei (NE and S series), Juniper (MX, QFX, EX), Cisco IOS, IOS-XE, IOS-XR, NX-OS and Datacom. `extreme_exos` devices are skipped with a warning.

```
noc-toolkit system [filters] [-C CHECK ...] [--hours H] [-w N] [-o DIR] [--json] [--include-raw] [--open]
                   [--dry-run] [--demo] [--no-history] [-q]
```

| Option | Description | Default |
|---|---|---|
| *filters* | See [section 3](#3-device-selection-filters) | the whole inventory |
| `-C`, `--check CHECK` | Checks only these items (repeatable): `cpu`, `memory`, `disk`, `logs`, `alarms` | all |
| `--hours H` | Log analysis window, in hours | `log_window_hours` (24) |
| `-w`, `--workers N` | Simultaneous SSH connections | `general.workers` (10) |
| `-o`, `--output-dir DIR` | Reports folder | `general.output_dir` (`reports`) |
| `--json` | Also exports JSON | off |
| `--pdf` | Also generates the PDF (A4 landscape, light theme, devices expanded) with headless Chromium/Chrome — see [`executive-report`](#13-executive-report--executive-drop-report) | off |
| `--pdf-only-problems` | PDF with only the WARNING/CRITICAL devices in the details (summary and issues complete; implies `--pdf`) — for attaching to tickets | off |
| `--pdf-title` | Title at the top of the PDF, e.g. `"Ticket 12345 - Carrier X"` — up to 50 characters, without `< > : " / \ \| ? *` (implies `--pdf`) | — |
| `--include-raw` | Includes the raw outputs in the report | off |
| `--open` | Opens the report in the browser | off |
| `--dry-run` | Lists targets and commands without connecting | off |
| `--demo` | Sample data: 8 devices (Huawei NE and S, Juniper MX, Cisco XR, XE and NX-OS, Datacom, 1 unreachable) | off |
| `--no-history` | Does not write the run to `state/events.jsonl` | writing on |
| `-q`, `--quiet` | No progress on the terminal | off |

### Commands run

| Platform | CPU | Memory | Disk | Logs | Alarms |
|---|---|---|---|---|---|
| `huawei` | `display cpu-usage` | `display memory-usage` | `dir` | `display logbuffer` | `display alarm active` |
| `juniper` | `show chassis routing-engine \| display xml` | (same command) | `show system storage \| display xml` | `show log messages \| last 300 \| no-more` | `show system alarms` and `show chassis alarms` |
| `cisco_ios` | `show processes cpu \| include CPU utilization` | `show processes memory \| include Processor` | `show file systems` | `show logging` | — |
| `cisco_xe` | `show processes cpu \| include CPU utilization` | `show processes memory \| include Processor` | `show file systems` | `show logging` | `show facility-alarm status` |
| `cisco_xr` | `show processes cpu \| include CPU utilization` | `show memory summary` | `show filesystem` | `show logging last 300` | `show alarms brief system active` |
| `cisco_nxos` | `show system resources` | (same command) | `dir bootflash:` | `show logging last 300` | — |
| `datacom` | `show system cpu` ⚠ | `show system memory` ⚠ | — | `show log \| nomore` ⚠ | — |

On Huawei, `display alarm active` is read in both formats: the severity spelled out on one line (`Major`, `Minor`...) and the fixed-column one with a **numeric Level** (legend `1:Critical 2:Major 3:Minor 4:Warning`) and date/time and description wrapped over several lines — the description is rebuilt by column and the date/time goes in brackets at the end.

⚠ = format not yet validated on a real device (the parser is generic). On Datacom, disk is not checked: listing files is not a `show` command. A command that does not exist in the device's version becomes INFO "command not supported"; an output with data that nothing recognized becomes WARNING "unrecognized output". If the logs command exceeds `ssh.read_timeout`, the collection interrupts it (Ctrl-C or, if the prompt does not come back, a new session), records a WARNING and continues with the other items.

**Permission denied (all modules):** with the login accepted, a command the device denies for lack of permission (`Error: ... permission`, `% ... authorization failed`) becomes a WARNING "No permission" with the device's answer, and the progress line shows how many there were. If all are denied, the device shows as CRIT "Login accepted, but no permission". `Unrecognized command` is still treated as an unsupported command, because it may be just the version.

Command blocking was widened only as needed: besides `show`/`display`, it accepts `dir [path]` and up to two filter pipes (`| include`, `| match`, `| exclude`, `| except`, `| section`, `| last N`, `| no-more`, `| nomore`, `| display xml/json/set`). Pipes that write or redirect output (`save`, `redirect`, `tee`, `append`) remain blocked.

### Management plane (Telnet, HTTP/HTTPS, SSH and SNMP ACLs)

On every `system` run, on Huawei VRP (not OLT), Cisco IOS/IOS-XE and Juniper, the toolkit reads the management
configuration with read-only commands and evaluates:

| Item | Result | Code (adjust per device) |
|---|---|---|
| Telnet enabled (Huawei `telnet server enable`; Cisco `transport input telnet/all` on `line vty`; Juniper `system services telnet`) | **CRITICAL** | `mgmt.telnet` |
| HTTP enabled (Huawei `http server enable`; Cisco `ip http server`; Juniper `web-management http`) | **CRITICAL** | `mgmt.http` |
| HTTPS enabled (Huawei `http secure-server enable`; Cisco `ip http secure-server`; Juniper `web-management https`) | **CRITICAL** | `mgmt.https` |
| Cisco `line vty` without `transport input` (older IOS defaults accept telnet) | WARNING | `mgmt.telnet` |
| SSH/VTY without a source ACL (Huawei `acl N inbound` on every `user-interface vty` or `ssh server acl`; Cisco `access-class N in` on every `line vty`; Juniper input filter on `lo0`) | WARNING | `mgmt.ssh_acl` |
| SNMP without an ACL (Huawei `snmp-agent acl` or `acl` on each community/group; Cisco ACL on each `snmp-server community`/`group`; Juniper `clients` on each community or a filter on `lo0`) | WARNING | `mgmt.snmp_acl` |

| Platform | Commands |
|---|---|
| `huawei` | `display current-configuration configuration user-interface`; `display current-configuration \| include ssh`, `... \| include telnet`, `... \| include http`, `... \| include snmp-agent` |
| `cisco_ios`, `cisco_xe` | `show running-config \| section line vty`, `show running-config \| include ip http`, `show running-config \| include snmp-server` |
| `juniper` | `show configuration system services \| display set`, `show configuration interfaces lo0 \| display set`, `show configuration snmp \| display set` |

The outputs stay **out** of `raw_outputs` (the SNMP configuration has the communities): they go neither to the report, the
JSON nor `--include-raw` — only the result (yes/no) and the configuration line without secrets. The report gets the
**"Management plane"** section with one row per device. A command not supported becomes INFO "not checked".
`modules.system.check_management: false` turns it off (or `system: {check_management: false}` on the device). To
accept IOS's `| section`, command blocking now allows that filter (read-only).

**Adjusting the severity of an item on a device:** in the web panel (Devices → Device management → edit → "Severity per item")
or in `devices.yaml`, by catalog code or by the **exact subject** of the issue:

```yaml
devices:
  - name: SW-01
    severity_overrides:
      mgmt.https: warning        # HTTPS allowed on purpose on this device: becomes WARNING
      mgmt.snmp_acl: ok          # ok = out of the count (the issue shows the adjustment)
      "GE0/0/1": critical        # exact subject of an issue (interface, peer, CPU...)
```

Levels: `critical`, `warning`, `info`, `ok`. Applies to all modules; the message shows "severity adjusted in the
inventory: CRITICAL → WARNING". Named codes: `mgmt.*` above, `config.nao_salva`, `if.sem_descricao`,
`bgp.sem_descricao`.

**Changing commands** (types: `cpu`, `memory`, `disk`, `logs`, `alarms`):

```yaml
modules:
  system:
    commands:
      datacom:
        logs: ["show log last 300 | nomore"]
        alarms: ["show alarm"]
```

The type of each custom command is inferred from the text (`alarm` → alarms, `log` → logs, `dir`/`file system`/`storage` → disk, `cpu`, `memory`).

### Evaluation rules

| Situation | Severity |
|---|---|
| CPU ≥ `cpu_critical` (90%), memory ≥ `memory_critical` (90%), disk ≥ `disk_critical` (90%) | CRITICAL |
| CPU ≥ `cpu_warning` (70%), memory ≥ `memory_warning` (80%), disk ≥ `disk_warning` (80%) | WARNING |
| **CPU peak (Huawei "Max")** ≥ `cpu_peak_threshold` (default: `cpu_critical`, 90%) in the last `cpu_peak_critical_hours` (4h) | CRITICAL |
| CPU peak in the last `cpu_peak_warning_hours` (24h) | WARNING |
| CPU peak more than 24h ago, or without a time reported by the device | INFO |
| Log event with severity 0–2 (emerg, alert, crit) in the window | CRITICAL |
| `log_error_threshold` (20) or more severity 3 (err) events in the window | WARNING |
| Hardware event in the log (FAN, POWER, PSU, PEM, TEMP, OVERHEAT, VOLTAGE) | WARNING |
| Restart/reload recorded in the log (`SYS-5-RESTART`, cold/warm start...) | WARNING |
| Critical or Major active alarm | CRITICAL |
| Minor or Warning active alarm | WARNING |
| Command not supported in this version | INFO |

**CPU on Huawei:** the bar and the `cpu_warning`/`cpu_critical` limits use the **current usage** (`CPU Usage` on VRP5 and the
S series, `System CPU Using Percentage` on VRP8/NE40E). The **peak** (`Max`) is evaluated separately, by age: the peak
time (`Max CPU Usage Stat. Time`) is compared with the reading time reported by the device itself, so a
time zone or clock difference between the server and the device does not change the result. The report shows the peak
below the bar (`CPU · peak 98% 2h10 ago`) and the time in the issue. With current usage above `cpu_warning`, the
issue and the "Detail" column show the **top 5 consumers at the moment** (VRP8's `ServiceName / UseRate` table
or VRP5's `TaskName`; idle tasks such as `VIDL` are left out).

**Log severity:** Huawei (`%%01MOD/3/MNEMONIC`), Cisco (`%FAC-3-MNEMONIC`) and Datacom (`[error]`, `[warning]`...) report the severity on the line itself. Junos syslog does not: the toolkit infers it from keywords (marked with `*` in the report) — *panic*, *crash*, *core dump* and PSU/fan failure as critical; *down*, *error*, *fail*, *timeout* as error; *flap*, *threshold* as warning.

**Window:** only events from the last `--hours` hours count, by the server clock. If the device clock is ahead, the reference becomes the last event in the log. Logs without a year (Junos, Cisco) assume the current year, with the year rollover handled. **Keep NTP on the devices.**

**Disk on Junos:** only the useful mount points (`/`, `/var`, `/config`, `/tmp`, `/var/log`, with or without `/.mount`). Read-only packages (always 100%) are left out; adjust with `junos_mounts` (list of regexes).

### Configuration

```yaml
# settings.yaml
modules:
  system:
    checks: [cpu, memory, disk, logs, alarms]
    cpu_warning: 70
    cpu_critical: 90
    cpu_peak_threshold:              # CPU peak (Huawei "Max") evaluated from here (empty = cpu_critical)
    cpu_peak_critical_hours: 4       # peak up to 4h ago = CRITICAL
    cpu_peak_warning_hours: 24       # peak up to 24h ago = WARNING; older = INFO
    memory_warning: 80
    memory_critical: 90
    disk_warning: 80
    disk_critical: 90
    log_window_hours: 24
    log_max_lines: 300
    log_error_threshold: 20
    log_reference: now              # now | latest (last event in the log as "now")
    log_ignore:                     # regex; events discarded
      - "SSH_USER_LOGIN|SEC_LOGIN-5-LOGIN_SUCCESS"
    alarm_ignore:                   # text or regex
      - "Rescue configuration is not set"
      - "Autorecovery information needs to be saved"
    alarm_new_hours: 24             # alarm younger than N hours shows as NEW
    junos_mounts: []
    commands: {}

# inventory, per device (overrides settings)
  - name: AGG-HW-S-01
    platform: huawei_s
    system:
      cpu_warning: 60
      log_ignore: ["ARP_RATE_LIMIT"]
      expected_alarms:              # alarms accepted ONLY on this device (shown as EXPECTED, no alert)
        - "IPU in the chassis is not full"
      alarm_ignore: ["optical module was not authorized"]   # added to the global list (does not replace it)
```

### HTML report

- **Cards:** devices OK, unreachable, highest CPU, memory and disk usage (with device and component), active alarms, critical log events, critical and warnings.
- **Resource usage:** one row per device with CPU, memory and disk bars (highest value), alarms and crit/err/warn event counts in the window.
- **Per device:** resources per component (RE, node, partition), active alarms (ignored ones show as IGNORED and the device's expected ones as EXPECTED), a log summary per mnemonic and the list of events in the window.
- **Alarm age:** when the output has a date/time (Huawei, in both formats), the **Since** column shows the start and "N day(s) ago"; younger than `alarm_new_hours` (24 h) it shows **new**. The issue says "NEW (less than 24 h)" or "active for N day(s), since <date>".
- **Expected alarm per device:** `system.expected_alarms` in the inventory (text or regex) — the alarm stays listed as EXPECTED, but raises no alert and does not count in the cards; the device's `alarm_ignore` now adds to the global one.
- **Unrecognized output:** under "Raw output of the unrecognized commands", each command has **⬇ download sample** — a `.txt` with the module, the device (platform/line), the command, the collection date and the output, ready to send (works in the report opened from disk too; not shown when printing). Applies to System, Environment, GPON, BNG and CGNAT.

### Variations

```bash
noc-toolkit system                                   # whole inventory
noc-toolkit system -r core --open                    # core
noc-toolkit system -C cpu -C memory -C disk          # resources only (fast)
noc-toolkit system -C logs --hours 4 -d PE-XR-01     # logs from the last 4 hours
noc-toolkit system -C alarms -t borda                # alarms only on the edges
noc-toolkit system -p datacom --include-raw          # Datacom with raw outputs (validation)
noc-toolkit system --dry-run -p juniper_mx           # targets and commands, without connecting
noc-toolkit system --demo --open                     # sample
```

---

## 9. `environment` — Environment Health Check

Checks the hardware and the physical layer: **power supplies**, **fans**, **temperature per sensor**, **optical modules** (GBIC/SFP/SFP+/QSFP: Rx, Tx, temperature, voltage and current) and **interface errors/CRC**. Platforms: Huawei (NE and S series), Juniper (MX, QFX, EX), Cisco IOS, IOS-XE, IOS-XR, NX-OS, Datacom and Extreme EXOS.

```
noc-toolkit environment [filters] [-C CHECK ...] [-w N] [-o DIR] [--json] [--include-raw] [--open]
                        [--dry-run] [--demo] [--no-history] [-q]
```

| Option | Description | Default |
|---|---|---|
| *filters* | See [section 3](#3-device-selection-filters) | the whole inventory |
| `-C`, `--check CHECK` | Checks only these items (repeatable): `power`, `fans`, `temperature`, `optics`, `errors` | all |
| `-w`, `--workers N` | Simultaneous SSH connections | `general.workers` (10) |
| `-o`, `--output-dir DIR` | Reports folder | `general.output_dir` (`reports`) |
| `--json` | Also exports JSON | off |
| `--pdf` | Also generates the PDF (A4 landscape, light theme, devices expanded) with headless Chromium/Chrome — see [`executive-report`](#13-executive-report--executive-drop-report) | off |
| `--pdf-only-problems` | PDF with only the WARNING/CRITICAL devices in the details (summary and issues complete; implies `--pdf`) — for attaching to tickets | off |
| `--pdf-title` | Title at the top of the PDF, e.g. `"Ticket 12345 - Carrier X"` — up to 50 characters, without `< > : " / \ \| ? *` (implies `--pdf`) | — |
| `--include-raw` | Includes the raw outputs in the report | off |
| `--open` | Opens the report in the browser | off |
| `--dry-run` | Lists targets and commands without connecting | off |
| `--demo` | Sample data: 9 devices (Huawei NE and S, Juniper MX, Cisco XR, XE and NX-OS, Datacom, Extreme, 1 unreachable), with "previous" counters simulated 4 hours earlier | off |
| `--no-history` | Does not compare with the previous run (errors/CRC become only "cumulative") nor write the history | writing on |
| `-q`, `--quiet` | No progress on the terminal | off |

### Commands run

| Platform | Power supplies / fans / temperature | Optics | Errors and CRC |
|---|---|---|---|
| `huawei_ne` / `huawei` | `display power`, `display fan`, `display temperature` | `display interface transceiver verbose` ⚠ | `display interface` |
| `huawei_s` | `display power`, `display fan`, `display temperature all` | `display transceiver verbose` | `display interface` |
| `juniper` (MX/QFX/EX) | `show chassis environment \| display xml` | `show interfaces diagnostics optics \| display xml` | `show interfaces statistics detail \| display xml` |
| `cisco_ios` / `cisco_xe` | `show environment all` | `show interfaces transceiver` | `show interfaces` |
| `cisco_xr` | `show environment power`, `show environment fan`, `show environment temperatures` | — (see below) | `show interfaces` |
| `cisco_nxos` | `show environment` | `show interface transceiver details` | `show interface` |
| `datacom` | `show environment \| nomore` ⚠ | `show interface transceivers \| nomore` ⚠ | `show interface statistics \| nomore` ⚠ |
| `extreme_exos` | `show power`, `show fans`, `show temperature` | `show ports transceiver information detail` | `show ports rxerrors no-refresh`, `show ports statistics no-refresh` |

⚠ = command/format not yet validated on a real device; the table and "key : value" parsers are generic. **On IOS-XR** optics are read per port (`show controllers optics R/S/I/P`), with no single command for all of them; set the desired ports in `modules.environment.commands.cisco_xr.optics`. **On the NE40E**, if `display interface transceiver verbose` does not exist in the version, use `display optical-module brief` (no temperature).

`display interface` / `show interfaces` produce large outputs on devices with many interfaces; adjust `ssh.read_timeout` if needed.

**Changing commands** (types: `power`, `fans`, `temperature`, `optics`, `errors`; the `huawei_s` key applies to the S series):

```yaml
modules:
  environment:
    commands:
      cisco_xr:
        optics: ["show controllers optics 0/0/0/0", "show controllers optics 0/0/0/1"]
      huawei:
        optics: ["display optical-module brief"]
```

### Evaluation rules

**Power supplies and fans**

| Situation | Severity |
|---|---|
| Failure (Failed, Faulty, Abnormal, Shutdown, 0 rpm...) | CRITICAL |
| Missing (Absent, Empty, Not present) | `absent_severity` (WARNING) |
| Warning state (Minor, Warning, Degraded) | WARNING |

**Temperature per sensor:** uses the device's own thresholds when the output reports them (Huawei Minor/Major/Fatal or Upper, NX-OS Minor/Major, IOS-XR Minor/Crit Hi, IOS-XE Minor/Critical, EXOS Max). Without a reported threshold (e.g. Junos), it uses `temp_warning` (70 °C) and `temp_critical` (85 °C). A sensor in a failure state is CRITICAL.

**Optical modules**

| Situation | Severity |
|---|---|
| Rx, Tx or temperature beyond the module's own high/low **alarm** (or the device's `++`/`--`/`LOW ALARM` indication) | CRITICAL |
| Beyond the module's high/low **warning** (or `+`/`-`) | WARNING |
| Rx less than `rx_margin_db` (2 dB) from the low alarm, with no other alert | WARNING |
| No light (Rx ≤ −30 dBm or −Inf) | `no_light_severity` (WARNING); INFO if the interface is disabled |
| Module without thresholds (e.g. Datacom): Rx ≤ `rx_low_warning` (−20) / `rx_low_critical` (−25); temperature ≥ `optic_temp_warning` (70) / `optic_temp_critical` (80) | WARNING / CRITICAL |

On multi-lane modules (QSFP/100G) the **worst lane** counts.

**Errors and CRC** — counters are cumulative, so the toolkit stores the values of each physical interface in `state/history.json` and compares them with the next run:

| Situation | Severity |
|---|---|
| New CRCs since the previous run ≥ `crc_critical` (1000) | CRITICAL |
| New CRCs ≥ `crc_warning` (1) | WARNING |
| Error rate in the interval (errors ÷ packets) ≥ `error_rate_critical` (1e-3), with at least `min_errors` (10) errors | CRITICAL |
| Rate ≥ `error_rate_warning` (1e-5) | WARNING |
| First run (or `--no-history`): errors/CRC accumulated since the last *clear counters* | INFO |
| Counter lower than the previous one (clear or reboot) | INFO, new baseline |
| **Up** interface without a description (physical and aggregates; excluding loopback, Vlanif, management, subinterfaces — `description_exclude`) | WARNING, one per device with the list (`check_descriptions`) |

With interfaces lacking a description, it writes `environment_health_<date>.descricoes.txt` next to the report with each vendor's commands (`interface X` + `description <DESCRICAO>` on Huawei/Cisco/Datacom, `set interfaces X description` on Juniper, `configure ports X description-string` on Extreme) and the save command. A draft: the toolkit applies nothing. `description_commands: false` turns it off.

Logical and aggregate interfaces (Eth-Trunk, Port-channel, Bundle-Ether, ae, Vlanif, Loopback, subinterfaces...) are left out: errors show on the member physical ports. Adjust with `interface_exclude` (regex) and `ignore_interfaces`.

**History:** power supplies, fans and optics go into the history between runs; a power supply that failed, a fan that stopped or an optic that lost light become drop events (categories **Power supply**, **Fan** and **Optic**) in [`executive-report`](#13-executive-report--executive-drop-report).

### Configuration

```yaml
# settings.yaml
modules:
  environment:
    checks: [power, fans, temperature, optics, errors]
    absent_severity: warning        # missing power supply/fan: warning | critical | info
    ignore_components: []           # regex, e.g. ["PWR2"] (slot empty on purpose)
    temp_warning: 70                # °C, sensors without a reported threshold
    temp_critical: 85
    optic_temp_warning: 70          # °C, optical module without its own threshold
    optic_temp_critical: 80
    rx_low_warning: -20.0           # dBm, optical module without its own threshold
    rx_low_critical: -25.0
    rx_margin_db: 2.0               # Rx close to the low alarm = WARNING (0 turns it off)
    no_light_severity: warning      # warning | critical | info
    ignore_interfaces: []           # regex (optics and counters)
    crc_warning: 1                  # new CRCs since the last run
    crc_critical: 1000
    error_rate_warning: 1.0e-5
    error_rate_critical: 1.0e-3
    min_errors: 10
    check_descriptions: true         # active interfaces without description = WARNING
    description_commands: true       # writes <report>.descricoes.txt with the suggested commands
    # description_exclude: "^(LoopBack|Vlanif|MEth)|\\.\\d+$"   # regex: interfaces that need no description
    # interface_exclude: "<regex>"  # default: logical/aggregate interfaces
    commands: {}

# inventory, per device (overrides settings)
  - name: AGG-HW-S-01
    platform: huawei_s
    environment:
      ignore_components: ["PWR2"]          # a single power supply, by design
      ignore_interfaces: ["GigabitEthernet0/0/2[0-4]"]   # customer ports without fiber
      no_light_severity: info
```

### HTML report

- **Cards:** devices OK, unreachable, power supplies, fans and sensors with problems (with the highest temperature), optics out of range (and how many without light), interfaces with errors/CRC, critical and warnings.
- **Optics out of range or with little margin** and **Interfaces with errors and CRC**: a consolidated view of all devices, with the Rx position within the module's range, Δ CRC, Δ errors, rate and interval.
- **Per device:** power supplies and fans, temperature per sensor (bar up to the critical threshold), all optics and all physical interfaces.

### Variations

```bash
noc-toolkit environment                                  # whole inventory
noc-toolkit environment -r core --open                   # core
noc-toolkit environment -C power -C fans -C temperature  # hardware only (fast)
noc-toolkit environment -C optics -t borda               # optical signal only on the edges
noc-toolkit environment -C errors -d PE-XR-01            # errors/CRC since the last run
noc-toolkit environment -p extreme_exos --include-raw    # EXOS with raw outputs
noc-toolkit environment --dry-run -p huawei_s            # targets and commands, without connecting
noc-toolkit environment --demo --open                    # sample
```

---

## 10. `gpon` — GPON Health Check

Checks GPON OLTs: **offline ONUs per PON** (with the cause: LOS, dying-gasp, offline), **whole PONs down**, **power outage in an area** and **poor optical signal** on ONUs, separating a customer's problem from a feeder/splitter/OLT port problem.

Vendors: **Huawei** SmartAX (MA5600T, MA5800, EA5800), **ZTE** ZXA10 (C300/C320 and C600/C650), **Nokia** ISAM (7360 FX, 7342), **FiberHome** (AN5516 with RP1000 firmware or later and AN6000) and **Datacom** DmOS (DM4610/DM4612/DM4615).

```
noc-toolkit gpon [filters] [-C status|signal ...] [--port PON ...] [-w N] [-o DIR] [--json] [--include-raw]
                 [--open] [--dry-run] [--demo] [--no-history] [-q]
```

| Option | Description | Default |
|---|---|---|
| *filters* | See [section 3](#3-device-selection-filters) | the whole inventory (OLTs only) |
| `-C`, `--check CHECK` | Checks only `status` (offline ONUs) or `signal` (optical signal); repeatable | both |
| `--port PON` | Queries only these PONs (repeatable; accepts a range: `0/1/0-7`) | discovered during collection |
| `-w`, `--workers N` | Simultaneous SSH connections | `general.workers` (10) |
| `-o`, `--output-dir DIR` | Reports folder | `general.output_dir` (`reports`) |
| `--json` | Also exports JSON | off |
| `--pdf` | Also generates the PDF (A4 landscape, light theme, devices expanded) with headless Chromium/Chrome — see [`executive-report`](#13-executive-report--executive-drop-report) | off |
| `--pdf-only-problems` | PDF with only the WARNING/CRITICAL devices in the details (summary and issues complete; implies `--pdf`) — for attaching to tickets | off |
| `--pdf-title` | Title at the top of the PDF, e.g. `"Ticket 12345 - Carrier X"` — up to 50 characters, without `< > : " / \ \| ? *` (implies `--pdf`) | — |
| `--include-raw` | Includes the raw outputs in the report | off |
| `--open` | Opens the report in the browser | off |
| `--dry-run` | Lists targets and the 1st-round commands, without connecting | off |
| `--demo` | Sample data: 7 OLTs (Huawei, ZTE C300 and C600, Nokia, FiberHome, Datacom, 1 unreachable) | off |
| `--no-history` | Neither compares nor writes the history (PON that went down between runs) | writing on |
| `-q`, `--quiet` | No progress on the terminal | off |

### Platforms in the inventory

| Device | `platform` | SSH driver |
|---|---|---|
| Huawei MA5600T / MA5800 / EA5800 | `huawei_olt` (or `huawei` + `series: olt`) | Netmiko `huawei_smartax` |
| ZTE C300 / C320 | `zte_c300` (or `zte`) | Netmiko `zte_zxros` |
| ZTE C600 / C650 / C620 | `zte_c600` | Netmiko `zte_zxros` |
| Nokia ISAM 7360 / 7342 | `nokia` | Netmiko `nokia_isam` |
| FiberHome AN5516 (RP1000+) | `fiberhome_an5000` (or `fiberhome`) | own: enters `enable` with the login password and sends `terminal length 0` |
| FiberHome AN6000 | `fiberhome_an6000` | own (same) |
| Datacom DM4610 / DM4612 / DM4615 | `datacom_olt` (required: `datacom` without a series is a switch/router) | own (DmOS) |

The Huawei OLT (`huawei_olt`) is only used by `gpon`; the other modules skip it, because the SmartAX CLI differs from the routers' VRP.

### Two-round collection

1. **Round 1:** one global command with all ONUs and the state of each.
2. **Round 2:** the toolkit reads the PONs that showed up and queries the signal **per PON** (up to `max_ports`, default 64). With `ports:` in the inventory or `--port`, it queries only those and needs no discovery.

| Profile | Round 1 (state) | Round 2 (per PON: signal) |
|---|---|---|
| Huawei | `display ont info 0 all` | `display ont info summary {port}` (state, last drop and cause, ONU Rx/Tx, distance) |
| ZTE C300 | `show gpon onu state` | `show pon power onu-rx gpon-olt_{port}`, `show pon power olt-rx gpon-olt_{port}` |
| ZTE C600 | `show gpon onu state` | `show pon power onu-rx gpon_olt-{port}`, `show pon power olt-rx gpon_olt-{port}` |
| Nokia | `show equipment ont status pon` (state, Rx at the OLT) | — (global: `show equipment ont optics`) |
| FiberHome AN5000 ⚠ | `show authorization slot all link all` (`OST` and `Why` columns) | `show onu optical-info slot {slot} link {pon}` |
| FiberHome AN6000 ⚠ | `show onu state` | `show onu optical-info slot {slot} pon {pon}` |
| Datacom ⚠ | `show interface gpon brief \| nomore` (discovery only) | `show interface gpon {port} onu \| nomore`, `show interface gpon {port} onu optical-info \| nomore` |

⚠ = commands and formats **not yet validated on a real device**. The parser of these profiles is generic: it reads any table with a header that has the ONU column and state and/or Rx (`ONU`/`ID`, `State`/`OST`/`Status`, `Rx`, `OLT Rx`, `Serial`, `Name`, `Why`/`Cause`). Run with `--include-raw` the first time and adjust the commands if needed. On Huawei, `display ont info 0 all` covers frame 0; for other frames, change the command.

Variables of the per-PON commands: `{port}` (full port), `{slot}` and `{pon}` (the last two numbers), `{frame}` (the first one, on three-number ports).

**Changing commands** (types: `status`, `signal`, `status_port`, `signal_port`, `discovery`; profiles: `huawei_olt`, `zte_c300`, `zte_c600`, `nokia`, `fiberhome_an5000`, `fiberhome_an6000`, `datacom`):

```yaml
modules:
  gpon:
    commands:
      fiberhome_an5000:                # example: use the "show" commands of your version
        status: ["show authorization slot all link all"]
        signal_port: ["show onu optical-info slot {slot} link {pon}"]
      huawei_olt:
        status: ["display ont info 0 all", "display ont info 1 all"]   # two frames
```

### Evaluation rules

**Per PON (state)**

| Situation | Severity |
|---|---|
| PON with 2+ active ONUs and **none online** | CRITICAL — fiber cut, splitter or OLT port |
| `los_burst` (4) or more ONUs in **LOS**, or half the PON in LOS | CRITICAL — cut/attenuation on the feeder or splitter |
| `dying_gasp_burst` (4) or more ONUs with **dying-gasp** | WARNING — likely power outage in the area |
| % of ONUs down ≥ `pon_offline_pct_critical` (50%) / `pon_offline_pct_warning` (20%), with at least `pon_min_onus` (4) active ONUs | CRITICAL / WARNING |

Administratively disabled ONUs do not count as down.

**Signal (online ONUs only)**

| Situation | Severity |
|---|---|
| Rx at the ONU ≤ `onu_rx_critical` (−28 dBm) / ≤ `onu_rx_warning` (−26 dBm) | marks the ONU as critical / warning |
| Rx at the ONU ≥ `onu_rx_high` (−8 dBm) | warning: saturation (ONU without enough attenuation) |
| Rx at the OLT ≤ `olt_rx_critical` (−30) / ≤ `olt_rx_warning` (−28) | critical / warning |
| `pon_bad_signal_pct` (30%) or more of the PON's ONUs with poor signal | **CRITICAL on the PON** — widespread poor signal: feeder, splitter or the OLT port module |
| Some ONUs with poor signal | **WARNING on the PON**, with the worst ONU (drop/customer problem) |

Issues are per PON, to avoid thousands of rows; the list of ONUs with problems is in each OLT's details (up to `report_onu_limit`).

**History:** each PON goes into the history between runs; a PON left without an online ONU becomes a drop (category **PON**) in [`executive-report`](#13-executive-report--executive-drop-report). The **median ONU Rx** of each PON is also written on every run, for the signal evolution in the executive report.

### Configuration

```yaml
# settings.yaml
modules:
  gpon:
    checks: [status, signal]
    ports: []                    # fixed PONs (empty = discovers); accepts a range "0/1/0-15"
    max_ports: 64
    onu_rx_warning: -26.0        # dBm (class B+: ONU sensitivity ≈ −27/−28)
    onu_rx_critical: -28.0
    onu_rx_high: -8.0
    olt_rx_warning: -28.0
    olt_rx_critical: -30.0
    pon_min_onus: 4
    pon_offline_pct_warning: 20
    pon_offline_pct_critical: 50
    los_burst: 4
    dying_gasp_burst: 4
    pon_bad_signal_pct: 30
    ignore_onus: []              # regex on "port:id", serial or name
    ignore_ports: []             # regex on the PON, e.g. ["^0/1/15$"] (test PON)
    report_onu_limit: 300
    commands: {}

# inventory
  - name: OLT-CENTRO-01
    host: 10.30.0.1
    platform: huawei_olt
    role: olt
    gpon:
      ports: ["0/1/0-15", "0/2/0-15"]
      onu_rx_warning: -25.0      # network with a tighter optical budget
```

### HTML report

- **Cards:** OLTs OK, unreachable, PONs without an online ONU, PONs with problems, online ONUs, in LOS, with dying-gasp and with poor signal.
- **PONs:** all PONs of all OLTs, with a distribution bar (online, dying-gasp, offline, LOS, disabled), % down, median and worst Rx.
- **Per OLT:** ONUs down or with poor signal: serial, name, ONU Rx/Tx, Rx at the OLT, distance and last drop/cause, with search by customer.

### Variations

```bash
noc-toolkit gpon                                   # all OLTs
noc-toolkit gpon -r olt -s Matriz --open           # OLTs at Matriz
noc-toolkit gpon -C status                         # offline ONUs only (fast, 1st round only)
noc-toolkit gpon -C signal -d OLT-CENTRO-01        # signal only, one OLT
noc-toolkit gpon -d OLT-CENTRO-01 --port 0/1/3     # one PON
noc-toolkit gpon -p zte_c600 --port 1/1/1-4        # PON range on the C600s
noc-toolkit gpon -p fiberhome --include-raw        # FiberHome with raw outputs (validation)
noc-toolkit gpon --demo --open                     # sample
```

---

## 11. `bng` — BNG Health Check (with and without CGNAT)

Checks **Huawei** (ME60, NE40E, NE8000 with BRAS — `huawei_ne`) and **Juniper MX** (subscriber management — `juniper_mx`) subscriber concentrators: **online subscribers** (PPPoE, IPoE/DHCP, L2TP) and sudden drops, **IP pools**, **RADIUS servers**, **licenses** and, when enabled, **CGNAT**: NAT pools (addresses and ports), NAT sessions and service cards.

```
noc-toolkit bng [filters] [-C CHECK ...] [--cgnat] [-w N] [-o DIR] [--json] [--include-raw] [--open]
                [--dry-run] [--demo] [--no-history] [-q]
```

| Option | Description | Default |
|---|---|---|
| *filters* | See [section 3](#3-device-selection-filters) (e.g. `-r bng`) | all Huawei NE and Juniper MX marked as BNG/CGNAT |
| `-C`, `--check CHECK` | Checks only these items (repeatable): `subscribers`, `pools`, `radius`, `license`, `cgnat` | all |
| `--cgnat` | Checks CGNAT also on devices without `bng.cgnat: true` | only where the inventory enables it |
| `-w`, `--workers N` | Simultaneous SSH connections | `general.workers` (10) |
| `-o`, `--output-dir DIR` | Reports folder | `general.output_dir` (`reports`) |
| `--json` | Also exports JSON | off |
| `--pdf` | Also generates the PDF (A4 landscape, light theme, devices expanded) with headless Chromium/Chrome — see [`executive-report`](#13-executive-report--executive-drop-report) | off |
| `--pdf-only-problems` | PDF with only the WARNING/CRITICAL devices in the details (summary and issues complete; implies `--pdf`) — for attaching to tickets | off |
| `--pdf-title` | Title at the top of the PDF, e.g. `"Ticket 12345 - Carrier X"` — up to 50 characters, without `< > : " / \ \| ? *` (implies `--pdf`) | — |
| `--include-raw` | Includes the raw outputs in the report | off |
| `--open` | Opens the report in the browser | off |
| `--dry-run` | Lists targets and commands without connecting | off |
| `--demo` | Sample data: 6 devices (Huawei with and without CGNAT, Juniper with SPC3 CGNAT and without, dedicated MS-MPC CGNAT, 1 unreachable) | off |
| `--no-history` | Does not compare with the previous run (subscriber/session drop) nor write the history | writing on |
| `-q`, `--quiet` | No progress on the terminal | off |

### With and without CGNAT (inventory)

The module only handles `huawei`/`huawei_ne` and `juniper`/`juniper_mx` devices **marked as BNG/CGNAT**: with the `bng:` section in the inventory, or with role or tag `bng`, `bras`, `cgnat`, `nat` or `cgn`. Core and edge routers are skipped with a warning, without receiving BNG commands. CGNAT is turned on **per device**:

```yaml
  - name: BNG-CENTRO-01          # Huawei BNG without CGNAT
    host: 10.20.0.2
    platform: huawei_ne
    role: bng

  - name: BNG-CENTRO-02          # Huawei BNG with CGNAT on the box itself (CGN/VSU card)
    host: 10.20.0.1
    platform: huawei_ne
    role: bng
    bng:
      cgnat: true

  - name: BNG-MX-01              # MX with subscribers and CGNAT on MX-SPC3 (vms- interfaces)
    host: 10.20.0.11
    platform: juniper_mx
    role: bng
    bng:
      cgnat: true
      cgnat_card: spc3           # or msmpc (MS-MPC, ms- interfaces)

  - name: CGNAT-MX-01            # dedicated CGNAT: no subscribers
    host: 10.20.0.21
    platform: juniper_mx
    role: cgnat
    bng:
      subscribers: false
      cgnat: true
      cgnat_card: msmpc
```

### Commands run

| Item | Huawei (ME60 / NE40E / NE8000) | Juniper MX |
|---|---|---|
| Subscribers | `display access-user online-total-number` | `show subscribers summary` (per state and per type) |
| IP pools | `display ip pool` (NE40 block format validated) | `show network-access address-assignment address-pools` ⚠ |
| Domain / pool chain | `display current-configuration configuration aaa \| exclude cipher` (domains with `ip-pool` or `ip-pool-group`, validated on NE40) + `display current-configuration \| include ip.pool` (members of each `ip pool-group`, validated on NE40) | `show configuration access address-assignment \| display set \| match link` (validated on MX204) |
| RADIUS | `display radius-server configuration` — in both formats (template: `Primary-authentication-server ... [state: up]`; group: `Server-group-name` / `Authentication-server: IP:x Port:y ... [UP]`). When the device stops at **"Are you sure to display next [Y/N]"**, collection answers **y** and joins all pages (any other [Y/N] question gets **n**); the "Status changing" history does not count as the current state | `show network-access aaa radius-servers` |
| Licenses | `display license resource usage` | `show system license usage` |
| IPv6 — pool → prefix | `display ipv6 pool NAME` (2nd round; without it, matches by name) ⚠ | — |
| IPv6 — PD route (optional) | `display bgp ipv6 routing-table PREFIX LENGTH` (`ipv6_route_check: true`) ⚠ | — |
| Usage per AAA domain | `display ip-pool pool-usage` and `display ipv6-pool pool-usage` (validated on NE40) | — |
| Online per domain | `display access-user` (summary validated on NE40; `domain_users: false` turns it off) | — |
| IPv6 — subscribers | IPv4 / IPv6 / Dual-stack stack in the output of `display access-user online-total-number` ⚠ | `show dhcpv6 server binding summary` (*bound* DHCPv6 bindings) ⚠ |
| IPv6 — pools (NA / PD) | `display ipv6 pool` and `display ipv6 prefix` (lists, NE40 format validated) + `display ipv6 prefix NAME` per prefix, in a 2nd round, for usage ⚠ | `inet6` lines of `show network-access address-assignment address-pools` ⚠ |
| CGNAT — NAT pools | `display nat address-group usage` ⚠ | SPC3: `show services nat source pool all` · MS-MPC: `show services nat pool detail` |
| CGNAT — sessions | `display nat session table size` ⚠ | `show services sessions count` |
| CGNAT — cards | `display nat instance` ⚠ | `show services service-sets summary` (CPU and memory per `vms-`/`ms-`) |

⚠ = command/format **not yet validated on a real device**; the parsers look for stable labels (Total, Used, Usage, "x/y", percentages, IP + state) instead of fixed positions. Run with `--include-raw` the first time. A command that does not exist in the version becomes INFO; an output with data that nothing recognized becomes WARNING "unrecognized output".

**Changing commands** (types: `subscribers`, `pools`, `radius`, `license`, `ipv6`, `nat_pools`, `sessions`, `cards`; profiles: `huawei`, `juniper`, `huawei_cgnat`, `juniper_cgnat_spc3`, `juniper_cgnat_msmpc`):

```yaml
modules:
  bng:
    commands:
      huawei:
        radius: ["display radius-server configuration template radius-rede"]
      huawei_cgnat:
        nat_pools: ["display nat address-group"]
```

### Evaluation rules

**Subscribers**

| Situation | Severity |
|---|---|
| Drop since the previous run ≥ `drop_pct_critical` (30%) / `drop_pct_warning` (15%), with at least `drop_min_subscribers` (200) before | CRITICAL / WARNING — mass disconnection |
| Fewer subscribers than `min_subscribers` (if configured) | CRITICAL |
| Junos: sessions outside ACTIVE (INIT, CONFIGURED, TERMINATING) ≥ `stuck_pct_warning` (5%) | WARNING — slow RADIUS, full pool or stuck sessions |

**Pools, RADIUS and license**

| Situation | Severity |
|---|---|
| IP pool exhausted (100% or none free) | CRITICAL — new subscribers get no IP |
| IP pool ≥ `pool_critical` (90%) / `pool_warning` (80%) | CRITICAL / WARNING |
| All RADIUS servers of a group/profile down | CRITICAL — new authentications fail |
| Some RADIUS servers down | WARNING — group without redundancy |
| License (BAS users, `scale-subscriber`, CGN sessions...) ≥ `license_critical` (90%) / `license_warning` (80%) | CRITICAL / WARNING |

**Usage per domain** (Huawei; the device itself adds up the pools of each domain)

| Situation | Severity |
|---|---|
| Domain IPv4, IPv6 ND/RA or IPv6 PD exhausted, ≥ `pool_critical`/`ipv6_pool_critical` (90%) or ≥ `pool_warning`/`ipv6_pool_warning` (80%) | CRITICAL / WARNING |

| Pool, group, IPv6 prefix or domain matching `captive_pools` (default `suspens`, `debito`, `bloque`) | no capacity alarm (INFO above `pool_warning`); marked "(captive)". Subscribers in these domains (or addresses in use in these pools) show as **suspended/overdue** |
| RADIUS server down in a template no domain uses (`radius-server` in AAA) | INFO |
| Subscriber online in a domain from `unexpected_domains` (default `default0`, `default1`) | WARNING — user outside the right domain (delimiter, login on the CPE, AAA) |
| `ip-pool-group` used by a domain that does not exist or is empty | WARNING — the domain's subscribers get no IPv4 |

If a VRP version lists user by user in `display access-user` (more than 400 lines without the per-domain block), the output is ignored with INFO: turn off `domain_users`. `display current-configuration | include ip.pool` scans the whole configuration (~30 s on an NE40): the group members are kept in `state/bng_cache.json` and the command only runs again after `pool_group_cache_hours` (default 6). Pools of an `ip-pool-group` are used in sequence (the BNG exhausts one before moving to the next): a full pool with room in the group is INFO; the group is what alarms. Domains with the same pools (same numbers) show on a single row. To avoid alarming twice, the domain only alarms what the pool group (IPv4) or the IPv6 prefix does not already cover. The report also shows the online subscribers per domain (`display access-user`).

**IPv6** (runs together with `subscribers`/`pools`; `ipv6: false` turns it off)

| Situation | Severity |
|---|---|
| Drop of subscribers with IPv6 ≥ `ipv6_drop_pct_critical` (50%) / `ipv6_drop_pct_warning` (20%), with at least `ipv6_drop_min` (100) before | CRITICAL / WARNING — "only IPv6 dropped" when the total stayed stable (DHCPv6/PD, RA or IPv6 route; customers keep going over IPv4). If IPv4-only subscribers rose at the same time, the message says dual-stack subscribers are reconnecting without IPv6 |
| IPv6 dropped to zero with subscribers online | CRITICAL |
| IPv6 dropped along with the overall drop | INFO — the **Subscribers** alarm already covers it |
| **IPv6-only** subscribers (Huawei "IPv6 users", no IPv4) above `ipv6_only_max` (0; -1 turns it off) | WARNING — IPv4 delivery failing (IPv4/CGNAT pool, RADIUS or domain profile) |
| IPv4 + IPv6 + Dual-stack different from the total | INFO — stack label not recognized |
| Share with IPv6 below `ipv6_min_share` (default 0 = not checked) | WARNING |
| Global PD prefix missing from the BNG's IPv6 BGP table (with `ipv6_route_check: true`) | WARNING — the subscriber gets the prefix, but return traffic may not arrive |
| IPv6 pool/prefix (NA or PD) exhausted, ≥ `ipv6_pool_critical` (90%) / `ipv6_pool_warning` (80%) | CRITICAL / WARNING — new customers get no IPv6 prefix |

Huawei: the `display ipv6 pool`/`display ipv6 prefix` lists do not include usage; the toolkit queries `display ipv6 prefix NAME` for each listed prefix (up to `ipv6_max_prefixes`, 32; `ipv6_prefix_detail: false` turns it off; `ignore_pools` applies here). Capacity is the reported total, or free + in use (NE40 format validated), or — PD only — 2^(delegation − prefix) (a /40 delegating /56 = 65,536). Huawei: "with IPv6" = IPv6 + Dual-stack. Juniper: `show subscribers summary` does not split by stack, so it counts the DHCPv6 bindings (dual-stack IPoE and PD over PPPoE).

**CGNAT**

| Situation | Severity |
|---|---|
| NAT pool with public addresses ≥ `nat_pool_critical` (90%) / `nat_pool_warning` (80%) | CRITICAL / WARNING |
| NAT pool ports ≥ `nat_ports_critical` (90%) / `nat_ports_warning` (80%) | CRITICAL / WARNING — risk of translation failure |
| Service card/instance out of service | CRITICAL |
| Service card CPU ≥ `card_cpu_critical` (90%) / `card_cpu_warning` (80%) | CRITICAL / WARNING |
| NAT session drop ≥ `nat_sessions_drop_pct` (40%) since the previous run | CRITICAL |
| Zero NAT sessions with subscribers online | CRITICAL — CGNAT is not translating |

**History:** RADIUS servers and CGNAT service cards go into the history between runs (a RADIUS that went down, a card that disappeared become events in [`executive-report`](#13-executive-report--executive-drop-report), categories **RADIUS** and **CGNAT**). The total of subscribers and NAT sessions of each run is kept in `state/history.json` for the drop rule, and is also written as a metric to `state/events.jsonl`.

### Configuration

```yaml
# settings.yaml
modules:
  bng:
    checks: [subscribers, pools, radius, license, cgnat]
    subscribers: true              # default; false on the device = CGNAT only
    cgnat: false                   # default; true on the device (bng.cgnat) turns CGNAT on
    cgnat_card: spc3               # Juniper: spc3 | msmpc
    drop_pct_warning: 15
    drop_pct_critical: 30
    drop_min_subscribers: 200
    min_subscribers: 0
    stuck_pct_warning: 5
    ipv6: true                     # IPv6 commands and rules
    ipv6_drop_pct_warning: 20
    ipv6_drop_pct_critical: 50
    ipv6_drop_min: 100
    ipv6_min_share: 0              # minimum % of subscribers with IPv6 (0 = not checked)
    ipv6_only_max: 0               # IPv6-only subscribers above this = WARNING (-1 turns it off)
    domain_users: true             # Huawei: online per domain (display access-user)
    pool_group_cache_hours: 6      # Huawei: reuses the ip-pool-group members for N hours (0 = always reads)
    captive_pools: [suspens, debito, bloque]   # regex: suspension pools/domains (no alarm)
    unexpected_domains: [default0, default1]   # subscriber online here = WARNING
    ipv6_pool_warning: 80
    ipv6_pool_critical: 90
    ipv6_prefix_detail: true       # Huawei: queries the usage of each prefix (display ipv6 prefix NAME)
    ipv6_max_prefixes: 32
    ipv6_pool_detail: true         # Huawei: display ipv6 pool NAME (prefix of each pool)
    ipv6_route_check: false        # Huawei: a public PD must be in the BNG's IPv6 BGP
    ipv6_route_cmd: "display bgp ipv6 routing-table {address} {length}"
    pool_warning: 80
    pool_critical: 90
    license_warning: 80
    license_critical: 90
    nat_pool_warning: 80
    nat_pool_critical: 90
    nat_ports_warning: 80
    nat_ports_critical: 90
    card_cpu_warning: 80
    card_cpu_critical: 90
    nat_sessions_drop_pct: 40
    ignore_pools: []               # regex (IP or NAT pools)
    pool_group_auto: true          # groups pools by name without the numeric suffix (pool-x-01 + pool-x-02 → pool-x)
    pool_group_domain: true        # reads from the configuration: Huawei domain → pools; Juniper chained pools (link)
    pool_groups: {}                # explicit groups: {name: [regex, ...]} — priority over the automatic ones
    commands: {}
```

**Pools of the same domain.** A subscriber only goes without an IP when *all* pools of the domain run out. So pools
are also evaluated as a group (capacity, usage and free added up):

- Group above the limit → group warning/critical.
- Individual pool critical or exhausted, but the group has room → **warning** on the pool (not critical), with the suggestion
  to check the order in which the domain uses the pools.
- Group without room → the individual pool stays critical.

How groups are formed, in order of priority:

1. **Configured** (`pool_groups`) — always apply.
2. **From the device configuration** (turn off with `pool_group_domain: false`):
   - **Huawei — domain:** reads the AAA configuration (`domain X` → `ip-pool Y`) and joins the pools of each domain. Domains
     that use exactly the same pools become a single group (e.g. `pppoe-rede, pppoe-empresas`). A domain with a single pool
     does not become a group. `| exclude cipher` removes from the output the lines with `local-user` passwords.
   - **Juniper — chained pools (`link`):** `pool A link B` and `pool B link C` form the chain `A → B → C`, which becomes
     a group named after the first pool (lines can come out of order and with gaps). In a chain, filling the
     pools in sequence is normal operation: **the chain is what alarms** (added usage), and full pools show
     only as INFO. In the report, the chain's pools are collapsed into an expandable row. Without `link`, nothing changes.
   - These configuration outputs are never attached to the report.
3. **By name** (`pool_group_auto`) — pools with the same name and a different numeric suffix. It stays off on
   devices with `link` chains: there the link defines the groups.

When neither the configuration nor the names solve it, declare the groups in
`config/settings.yaml` (under `modules: bng:`) or on the device, under `bng:`:

```yaml
bng:
  pool_groups:
    pppoe-cgnat: ["^pool-cgnat-pppoe-"]
    ipoe: ["^ipoe-", "^dhcp-pub$"]
```

**Disabled addresses.** On Huawei, `Disable` (addresses blocked in the pool) is subtracted from the capacity: usage and
free reflect only what can be handed out. The device's `Ratio` uses the gross total, so it may differ.

**Unrecognized output.** When a command returns something the parser does not understand, the report already attaches the raw output
of that command (up to 150 lines) to the device itself — no need to run again with `--include-raw`. It also applies to
the `gpon`, `environment` and `system` modules.

All keys can also go on the device (`bng:` in the inventory), for example `min_subscribers: 5000` on a large BNG or `pool_warning: 70` on a tight pool.

### HTML report

- **Cards:** devices OK, unreachable, online subscribers (with the change since the previous run), subscribers with IPv6 (% of the total), IPv6 pools with problems, subscribers per type (PPPoE, IPoE, DHCP, L2TP), pools with problems, RADIUS servers down, NAT sessions and NAT pools with problems.
- **Overview per device:** role (BNG, CGNAT or both), subscribers and change, subscribers with IPv6, worst IP pool, RADIUS up/total, highest license usage, NAT sessions and worst NAT pool.
- **Per device:** subscribers per type, state and stack (IPv4 / IPv6 / Dual-stack), IPv6 pools (NA / PD), pool groups (same domain), IP pools (group, total, disabled, in use, free), RADIUS servers per group, licenses, NAT pools (addresses and ports), service cards (sessions, CPU, memory).

### Variations

```bash
noc-toolkit bng -r bng                          # all BNGs
noc-toolkit bng -r bng -r cgnat --open          # BNGs and dedicated CGNATs
noc-toolkit bng -d BNG-MX-01 -C subscribers     # subscribers only (fast)
noc-toolkit bng -r bng -C radius                # RADIUS only
noc-toolkit bng -r bng -C ipv6                  # IPv6 only (subscribers and pools)
noc-toolkit bng -r bng --cgnat -C cgnat         # CGNAT only, including where the inventory does not enable it
noc-toolkit bng -p huawei_ne --include-raw      # Huawei with raw outputs (validation)
noc-toolkit bng --demo --open                   # sample
```

---

## 12. `cgnat` — CGNAT Health Check (A10, Juniper SRX, Hillstone, F5)

Checks **dedicated CGNAT devices**: **A10 Thunder CGN** (ACOS), **Juniper SRX**, **Hillstone** (StoneOS) and **F5 BIG-IP** with CGNAT. Covers **dynamic NAT** (PAT/NAPT and PBA — port block allocated on demand) and **fixed NAT** (deterministic / Fixed-NAT / static — each subscriber has a precomputed port block): port and IP usage of the pools, translation failures, subscribers at the port limit, overflow pool usage, sessions and high availability.

CGNAT on a router card (Huawei CGN/VSU, Juniper MX with MS-MPC/SPC3) stays in the [`bng`](#11-bng--bng-health-check-with-and-without-cgnat) module.

```
noc-toolkit cgnat [filters] [-C CHECK ...] [-w N] [-o DIR] [--json] [--include-raw] [--open]
                  [--dry-run] [--demo] [--no-history] [-q]
```

| Option | Description | Default |
|---|---|---|
| *filters* | See [section 3](#3-device-selection-filters) (e.g. `-r cgnat`, `-p a10`) | all A10, Hillstone, F5 and Juniper SRX |
| `-C`, `--check CHECK` | Checks only these items (repeatable): `pools`, `counters`, `sessions`, `ha` | all |
| `-w`, `--workers N` | Simultaneous SSH connections | `general.workers` (10) |
| `-o`, `--output-dir DIR` | Reports folder | `general.output_dir` (`reports`) |
| `--json` | Also exports JSON | off |
| `--pdf` | Also generates the PDF (A4 landscape, light theme, devices expanded) with headless Chromium/Chrome — see [`executive-report`](#13-executive-report--executive-drop-report) | off |
| `--pdf-only-problems` | PDF with only the WARNING/CRITICAL devices in the details (summary and issues complete; implies `--pdf`) — for attaching to tickets | off |
| `--pdf-title` | Title at the top of the PDF, e.g. `"Ticket 12345 - Carrier X"` — up to 50 characters, without `< > : " / \ \| ? *` (implies `--pdf`) | — |
| `--include-raw` | Includes the raw outputs in the report | off |
| `--open` | Opens the report in the browser | off |
| `--dry-run` | Lists targets and commands without connecting | off |
| `--demo` | Sample data: 6 devices (2 A10 — one with Fixed-NAT and another without an HA peer —, SRX cluster with a PBA pool and DetNAT, Hillstone, F5 with PBA and deterministic pools, 1 unreachable) | off |
| `--no-history` | Does not compare with the previous run (counter increase, failover) nor write the history | writing on |
| `-q`, `--quiet` | No progress on the terminal | off |

### Platforms in the inventory

| Device | `platform` | Netmiko driver |
|---|---|---|
| A10 Thunder CGN (ACOS) | `a10` (aliases `acos`, `thunder`) | `a10` |
| Juniper SRX | `juniper_srx` or `juniper` + `series: srx` (alias `srx`) | `juniper_junos` |
| Hillstone SG / X-Series (StoneOS) | `hillstone` (alias `stoneos`) | `hillstone_stoneos` |
| F5 BIG-IP with CGNAT | `f5` (aliases `bigip`, `big-ip`) | `f5_tmsh` |

The SRX also receives the modules that already handle Juniper (`bgp`, `ospf-mpls`, `system`, `environment`). A10, Hillstone and F5 only receive `cgnat`. On F5, the user can land directly in `tmsh` or in bash (the toolkit enters with `tmsh -q`). Paging is answered while reading: no preference (`modify cli preference`) is changed on the account.

**A10:** after login, the own driver (`A10AcosSSH`) enters privileged mode with `enable` and answers a **blank** password (ACOS default), required for the `show` commands. If the device requires an enable password, set it in the credential profile with `enable_password_env: NOC_A10_ENABLE_PASSWORD` (variable in `.env`) or `enable_password: login` (the same as the login); without that — or with the variable missing/empty — enable is sent **blank**. With command authorization through TACACS, the A10 may refuse the first request ("% Command authorization failed"): the driver waits up to 40 s and tries `enable` up to 3 times; a `show` refused that way is repeated once. If TACACS always refuses, the report says "command not authorized (TACACS)": allow `enable` and the `show` commands for the toolkit user. The A10 accepts the password only through *keyboard-interactive* and **discards the first authentication request of each connection** (takes ~15 s and refuses, any method). So, on A10s, the toolkit does what the terminal's `ssh` does: sends the `none` request first (only asks for the accepted methods), then keyboard-interactive, and waits up to 30 s for authentication. On other platforms, keyboard-interactive only kicks in if the password is refused. `ssh.keyboard_interactive: first` applies the A10 order to all; `false` turns it off.

### Dynamic NAT × fixed NAT

| | Dynamic NAT (PAT, PBA) | Fixed NAT (deterministic, Fixed-NAT, static) |
|---|---|---|
| How it works | ports or blocks allocated on demand, from the common pool | each subscriber has a block computed from the inside IP |
| What runs out | the **pool** (free ports or blocks) | the **subscriber's block** |
| Main alarm | pool port/block usage and port-unavailable failures | increase of "port unavailable" / "quota exceeded" and overflow pool usage |
| What to do | more IPs in the pool, smaller block, shorter timeout | more ports per subscriber (`ports-per-user` / `block-size`), overflow pool |

How the module finds out the type of each pool:

- **A10:** pools from `show cgnv6 nat pool statistics` and counters from `show cgnv6 lsn statistics` are dynamic; those from `show cgnv6 fixed-nat statistics` are fixed NAT. Without Fixed-NAT configured, that command fails and the report only records a note.
- **SRX:** a pool with `Deterministic`/`Determ host range` is fixed NAT; with `Port block size` it is PBA; without a block it is PAT. Each rule's failures go to the pool of the rule's action.
- **Hillstone:** the SNAT rule mode (`static`/fixed port = fixed; `dynamicport` = PAT).
- **F5:** the pool `mode` in `show running-config ltm lsn-pool one-line` (`deterministic` = fixed; `pba` or `napt` = dynamic). The members give the total of IPs, and with `block-size` the module computes the PBA block capacity.

### Commands run

| Data | A10 | Juniper SRX | Hillstone | F5 (tmsh) |
|---|---|---|---|---|
| Pools | `show cgnv6 nat pool statistics` ⚠ | `show security nat source pool all` ⚠ | `show snat resource` ⚠ | `show ltm lsn-pool raw` + `show running-config ltm lsn-pool one-line` ⚠ |
| Counters | `show cgnv6 lsn statistics`, `show cgnv6 fixed-nat statistics` ⚠ | `show security nat source rule all` ⚠ | — | `show ltm lsn-pool failure-cause` ⚠ |
| Sessions | `show session brief` ⚠ | `show security flow session summary` ⚠ | `show session generic` ⚠ | — (active translations per pool) |
| High availability | `show vrrp-a` ⚠ | `show chassis cluster status` ⚠ | `show ha group 0` ⚠ | `show sys failover` ⚠ |
| Fixed NAT configuration | `show running-config \| include fixed-nat` (`config` check) ⚠ | — | — | — |
| L3V partitions | `show partition` (validated: TH3350 without partitions) + `active-partition NAME` and the commands above in each partition ⚠ | — | — | — |

**A10 partitions (L3V):** after the commands in `shared`, the toolkit lists the partitions (`show partition`) and, in the same SSH session, enters each one with `active-partition NAME` and repeats the checks (pools, counters, sessions and HA). `active-partition` only switches the CLI context — it does not change configuration; it is the only non-`show` command accepted, and only for A10 with a valid partition name. In the report, partition items show with the `PARTITION/` prefix (e.g. `cgn-corp/pool-corp`, `HA cgn-res/vrid 0`), there is the **Partitions (L3V)** table per device, and the counters go into the history per partition. A partition without access (missing or without permission for the user) becomes WARNING "Partition NAME" and collection continues in the others. The toolkit user needs permission for `active-partition` (on TACACS, allow the command; with a local user, a profile with access to the partitions).

⚠ Commands taken from the vendors' documentation. The output formats **have not yet been validated on a real device**. When an output is not recognized, the report attaches the raw output: send it to adjust the parser. To change a command, use `modules.cgnat.commands` (e.g. `{a10: {sessions: ["show session"]}}`).

### Evaluation rules

| Item | Rule | Severity |
|---|---|---|
| Dynamic NAT pool | port/block usage ≥ `pool_ports_warning` / `pool_ports_critical` (80/90%) | warning / critical |
| Dynamic NAT pool without port data | IP usage ≥ `pool_ips_warning` / `pool_ips_critical` (90/100%) | warning / critical |
| Fixed NAT pool | no usage alarm — evaluated by the counters | info |
| **A10 — TCP or UDP port failure** (`port_fail_protocols`) | % of failed port requests (unavailable ÷ allocated + unavailable) in the period since the previous run — on the 1st reading, the cumulative — **above** `port_fail_pct_critical` (15%), fixed or dynamic. For these protocols, the absolute increase of "NAT Port Unavailable" no longer alarms | critical |
| Translation failures / port unavailable (dynamic; on A10, only the protocols outside `port_fail_protocols`) | increase ≥ `failures_warning` (1) / `failures_critical` (1000) since the previous run | warning / critical |
| Port unavailable / quota exceeded (fixed NAT) | same failure limit — **subscriber exceeding the fixed block** | warning / critical |
| Subscribers at the port limit (quota, dynamic) | increase ≥ `limit_warning` / `limit_critical` (100/5000) | warning / critical |
| Subscribers at the limit now (F5 "Active Clients Reached Limit") | current value ≥ `limit_warning` / `limit_critical` | warning / critical |
| Overflow pool (F5 backup members, SRX burst) | increase ≥ `reserve_warning` (1) — fixed blocks not enough | warning |
| Sessions | usage ≥ `sessions_warning` / `sessions_critical` (80/90%); session creation failures increased | warning / critical |
| HA | this device or the peer outside active/standby (lost, disabled, offline...) | critical |
| HA | peer not visible (A10, SRX, Hillstone) or monitoring failure (SRX) | warning |
| HA | state changed or the failover count increased since the previous run | warning |

Counters are **cumulative** on the device. So the module keeps each run's reading in `state/history.json` and alarms on the **increase** since the previous one. On the first run, the report shows "1st reading". If the counter decreases (cleared or device restarted), it counts from zero. On F5, the `failure-cause` causes (e.g. "No free port blocks available", "LSN pick took too long") go into the message.

### Configuration

```yaml
modules:
  cgnat:
    checks: [pools, counters, sessions, ha, config]
    pool_ports_warning: 80
    pool_ports_critical: 90
    pool_ips_warning: 90
    pool_ips_critical: 100
    sessions_warning: 80
    sessions_critical: 90
    failures_warning: 1            # increase in failures since the previous run
    failures_critical: 1000
    limit_warning: 100             # subscribers at the port limit (quota)
    limit_critical: 5000
    reserve_warning: 1             # translations in the overflow pool (fixed NAT)
    ports_per_ip: 64512            # A10: ports per public IP (1024-65535)
    ignore_pools: []               # regex
    commands: {}                   # {a10: {pools: [...]}, juniper: {...}, hillstone: {...}, f5: {...}}
    port_fail_pct_critical: 15     # A10: port failure % above this = CRITICAL
    port_fail_protocols: [TCP, UDP]
    partitions: true               # A10: also checks inside the L3V partitions
    partition_include: []          # regex: only these partitions (empty = all)
    partition_exclude: []          # regex: ignored partitions
    max_partitions: 32
```

The same keys can go on the device, under `cgnat:`, in `inventory/devices.yaml`.

### HTML report

- **Cards:** devices OK, unreachable, dynamic NAT pools with problems (and the highest usage), fixed NAT pools, port failures on dynamic NAT and subscribers exceeding their block on fixed NAT (since the previous run), translations in the overflow pool, sessions and HA groups with problems.
- **Overview per device:** NAT types, worst dynamic pool, failures in the period, session usage and HA state.
- **Port and session allocation (A10):** per NAT type and resource (TCP, UDP, ICMP and **Sessions** — new sessions refused by the subscriber quota: "Sessions User Quota Exceeded" ÷ (sessions created + refused)), allocated ports and "port unavailable" cumulative and in the period since the previous run, and the **% of failed port requests** (unavailable ÷ allocated + unavailable; validated on the TH3350). The period % also goes into the message of the "NAT Port Unavailable" alarms and into the history (`port_fail` metric) and the executive report (section "CGNAT — port allocation failures": attention ≥ 5%, critical ≥ 15%, rising ≥ 3 points in the period).
- **Fixed NAT — configuration (A10):** each `cgnv6 fixed-nat` rule with inside range, inside IPs, NAT range, NAT IPs, subscribers per NAT IP and **ports per subscriber** (configured `ports-per-user` or, without it, ⌊`ports_per_ip` × NAT IPs ÷ inside IPs⌋), with the total of NAT IPs configured × in use and the active subscribers ("Active Subscribers Added − Removed").
- **Fixed NAT — ports-per-subscriber simulation (A10):** for the current ports and ×2, ×4, ×8 (in each rule, up to `ports_per_ip`), how many NAT IPs would be needed for the whole inside range and for the currently active subscribers, and how many more than those configured. It does not predict the failure % — that depends on how many ports each subscriber uses; after a change, the % trend in the executive report shows the effect.
- **Per device:** high availability (local state, peer, failovers), A10 L3V partitions (worst pool, sessions and HA of each partition), sessions, pools (NAT type, mode, IPs, ports or blocks, usage, subscribers, detail) and counters (type, NAT, pool, cumulative, change and explanation).

**History and executive report:** HA groups go into the history between runs (an HA that went down becomes an event in `executive-report`). The port usage of the dynamic NAT pools is written as a metric and shows in the "IP pool capacity" section of the executive report (type "CGNAT ports"), with the exhaustion forecast.

### Variations

```bash
noc-toolkit cgnat                                # all dedicated CGNATs
noc-toolkit cgnat -p a10 --open                  # A10 only
noc-toolkit cgnat -p juniper_srx -C ha           # SRX HA only
noc-toolkit cgnat -r cgnat -C counters           # failures and limits only (fast)
noc-toolkit cgnat -p f5 --include-raw            # F5 with raw outputs (validation)
noc-toolkit cgnat --demo --open                  # sample
```

---

## 13. `executive-report` — executive drop report

Consolidates the event log (`state/events.jsonl`, written by `bgp`, `ospf-mpls`, `system`, `environment`, `gpon` and `bng`) into a management report: how many drops happened in the period, when, on what, on which devices and which objects recur, plus the **CPU and disk trend**, the **Rx evolution per link**, the **online subscribers per BNG** and the **IP pool capacity**. It does not touch the network.

```
noc-toolkit executive-report [--days N | --since YYYY-MM-DD] [--until YYYY-MM-DD] [-m MODULE ...]
                             [-o DIR] [--json] [--pdf] [--pdf-title TEXT] [--open] [--demo]
```

| Option | Description | Default |
|---|---|---|
| `--days N` | Period in days up to today (inclusive) | 7 |
| `--since YYYY-MM-DD` | Start of the period; replaces `--days` | — |
| `--until YYYY-MM-DD` | End of the period | today |
| `-m`, `--module MODULE` | Only events from these modules (repeatable): `bgp`, `ospf-mpls`, `system`, `environment`, `gpon`, `bng` | all |
| `-o`, `--output-dir DIR` | Report folder | `general.output_dir` (`reports`) |
| `--json` | Also exports the aggregated data as JSON | off |
| `--pdf` | Also generates the PDF (A4 landscape, light theme, ready to attach to an e-mail) with headless Chromium/Chrome — `sudo apt install chromium`, or set the executable in `general.pdf_browser` | off |
| `--pdf-title` | Title at the top of the PDF, e.g. `"Ticket 12345 - Carrier X"` — up to 50 characters, without `< > : " / \ \| ? *` (implies `--pdf`) | — |
| `--open` | Opens the report in the browser | off |
| `--demo` | Uses 14 days of sample events | off |

### What counts as a drop

| Event | Origin |
|---|---|
| **went down** | Object was up and is now down |
| **went down and came back** | Uptime shorter than the interval since the last check |
| **new drops** | Flap counter increased (counts the increment) |
| **disappeared** | An up object vanished from the output |
| **unreachable** | Device did not respond (SSH) |

*Recovered*, *reachable* and the runs show in the event list, but do not add to the drops.

### Report content

- **Indicators:** total drops with the change over the previous period of the same length, affected objects, affected devices, recurring objects and checks run.
- **Drops per day:** bar chart (hover to see the value; "See data" shows the table).
- **Per category** (BGP, OSPF, IS-IS, LDP, TE, SR-TE, VPLS, VPWS, EVPN...), **per event type** and **top 10 devices**.
- **Recurring:** objects with 2 or more drops in the period (up to 15).
- **Resource trend (`system` module):** daily CPU and disk charts with the **maximum** (the busiest device of the day) and the network **average**, the critical-limit line, and a table per device with current value, maximum, change in the period, a mini evolution chart and, for disk, the **forecast of when it reaches 90%** (linear regression of the daily values). Shows when there are `system` runs in the period.
- **CPU peaks (≥ limit):** per device, how many CPU readings from `cpu_peak_threshold` up (default: `cpu_critical`, 90%) happened in the period, the highest, the most frequent time and the latest readings with weekday, date and time; plus a chart per hour of the day and the count per weekday. Two sources: the **peak** recorded by the device (Huawei `Max`, at its own clock time, counted once even if it shows in several runs) and the toolkit's high-usage **readings** (run time; within 15 min of a peak on the same device it counts as the same event). A device with 3+ readings and half or more at the same hour is marked as a **pattern**. Huawei's "Max" only keeps the highest value since the last reset: smaller peaks in the middle of the period only count if they coincide with a `system` run. The peak is written to the history from v0.46.0 on.
  - **Peaks × drops:** each reading gets the `↯` tag of the drops on the same device (BGP, OSPF, IS-IS, LDP, TE, VPWS...) at the same time. "Went down and came back" has the time estimated from the uptime (`at`) and matches within **15 min** of the peak (solid tag); "went down" and "new drop" only know they happened between the previous check and the current one (`window_from` → `ts`) and match when that window is up to **2h** (dashed tag). The peak time comes from the device clock and the drop time from the server: keep NTP up to date. The "Readings" column shows how many peaks had a drop at the same time. Drops written before v0.47.0 have no window and do not match.
- **BGP peers that always drop at the same time:** per peer (device + session), the time of day with the most drops within ±45 min; shows with 3+ drops at that time and at least half of the peer's drops. Shows the typical time (median), how many drops at that time and in total, the weekdays, the occurrences and whether there was a **CPU peak** on the device within 15 min — without a peak, the cause tends to be on the other side. The drop time comes from the session's "Up/Down": "went down and came back" from the return, and from v0.48.0 on also "went down" (session still down: Up/Down = time since the drop); without it, it uses the middle of the window between checks up to 2h ("approx.").
- **Standardization — BGP peers and interfaces without description (`bgp` and `environment` modules):** current total of BGP peers without description and active interfaces without description, with the change in the period (**falling**, **rising**, **stable**), how many devices were cleared, the **week by week** table (value at the end of each week and Δ to the previous one; an incomplete week marked as partial) and up to 15 devices with the most pending items (start, current, Δ and mini chart). Each device counts by its latest reading up to that day — devices that did not run on a day keep the previous value — so a run filtered by tag does not look like a drop. The count is written to the history (`values.nodesc`) from v0.51.0 on, only when the description was actually checked.
- **What uses the CPU when it is high:** per device, how many readings with CPU above `cpu_warning` brought the top consumers (written to the history as `cpu_top` from v0.47.0 on), the service that was 1st most often and the 5 most frequent with the average usage.
- **Rx evolution per link (`environment` and `gpon` modules):** worst daily Rx of each optic with light and median ONU Rx of each PON. For each link: Rx at the start and now, change (dB), trend (dB/day, linear regression), margin to the limit and **in how many days it reaches the limit** at the current pace. States: **at alarm** (already past the limit), **attention** (reaches it within 30 days or margin < 2 dB), **degrading** (dropped 1 dB or more in the period, or worsening by 0.1 dB/day) and **stable**. A chart shows the 5 most critical links. The limit is the optical module's own low alarm or, for PONs, `onu_rx_warning`. This catches degrading fiber/connectors **before** they fail.
- **Online subscribers per BNG (`bng` module):** daily peak of subscribers on each BNG, with the current peak, change in the period (absolute and %), **subscriber license** (Huawei "BAS user"/`LME0BASUSR`, Junos `scale-subscriber`), license usage, **in how many days it reaches the limit** (daily peak trend) and **largest drop between two consecutive checks** (with time). States, by priority: **at the limit** (the peak reached the license — new subscribers refused), **drop** (the peak fell 10% or more in the period), **unstable** (fell 30% or more between two checks, even if it recovered — RADIUS, uplink or a restart dropping sessions), **license** (80% or more of the license, or reaches the limit within 60 days — a lead time meant for purchasing), **growing** (rose 5% or more) and **stable**. **With IPv6** column: share of subscribers with IPv6 in the latest reading and the change in the period in percentage points (a drop of 5 p.p. or more highlighted — DHCPv6/PD or RA). It needs `bng` to run with the `license` check (default). It sits right above the pool capacity, to see whether the growth fits the addresses.
- **IP pool capacity (`bng` module):** highest daily usage of each pool group (same domain, added up) and of each pool outside a group, excluding disabled addresses. For each: usage at the start and now, change (percentage points), trend (points/day, linear regression), free and **in how many days it runs out** at the current pace. States: **exhausted**, **critical** (≥ 90%), **attention** (≥ 80% or runs out within 30 days), **growing** (rose 5 points or more in the period, or 0.5 point/day) and **stable**. A chart shows the 5 most concerning.
- **Latest checks** and the **event list** (up to 300, with a filter).

The report is only as complete as the check frequency: run `bgp`, `ospf-mpls`, `system`, `environment` and `gpon` regularly (e.g. at the start of each shift) so drops between runs are captured.

### Variations

```bash
noc-toolkit executive-report --open                       # last 7 days
noc-toolkit executive-report --days 30 --json             # month, with JSON
noc-toolkit executive-report --days 7 --pdf               # week, with a PDF for e-mail
noc-toolkit executive-report --since 2026-11-01 --until 2026-11-30
noc-toolkit executive-report -m bgp --days 7              # BGP only
noc-toolkit executive-report -m ospf-mpls -m bgp -o /srv/relatorios
noc-toolkit executive-report --demo --open                # sample
```

Generated file: `reports/executivo_quedas_<start>-<end>_<date-time>.html` (and `.json` with `--json`, `.pdf` with `--pdf`). The PDF always comes out in the light theme, A4 landscape, without the "See data" tables (the charts already show the values); if no Chromium/Chrome is found, the HTML is generated and the command ends with an error explaining how to install it.

---

## 14. `inventory-import` — build the inventory from a TXT

Creates or updates `devices.yaml` from a text file (TXT/CSV) or an **Excel `.xlsx` spreadsheet** (1st sheet) with one line per device: **name, IP, platform, group, site, SSH port, tags, credential and jump host**. The port is written on each device (`port:`) and is the one all modules use for the SSH connection. **Tags** are marks to run the checks only on those devices (`-t TAG`) — for example the ones with a specific password or in a region.

```
noc-toolkit inventory-import FILE [--dry-run] [--no-backup] [--only-new] [--replace-tags] [--no-normalize-tags] [--skip-invalid]
                                  [--default-port N] [--delimiter auto|;|,|||tab|space] [--columns LIST] [--jump-host NAME]
```

| Option | Description | Default |
|---|---|---|
| `ARQUIVO` | Input TXT file | — |
| `--dry-run` | Shows what would change and the resulting YAML, without writing | off |
| `--no-backup` | Does not create `devices.yaml.bak-<date>` | backup on |
| `--only-new` | Only adds; devices already registered are not changed (tag-only lines still apply) | off |
| `--replace-tags` | On devices already registered, replaces the tags with those from the file | off (the file's tags are **added** to the existing ones) |
| `--no-normalize-tags` | Writes the tags exactly as they are in the file | off (standard spelling: lowercase, `_`, `.` and space become `-` — `Regiao_Sul` → `regiao-sul`, with a warning) |
| `--skip-invalid` | Imports the valid lines even if there are lines with errors | off (any error cancels the write) |
| `--map-tag OLD=NEW` | Replaces a tag from the file with one that already exists in the inventory, only in this import (repeat for several) | — |
| `--columns LIST` | What each column is, in order, comma-separated: `nome`, `ip`, `plataforma`, `grupo`, `site`, `porta`, `funcao`, `tags`, `credencial`, `jump_host` or `-` (ignore). A 1st line with titles that match the fields is skipped. E.g. `--columns ip,nome,plataforma,-,tags` | header or default order |
| `--jump-host NAME` | Jump host (from `jump_hosts` in `settings.yaml`) written on lines without the `jump_host` column filled in — including those that only update a device already registered; `direto` = no jump host. A name that does not exist = error, nothing is written | — (the group's/default applies) |
| `--default-port N` | SSH port for lines without a port | 22 |
| `--delimiter SEP` | Column separator | detects: `;`, tab, `\|`, `,` or spaces |
| `--no-hostkeys` | Does not fetch the SSH host keys of the imported devices after writing (see `hostkeys`) | fetches, if `ssh.auto_hostkeys` |

The target inventory is the one from the global `--inventory` option (default `inventory/devices.yaml`); if it does not exist, it is created (permission 640).

### File format

```text
# nome          ip             plataforma        grupo    site             porta   tags                      credencial
BORDA-HW-01     10.255.0.1     huawei_ne         borda    Matriz           22      senha-legada+regiao-sul   legado
BORDA-JN-01     10.255.0.11    juniper_mx        borda    Matriz           2222
PE-XR-01        10.255.0.31    cisco_xr          pe       "Filial Sul"     22
SW-ACESSO-07    10.40.0.7      huawei_s          acesso   -                22022
OLT-NORTE-01    10.30.0.2      zte_c300          olt      "Filial Norte"
```

- **Default column order:** name, ip, platform, group, site, port, tags, credential (the last two optional).
- **Tags:** one or more marks in the same column, separated by `+`, `,` or space (with space, in quotes): `senha-legada+regiao-sul`. Letters, numbers, `-`, `_`, `.` and `:`. Written in the **standard spelling** (lowercase; `_`, `.` and space become `-`), so variations like `Regiao_Sul` × `regiao-sul` do not appear; a tag that already exists in another spelling is not duplicated. Case-insensitive filter.
- **Credential:** profile name in `credentials` of `settings.yaml` (`check-config` warns if it does not exist).
- **Optional header:** if the 1st line has the titles, the order comes from it (e.g. `IP;Nome;Porta;Plataforma;Site;Grupo`). Accepted titles: `nome`/`name`/`hostname`, `ip`/`host`/`endereco`, `plataforma`/`platform`, `grupo`/`group`, `site`/`pop`, `porta`/`port`/`porta_ssh`, `tags`/`marcacao`, `credencial`/`credential` and `funcao`/`role`.
- **Separators:** `;`, tab, `|`, `,` or spaces. With spaces, values with a space go in quotes (`"Filial Norte"`). Exporting a spreadsheet as CSV with `;` works directly.
- **Empty values:** group, site, port, tags and credential can be empty or `-`.
- **Without the port column:** without a header, a line `nome ip plataforma grupo site tags [credencial]` is also accepted —
  the 6th value that is not a number and has letters becomes tags, the port stays the default (22) and the preview warns which lines.
- **New tags** are created on the spot (there is no prior tag registry); afterwards they show in the panel's tag selector.
  The output (and the panel preview) lists the new tags with how many devices and warns with **≈** when one is similar
  to an existing one (`regiaosul` ≈ `regiao-sul`) — fix the file before writing.
- **Replacing a new tag with an existing one:** in the panel preview, each new tag similar to an existing one has the button
  **Use <existing> instead of <new>** — it asks for confirmation, applies only to this import (the file does not change), can
  be undone before importing and is recorded in the Audit log. On the CLI: `--map-tag regiaosul=regiao-sul` (the target tag
  must exist in the inventory; the output suggests the command for similar ones).
- **`.xlsx` spreadsheet:** read directly (1st sheet; formulas by their computed value; up to 5 MB). Old `.xls` is not: save as
  `.xlsx` or CSV.
- **In the panel** (Devices → Device management → Import), the preview shows each column with 3 sample values and a list to
  pick what it is (or "ignore") — useful for spreadsheets with their own titles ("Modelo", "Etiquetas") or another
  order. Check whether the 1st line is a header and click **Apply**.

### Tagging devices already registered (by hand or by a previous import)

To only tag devices that are already in the inventory, the name and the tag are enough — empty IP and platform. Nothing else on the
device is changed (comments and manual fields stay as they are):

```text
nome;tags;credencial
BORDA-HW-01;senha-legada;legado
SW-ACESSO-07;regiao-sul;
```

or in the positional format, with `-` in the columns that do not change: `SW-ACESSO-07 - - - - - regiao-sul`.
Tags are **added** to those the device already has (`--replace-tags` replaces them). A name that is not in the inventory is
listed as "not registered" and ignored — to register it, give the IP and platform.
- Blank lines and lines starting with `#` are ignored; UTF-8 with or without BOM. A file that is not UTF-8 is read as Windows-1252 — Excel's "CSV (comma delimited)" in Portuguese — with a warning, and accents are preserved.
- **Spreadsheet CSV:** with a `;`, `,`, `|` or tab separator, quotes are respected: `"Filial, Norte"` and `"regiao-sul,senha-nova"` stay in a single cell (with `,` as separator, several tags go in quotes or with `+`).
- **Platforms:** the same as the inventory (see `-p` in [section 3](#3-device-selection-filters)), including with a series: `huawei_ne`, `huawei_s`, `huawei_olt`, `juniper_mx`, `zte_c600`, `datacom_olt`...

Templates: `inventory/devices.example.txt` (text) and `inventory/devices.example.csv` (spreadsheet: `nome;ip;plataforma;grupo;site;porta;tags;credencial`). Copies in `inventory/*.txt` and `inventory/*.csv` stay out of git.

### Validation

| Check | Result |
|---|---|
| Name missing; IP or platform missing (only one of the two); name with a space or an invalid character; name repeated in the file | line error |
| Tag or credential profile with an invalid character; line with only the name, with nothing to tag | line error |
| Invalid IP (IPv4/IPv6) or invalid hostname | line error |
| Unknown platform or series | line error |
| Port outside 1–65535 or not numeric | line error |
| Same IP:port on two names | warning |
| Extra columns | warning (ignored) |

With any error, **nothing is written** and the command exits with code 3, unless `--skip-invalid` is used. The written file is still validated by the same loader used in the checks.

### How it merges with the existing inventory

- **New device** (name does not exist): added to the end of `devices`, with `name`, `host`, `platform`, `port`, `group` and `site` (and `role`/`tags`/`credential` if they come in the file).
- **Existing device** (same name, case-insensitive): updates only the TXT fields that changed (`host`, `platform`, `port`, `group`, `site`...); manual fields (`credential`, `bgp`, `ospf`, `gpon`, `system`...) and comments are kept. A new field goes in its logical place (e.g. `port` right after `platform`).
- **A group that does not exist** in `groups`: it is created with `role` and `tags` equal to the group name (adjust later if you want).
- Inventory devices that are **not** in the TXT are not removed.
- Running again with the same file changes nothing (idempotent). Atomic write, with backup.

Terminal result: `+` added, `~` updated (with before → after), `=` unchanged.

### SSH port

The port comes from `port:` on the device; without it, from the group or from `defaults.port` (22). All modules and the `*-discover` commands connect on that port. In the modules' `--dry-run`, devices outside 22 show as `IP:port`. A port outside 1–65535 in the inventory is refused when loading.

### Variations

```bash
noc-toolkit inventory-import inventory/equipamentos.txt --dry-run      # preview
noc-toolkit inventory-import inventory/equipamentos.txt                # write (with backup)
noc-toolkit inventory-import planilha.csv --delimiter ";"              # CSV exported from Excel
noc-toolkit inventory-import olts.txt --default-port 2222              # different default port
noc-toolkit inventory-import novos.txt --only-new                      # does not touch the existing ones
noc-toolkit inventory-import lista.txt --skip-invalid                  # skips lines with errors
noc-toolkit inventory-import marcar.txt                                # only tags those already registered (nome;tags)
noc-toolkit inventory-import marcar.txt --replace-tags                 # replaces the tags instead of adding
noc-toolkit system -t regiao-sul                                       # then: runs only on the tagged ones
noc-toolkit --inventory /opt/noc/inventory/devices.yaml inventory-import lista.txt
```

### `tag-rename` — replace or fix a tag across the inventory

```
noc-toolkit tag-rename OLD NEW [--exact] [--dry-run] [--no-backup]
```

| Option | Description | Default |
|---|---|---|
| `OLD` (`old`) | Tag to replace. Takes **all similar spellings** (`Regiao_Sul`, `REGIAO.SUL`, `regiao-sul`) | — |
| `NEW` (`new`) | Tag that takes its place (letters, numbers, `-`, `_`, `.`, `:`) | — |
| `--exact` | Only the exact spelling of `OLD` (case-insensitive) | off |
| `--dry-run` | Shows before → after for each spot, without writing | off |
| `--no-backup` | Does not create `devices.yaml.bak-<date>` | backup on |

Replaces in `defaults`, in each group of `groups` and on each device, without duplicating (if the device already had
`NEW`, only one stays). Comments, order and list style are kept. If nothing matches, it does not write and exits with code 3.
`check-config` already suggests the command when it finds similar tags.

```bash
noc-toolkit tag-rename Regiao_Sul regiao-sul --dry-run    # preview
noc-toolkit tag-rename Regiao_Sul regiao-sul              # unifies the spellings
noc-toolkit tag-rename regiao-sul sul                     # renames the tag
```

### `tag-fix` — split merged tags in `devices.yaml`

```
noc-toolkit tag-fix [--normalize] [--dry-run] [--no-backup]
```

| Option | Description | Default |
|---|---|---|
| `--normalize` | Also writes them in the standard spelling (lowercase; `_`, `.` and space become `-`) | off |
| `--dry-run` | Shows before → after for each spot, without writing | off |
| `--no-backup` | Does not create `devices.yaml.bak-<date>` | backup on |

Fixes the tags that `check-config` points out as merged, in `defaults`, `groups` and devices:
`tags: [a+b]`, `tags: a, b` (text without brackets) and `tags: [a b]` become `tags: [a, b]`. Splits on `+`, `,`, `;`, `|`
and space; does not duplicate; keeps comments, order and list style. With nothing to fix, it does not write.
Mind the space: `[regiao sul]` becomes `[regiao, sul]` — if it was a single tag, then run
`noc-toolkit tag-remove sul --exact` and `noc-toolkit tag-rename regiao regiao-sul --exact`, or fix the file first.

```bash
noc-toolkit tag-fix --dry-run      # preview
noc-toolkit tag-fix                # write (with backup)
noc-toolkit check-config           # check: no merged-tag warnings
```

### `tag-remove` — remove a tag from the whole inventory

```
noc-toolkit tag-remove TAG [--exact] [--dry-run] [--no-backup]
```

| Option | Description | Default |
|---|---|---|
| `TAG` (`tag`) | Tag to remove — with all similar spellings | — |
| `--exact` | Only the exact spelling | off |
| `--dry-run` | Shows before → after, without writing | off |
| `--no-backup` | Does not create `devices.yaml.bak-<date>` | backup on |

Removes from `defaults`, `groups` and devices; a list that becomes empty leaves the file. Comments kept. If the tag
does not exist, it does not write and exits with code 3.

```bash
noc-toolkit tag-remove senha-legada --dry-run    # preview
noc-toolkit tag-remove senha-legada              # after the password change, untags everything
```

---

## 15. `cleanup` — delete old reports

Deletes from the reports folder the files generated by the toolkit — HTML, PDF and JSON — older than N days. The date comes from the file name (`<module>_health_YYYYMMDD_HHMMSS…`, `executivo_quedas_…`); any other file in the folder is ignored. It touches neither the network nor the history (`state/`).

```
noc-toolkit cleanup [--keep-days N] [--demo-days N] [-o DIR] [--dry-run] [--no-archive] [-q]
```

| Option | Description | Default |
|---|---|---|
| `--keep-days` | Keeps the reports of the last N days (minimum 1) | `general.keep_days` or 90 |
| `--demo-days` | Limit for demo reports (`_DEMO`) | `general.keep_demo_days` or the same as `--keep-days` |
| `-o`, `--output-dir` | Reports folder | `general.output_dir` |
| `--dry-run` | Only lists what would be deleted | off |
| `--no-archive` | Deletes without going through the monthly archive. Without it, with `general.archive_after_days` > 0, reports past the limit first go to `reports/arquivo/` (see `reports-archive`) and only what is not from the toolkit is left for the cleanup | off |
| `-q`, `--quiet` | Only the summary line, without the file list | off |

```bash
noc-toolkit cleanup --dry-run                     # what would go with the default (90 days)
noc-toolkit cleanup --keep-days 60 --demo-days 3  # 60 days; demos only 3
```

To run every day, in the toolkit user's crontab: `30 3 * * * /opt/noc-toolkit/.venv/bin/noc-toolkit cleanup -q`. Exit code 3 if a file cannot be deleted (permission).

### `reports-archive` — monthly archive of old reports

Moves the toolkit's reports (HTML, PDF, JSON and the `.descricoes.txt` suggestions) **older than N days** to `reports/arquivo/`, one set per month:

- `YYYY-MM.tar.gz` — the month's original files, compressed (nothing is lost; download it in **Reports → Monthly archive**, only for users who see all modules);
- `YYYY-MM.resumo.json` — the issues (critical/warning) of each module report of the month. The **server Totals** keep counting that history (problems, evolution, first/last time) without reopening the HTML; in the problem list, what only shows in an archived report shows "archived YYYY-MM" instead of the link.

The originals are only deleted after the `.tar.gz` and the summary were written and checked; running again adds to the month (does not duplicate). The **panel does this by itself once a day** (5 min after starting and every 24 h) with the `general.archive_after_days` limit (default **90**; `0` turns it off), and `cleanup` archives before deleting. Panel audit: `relatorios-arquivados`, `baixar-arquivo-mensal`.

```
noc-toolkit reports-archive [--days N] [-o DIR] [--dry-run]
```

| Option | Description | Default |
|---|---|---|
| `--days` | Archives reports older than N days (minimum 1) | `general.archive_after_days` or 90 |
| `-o`, `--output-dir` | Reports folder | `general.output_dir` |
| `--dry-run` | Only shows what would be archived (per month) | off |

```bash
noc-toolkit reports-archive --dry-run      # what would go to the archive with the default limit (90 days)
noc-toolkit reports-archive --days 120
```

**Totals cache at collection time:** each module, when writing its report, already writes its reading to the Totals cache (`state/cache/relatorios/`) — the panel does not need to read the new reports afterwards. With `general.state_group`, the cache file gets that group (640), like the history.

### `hostkeys` — SSH host keys: write the new ones and alert on changed ones

Fetches the host key of each device **through the SSH key exchange only** (no login, no commands) and checks it against
known_hosts (`~/.ssh/known_hosts` and `ssh.known_hosts_file`, hashed or `[ip]:port`):

| Situation | What it does |
|---|---|
| No stored key | Writes it to `ssh.known_hosts_file` (except with `--no-add`) |
| Same key as stored | Nothing (and clears an old alert, if any) |
| **Different key** (or the device no longer offers the stored type) | **Does not replace it.** Records the alert in `state/hostkeys.json`: it shows in the panel (red banner on every page and Devices → **Host Keys** menu) and in `hostkeys list`. Exit code 2 |
| No response | Nothing; exit code 1 |

```bash
noc-toolkit hostkeys                         # = scan: all inventory devices
noc-toolkit hostkeys scan -t regiao-sul      # accepts the filters (-d, -t, -s, -r, -c, -p)
noc-toolkit hostkeys scan --no-add           # only checks, does not write the new ones
noc-toolkit hostkeys list                    # pending changes, with the stored and the new fingerprint (SHA256 and MD5)
noc-toolkit hostkeys accept -d BORDA-HW-01   # shows the new one and asks for "TROCAR"
noc-toolkit hostkeys accept -d BORDA-HW-01 --fingerprint SHA256:abc...   # no question (checks the fingerprint)
```

| Option | Description | Default |
|---|---|---|
| `scan` / `list` / `accept` | Action | `scan` |
| `--no-add` | `scan`: does not write the keys of devices that still have none | writes |
| `--workers N` | Devices in parallel | 10 |
| `--timeout S` | Seconds per device | 8 |
| `--fingerprint FP` | `accept`: new expected fingerprint (SHA256:... or MD5:...) — must be the alert's | asks for confirmation |

**Automatic.** With `ssh.auto_hostkeys: true` (default), it runs by itself after **importing devices** (panel or
`inventory-import`, only the imported ones) and after **restoring a backup** (panel or `restore`, all). In the panel, it runs as a
task in **Runs**. A collection that finds a changed key (`BadHostKeyException`) also raises the alert and the report
shows "HOST KEY CHANGED".

**Replacing the key** (full access only): panel → **Host keys** → **Replace in known_hosts** (asks for the password), or
`hostkeys accept`. Before replacing, the toolkit fetches the key again and **only replaces it if it is exactly the alert's** (if the
device shows a third key, nothing changes and the alert is updated). Removes the host's old lines from all
the known_hosts it can write to (with a `known_hosts.bak-<date>` copy) and writes the new one. Everything goes to the
**Audit log** (`hostkey-alerta`, `hostkey-trocada`, `hostkey-troca-recusada`, `hostkeys-gravadas`).

Writing the key on first contact trusts the network at that moment (TOFU). To check against fingerprints exported
from the devices, use `scripts/add_known_hosts.sh -r` (README, "Host keys").

## 16. `check-config` — validate the configuration

Validates everything **without connecting** to the devices.

```bash
noc-toolkit check-config
noc-toolkit check-config --inventory inventory/lab.yaml
noc-toolkit check-config --settings config/outro.yaml --inventory inventory/outro.yaml
noc-toolkit check-config --write-missing                  # writes inventory/to_ssh.txt with those missing from known_hosts
noc-toolkit check-config -t regiao-sul --write-missing    # only those tagged regiao-sul
```

| Option | Description | Default |
|---|---|---|
| `--write-missing [FILE]` | Writes to `FILE` the inventory devices without a host key in `known_hosts` (`ip` or `[ip]:port` per line, name in a comment), ready for `scripts/add_known_hosts.sh` — which does this by itself with `-i` | `inventory/to_ssh.txt` |
| filters (`-d`, `-s`, `-r`, `-t`, `-p`, `-c`) | Restrict the host key list and `--write-missing` to the selected devices; the other checks still apply to the whole inventory | all |

Checks:

| Item | Result |
|---|---|
| `settings.yaml` | Valid format and no plain-text passwords |
| Inventory | Required fields, valid platforms, unique names, existing groups, no passwords |
| Credential profiles | Exist and have a user and a password/key set (without showing values), with how many devices use each; a missing profile suggests the similar name ("did you mean 'legado'?"); a profile defined and not used shows as INFO |
| Tags | How many devices per tag (and without a tag) and a **warning about similar spellings** — `regiao-sul` × `Regiao_Sul` — that `-t` would treat as different tags. **Warning about merged tags** in `devices.yaml` (`tags: [a+b]`, `tags: a, b`, `tags: [a b]`): shows the devices, the correct form (`tags: [a, b]`) and suggests `tag-fix`, which fixes all of them at once; an invalid character (e.g. `/`) is also reported |
| Host keys | Verification on, `known_hosts` present and a **list of the inventory devices without a host key** (in `~/.ssh/known_hosts` or `ssh.known_hosts_file`; understands hashed entries and `[ip]:port`) — these would fail with "Unknown host key" |
| Jump hosts | Each one in `jump_hosts` with existing host, port and credential profile, and how many devices use it (with the path, if chained); a device with a `jump_host` that does not exist, a missing `via`, a loop or more than 5 hops = ERROR |
| paramiko | Installed version; warning if it is 5 or newer (without the SHA-1 algorithms) |
| `.env` | Warning if it is readable by other users |
| Identification | Provider · department at the top of the reports (without `general.organization`, it suggests `identity -i`) and the logo (`general.logo`: exists, type and size) |

### `ssh-sha1` — who still needs SSH with SHA-1

Connects to each device only up to the SSH key exchange (no login and no commands, like `hostkeys scan`). First
it tries **without any SHA-1 algorithm** (kex `*-sha1`, host key `ssh-rsa`/`ssh-dss`, MAC `hmac-sha1`); if the device
refuses, it tries again with them and records what it negotiates. The result goes to `state/ssh_algos.json`, the same list
as the panel (Devices → SSH with SHA-1, **Check all devices now** button). A device without a response
keeps what the last collection recorded.

```bash
noc-toolkit ssh-sha1                      # all inventory devices
noc-toolkit ssh-sha1 -p huawei_s          # accepts the filters (-d, -t, -s, -r, -c, -p)
noc-toolkit ssh-sha1 --workers 20 --timeout 5
```

| Option | What it does | Default |
|---|---|---|
| `--workers N` | Devices in parallel | 10 |
| `--timeout S` | Seconds per device | 8 |

Exit code 2 when a device that needs SHA-1 lacks the `legacy_ssh` exception (that is, it would stop
connecting with `ssh.legacy_algorithms: false`); 0 otherwise. Recorded in the audit log (`ssh-sha1-verificacao`).

Steps to turn SHA-1 off: `noc-toolkit ssh-sha1`; in the panel, check the listed ones and **Allow SHA-1 on the checked ones**;
`noc-toolkit ssh-sha1` again (exit 0); **Turn SHA-1 off on the others**.

### `identity` — provider, department, logo and favicon

Shows or writes `general.organization` (provider), `general.department` (department), `general.logo` and
`general.favicon` in `config/settings.yaml`. The "Provider · Department" text and the logo go at the top of every report, of the PDFs generated
from them and of the web panel. It writes atomically (keeps comments, owner, group and the ACL the panel uses
to read it) and creates `settings.yaml.bak-<date>`. Changing the department removes the old `report_header`.

```bash
noc-toolkit identity                                          # shows
noc-toolkit identity -i                                       # asks for provider and department (Enter keeps)
noc-toolkit identity -o "Provider Name" -d "NOC — Network Operations"
noc-toolkit identity --logo config/logo.png                   # logo (relative to the installation)
noc-toolkit identity --favicon config/favicon.ico             # tab icon different from the logo
noc-toolkit identity --no-logo --dry-run                      # preview, without writing
```

| Option | Description | Default |
|---|---|---|
| `-o`, `--organization NAME` | Provider/company name (up to 120 characters) | — |
| `-d`, `--department DEPARTMENT` | Department that runs the toolkit | `CGR — Centro de Gerência de Rede` |
| `--logo FILE` | PNG, JPG, SVG, WEBP or GIF up to 256 KB, embedded in each report (the HTML is still a single file); path relative to the installation (the folder above `config/`) | no logo |
| `--no-logo` | Removes the logo | — |
| `--logo-dark FILE` | Logo for dark mode (`general.logo_dark`): a light version of the logo, readable on a dark background; same format and limit as `--logo`. Panel and reports switch by themselves according to the theme; the PDF uses the normal one | the same logo |
| `--no-logo-dark` | Removes the dark-mode logo | — |
| `--favicon FILE` | Browser tab icon (reports, web panel and PHP panel): PNG, ICO, SVG, JPG, WEBP or GIF up to 64 KB, preferably square (32×32 to 256×256) | the logo |
| `--no-favicon` | Removes the custom icon (the tab goes back to using the logo) | — |
| `--theme NAME` | Color theme of the panel and reports (`general.color_theme`), each with a light and a dark version: `padrao` (blue), `rosa` (pink/magenta shades), `roxo` (purple shades), `azul` (navy blue). Changes background, cards, borders, texts and highlights; replaces the standalone color (`--color`). In the panel: Settings → Company identification | `padrao` |
| `--color #RRGGBB` | Standalone company color (`general.brand_color`, legacy — the theme wins) for buttons, links and highlights in the panel and reports; the dark theme gets a lighter version. Colors that are too light are refused (minimum 4.5:1 contrast with the buttons' white text, WCAG 2.2 AA); the message suggests the closest shade that passes. A color saved before 1.16.1 with contrast between 3:1 and 4.5:1 stays in use, darkened to the minimum, and `check-config` warns about it | default blue |
| `--no-color` | Goes back to the default color | — |
| `-i`, `--interactive` | Asks for provider and department on the terminal | — |
| `--dry-run` | Shows what would change, without writing | — |
| `--no-backup` | Does not create `settings.yaml.bak-<date>` | with backup |

In the web panel, Settings → **Company identification** gathers name, department, logo (and the **dark-mode** one), favicon and the company's **color theme** (Padrão, Rosa, Roxo or Azul, with a light and dark preview; clicking a theme already shows the panel with it, and Save keeps it). Below the themes, **see a report with this theme** opens the latest report with the checked theme (without saving anything). **TV mode theme:** a theme of its own for the wall screen (📺 TV mode), or "Same as the company" (`general.tv_color_theme`); applies to any user logged in on the TV. In **My account → Color theme**, each user can pick another theme just for themselves (applies to the panel and to reports opened through the panel; files and PDFs follow the company's) or go back to the **Company theme**; it uploads the logo and the favicon (written as `config/logo.<ext>` and
`config/favicon.<ext>`). In the PHP panel, `'favicon'` in `web/config.php` takes priority over `general.favicon`.

For the panel to show the logo, `www-data` must read the file (`scripts/install_panel.sh` allows it; keep the
logo in `config/`). `scripts/install_panel.sh` asks for the provider and department when `general.organization` is
empty (or takes `--org`/`--dept`).

---

## 17. `keyring-set` — store a password in the keyring

```
noc-toolkit keyring-set profile
```

| Argument | Description |
|---|---|
| `profile` | Profile name in `credentials` of `settings.yaml` (e.g. `default`, `juniper`) |

Stores the password of a `credentials` profile in the system keyring (GNOME Keyring/KWallet, Windows Credential Manager, macOS Keychain). Requires `pip install -e ".[keyring]"`.

```bash
noc-toolkit keyring-set default      # default profile
noc-toolkit keyring-set juniper      # profile used by the Junipers
```

- **User:** comes from the profile's `username_env` / `username`. If there is none, it is asked.
- **Password:** typed twice, without showing on the screen.
- **Where it goes:** service `noc-toolkit`, account `<profile>:<user>`.
- **Priority:** the keyring password is used when the profile's environment variable is empty.

---

## 18. `list-modules` and `list-devices` — list modules and devices

```bash
noc-toolkit list-modules
```

Shows the name, title and description of each available module: `bgp`, `ospf-mpls`, `system`, `environment`, `gpon`,
`bng` and `cgnat`.

```
noc-toolkit list-devices [filters] [--format table|csv]
```

In the HTML reports, tags show next to each device name (`#regiao-sul`) and the report's search box
also filters by them.

Lists the inventory devices — name, IP (`:port` if not 22), platform, site, role, **tags** (with those
from `defaults` and the group already added) and **credential profile** — without connecting. Accepts the same filters as the modules
([section 3](#3-device-selection-filters)): useful to check who got a tag before running.

| Option | Description | Default |
|---|---|---|
| filters (`-d`, `-s`, `-r`, `-t`, `-p`, `-c`) | Only the selected devices | all |
| `--format table` | Aligned table, with the total at the end | default |
| `--format csv` | CSV with `;` (opens directly in a spreadsheet) | — |

```bash
noc-toolkit list-devices                                   # all
noc-toolkit list-devices -t regiao-sul                     # those with the regiao-sul tag
noc-toolkit list-devices -c legado                         # those using the "legado" profile password
noc-toolkit list-devices --format csv > inventario.csv     # for a spreadsheet
```

With a filter and no device found, it exits with code 3.

---

## 19. `web` and `web-user` — web panel with login

Web panel with **login** and two profiles:

| Profile | Can |
|---|---|
| **Read-only** (`leitura`) | See reports (HTML, PDF, JSON, suggested commands), inventory, tags, schedules and runs (the settings screens, Credentials, Jump hosts, Host keys, System, Performance and Identification, are full access only); **generate a PDF** of a report and **generate the executive report** (they neither touch the network nor change configuration) |
| **Full access** (`admin`) | Everything read-only does and more: add/edit/delete devices (one by one, in bulk or importing TXT/CSV), tags (rename, remove, fix merged ones), credential profiles and passwords, provider/department/logo, **run collections**, create/edit schedules and **install them in the crontab**, manage users and see the audit log |

```bash
noc-toolkit web-user add admin --role admin          # first administrator (asks for the password)
noc-toolkit web-user add operador                    # read-only profile (default)
noc-toolkit web-user list
noc-toolkit web-user passwd operador                 # resets it (closes their open sessions)
noc-toolkit web-user role operador --role admin
noc-toolkit web-user reset-2fa operador             # lost the phone: sets up the authenticator again
noc-toolkit web-user del operador
noc-toolkit web-user rotate-key                     # replaces the session key (everyone logs in again after restarting)
echo 'long-password-here' | noc-toolkit web-user add bot --password-stdin
noc-toolkit web --host 127.0.0.1 --port 8088         # normally through systemd (below)
```

**Languages (since 1.12.0):** the panel is in Portuguese (Brazil) and English. Order of choice: the user's
preference (**My account → Language**), the language picked in the login screen links (kept in the session), the browser language
(`Accept-Language`) and, finally, `general.language` in `config/settings.yaml` (`pt_BR`, default, or `en`). The panel
manual opens in the user's language (`noc_toolkit/web/MANUAL.en.md`). Since 1.13.0, reports, PDFs, the executive report and
issue messages use `general.language`; `--lang` (global option) or the `lang:` field of a schedule change the
language of one run. Dates follow the language (pt_BR 31/12/2026 23:59; en 2026-12-31 23:59). Each problem's identity
(handling marks) is computed from the Portuguese text, so switching languages does not lose marks. Since 1.17.0, the
panel with login translates, at display time, what was stored in another language: the problem descriptions (Reports,
Totals, handling marks, problem CSV and PDF) and the report opened in the panel come out in the user's language. The file
does not change: the downloaded report, its PDF and the PHP panel keep the language it was generated in; device names and
logs are shown as they are. Since 1.14.0, the command line
(help and messages), this reference ([COMANDOS.en.md](COMANDOS.en.md)), the help of the options in Settings → System and the PHP
panel follow the language too. Translations live in `noc_toolkit/i18n/<code>.json`; to check or add a language, see section 24 or the README, "Translations".

**Panel menus:** **Network**; **Reports**; **Runs**; **Actions**; **Devices** (Device management, Executive
report, Tags, Host Keys, Authentication failures); **Settings** (Schedules, Credentials, Jump hosts, Company identification and, with full
access, Users, Groups, Backup, Application firewall and Audit). Menus open on hover or with Tab/touch. Next to Settings is the **Manual** (`/manual`), the operation manual for any logged-in user; its text is in `noc_toolkit/web/MANUAL.md` (`MANUAL.en.md` in English). Each screen has a **?** next to the title that opens the manual section about it; the manual has search (only the sections with all the words, highlighted) and **Export PDF** (`/manual.pdf`, A4 portrait, generated by the same Chromium as the reports).

**Screens:** the panel and the reports adapt from phone to 4K. Up to 900 px wide (phone, tablet in portrait), the
menus become the **☰** button, which opens the full list (with user, theme, TV mode and Log out); wide tables scroll sideways
inside their own box. On Full HD, QHD and 4K the content gets wider and everything is scaled proportionally (the PDF
does not change).

**Layout check (CI).** On every PR and release, CI runs `scripts/check_layout.py`: it builds a demo
installation, logs into the panel and goes through every page reachable by links (a new page is picked up by itself), the
reports of all modules, the executive report, the login and the import preview, at **360 px** and **4K** — on the phone,
also with the ☰ menu and the tag list open. If a page scrolls sideways or an element goes past the edge, CI
fails and the screenshots stay in the job's artifacts. To run it on your machine:

```bash
pip install playwright && python -m playwright install chromium
python scripts/check_layout.py --sizes 360x740,1280x720,1920x1080,3840x2160 --shots /tmp/layout
```

The tag fields of **Device management** (filter, bulk action and add/edit), **Runs** and **Schedules** have the
**Tags (N)** button: it lists the tags already used in the inventory (on devices and groups) with checkboxes —
checking or unchecking adds or removes the tag from the field, which still accepts typing (comma between tags). Next to
each tag, **how many devices use it** (including those inheriting it from the group; 0 = only declared in the group, without a
device). Tags that differ only by a hyphen, underscore or space (`regiao-sul` × `regiaosul`) are highlighted with
**≈** — merge them in **Tags** (rename). In the filter, runs and schedules, several tags apply to the devices
with **any** of them; in the bulk action, all checked ones are added or removed.

| Option (`web`) | Description | Default |
|---|---|---|
| `--host` | Listen address; anything other than `127.0.0.1` shows a warning (put nginx in front) | `127.0.0.1` |
| `--port` | Port | `8088` |
| `--threads` | Server threads (waitress); without the option, `web.threads` from `settings.yaml` applies (Settings → Performance) | `8` |
| `--schedule-file FILE` | Schedules edited by the panel | `config/schedule.yaml` |

| Option (`web-user`) | Description | Default |
|---|---|---|
| `action` | `add`, `passwd`, `role`, `reset-2fa`, `del` or `list` | — |
| `name` | User (2 to 32 characters: lowercase, numbers, `.`, `-`, `_`) | — |
| `--role` | `admin` (full access) or `leitura` | `leitura` on `add` |
| `--password-stdin` | Reads the password from standard input (scripts) instead of asking | asks |

**Installation** (as a service of the toolkit owner, behind nginx) — in one command:

```bash
cd /opt/noc-toolkit && git pull && pip install -c requirements.lock -e .
sudo scripts/install_web.sh --dry-run -n 172.16.1.11     # shows what it would do
sudo scripts/install_web.sh -n 172.16.1.11               # applies
```

`scripts/install_web.sh` generates `/etc/systemd/system/noc-toolkit-web.service` with the **installation owner** (never
root), its group, the folder and the port (`--port`, default 8088), runs `enable --now` (or `restart` if it is already running), creates the
first administrator (`--admin`, default `admin`; asks for the password) when there are no users yet, generates and enables the nginx
site (`server_name` = `-n`; default the server's IP), asks before disabling the old PHP panel and the `default`
site, runs `nginx -t` (rolls back if it fails) and checks that the panel responds. It skips what is already right; an existing service or site
with different content is only recreated with `--force`. `-y` answers yes to the questions.

Or step by step:

```bash
cd /opt/noc-toolkit && git pull && pip install -c requirements.lock -e .
noc-toolkit web-user add admin --role admin
sudo cp web/noc-toolkit-web.service.example /etc/systemd/system/noc-toolkit-web.service
sudo nano /etc/systemd/system/noc-toolkit-web.service     # User/Group = installation owner; paths
sudo systemctl daemon-reload && sudo systemctl enable --now noc-toolkit-web
sudo cp web/nginx-web.conf.example /etc/nginx/sites-available/noc-toolkit-web   # server_name, allow/deny
sudo ln -s /etc/nginx/sites-available/noc-toolkit-web /etc/nginx/sites-enabled/ && sudo nginx -t && sudo systemctl reload nginx
```

**Security:**

- **Filters and searches collapsed:** on every screen (Reports, Server totals, Device management, Schedules → runs, Audit) the filters sit in a collapsed **"Filters and search"** box, like "Problems in the latest reading": click to open it; with an active filter it is already open and the title summarizes what is filtered. Action buttons (e.g. **+ New**, **Import**) stay visible outside the box.
- **Audit → Run logs** (full access only): second Audit tab with the tool's logs — `logs/noc-toolkit.log` and the `.1`…`.5` rotations (collections, connections, timeouts, login failures, CLI tracebacks, schedules and panel runs) and, in a sub-tab, `logs/schedule.log` (cron output of the schedules). Newest first, paginated, with the searched term highlighted. Filters: **keywords** (all must appear, including in traceback lines), **tags** (records that mention the name or IP of a device with the tag), **devices**, **IP** (several separated by space/comma; matches the exact IP, `192.0.2.6` does not match `192.0.2.61`) and **minimum level** (WARNING/ERROR…). Reads at most the last ~8 MB of each source. **Language (since 1.15.0):** the file is always written in Portuguese; with the panel in another language, each toolkit message shows translated (hover to see the written text) and keywords match both texts. Messages from libraries (paramiko, netmiko) and tracebacks show as they are; TXT and `.zip` contain the written text, and the CSV (since 1.16.0) has headers and dates in the exporter's language and, in another language, a *Translated message* column next to the written one. Direct address: `/auditoria?aba=logs`. **Download and export:** **⬇ Full files (.zip)** delivers a `.zip` with all the source files (current and rotations, as they are on disk); **Export filtered: TXT · CSV** (or *Export all*, without a filter) reads the whole files, without the screen's 8 MB limit, applies the same filters and downloads the records from oldest to newest (TXT in the original format, traceback included; CSV with `;` and BOM, opens directly in Excel). In the *Panel changes* tab: **⬇ Download full log** (the original `web-audit.log`, one JSON per line, with the SHA-256 chain to check outside the panel) and **Export search/all (CSV)**. Each download is recorded in the audit log (`logs-baixar`, `logs-exportar`, `auditoria-baixar`, `auditoria-exportar`), with the filter used. Passwords are already masked in the log.
- **Two-step verification (TOTP) — per user, off by default:** in **Settings → Users**, the 2FA column shows *active*, *pending* (turned on, the user still has to set up the app) or *off*, with each user's **Turn on 2FA** / **Turn off 2FA** button (or `noc-toolkit web-user 2fa-on|2fa-off NAME`). Turning on: on the next login the user is taken to the app setup and cannot use the panel before finishing — and cannot turn it off by themselves. Turning off: back to password only and the app setup is deleted. Both close their open sessions. Any user can also turn it on by themselves in **My account**. While the account has no 2FA, the top of the panel shows the banner **"Two-step verification off on your account — we recommend turning it on"** (for full access, also how many users have none), in the same format as the new-version notice; turn it off with `web.mfa_notice: false`. To require it from every full-access user, `web.require_2fa_admin: true` (then the Turn off button does not show for them). **Per group:** in **Settings → Groups**, check **Require 2FA from members** (e.g. a "suporte-avancado" group) — applies to all members, of any profile: those who have not set up the app yet are taken to the setup on the next login, nobody in the group turns their own 2FA off and the administrator cannot turn it off individually while the person is in the group (remove them from the group or uncheck the requirement). The group shows *2FA required* and who is still pending; in Users, the 2FA column says "required (group X)". Audit: `grupo-salvar` with `exige_2fa`. During setup, the panel shows the QR code for **Google Authenticator, Authy**, Microsoft Authenticator or FreeOTP (or the key to type) and, on confirming the first code, **8 single-use recovery codes**, shown once. After that, each login asks for the password and the 6-digit code (accepts the previous/next code — 30 s of clock slack — and never the same code twice). Lost the phone: an administrator uses **Reset 2FA** in Users, or on the server `noc-toolkit web-user reset-2fa NAME`; the user sets it up again on the next login. 5 wrong codes on the same user lock the code for 15 min (and count in the application firewall, per IP); the code step expires in 5 min.
- **User passwords:** scrypt hash in `state/web_users.json` (600); minimum of 10 characters, not containing the user name. 5 consecutive errors on the same user lock their login for 15 min; per IP, the **application firewall** applies (below). Since 1.28.0, creating a user, changing a role or password, and turning off or resetting 2FA ask for the password of whoever makes the change.
- **Backup upload through nginx** (since 1.28.0): the templates in `web/nginx-web*.conf.example` ask the panel (`auth_request /backup/permitido`) before accepting a large file on `/backup`. Only someone signed in with full access can upload. Site created by an earlier version: compare it with the template or generate it again with `scripts/install_web.sh --force` and the same options (redo `allow`/`deny`).
- **Application firewall** (Settings → **Application firewall**, full access only): progressive blocking per IP
  for a wrong password or 2FA code — default **5 failures → 10 min**, **5 more → 1 hour**, **5 more → 1 day** (and 1 day
  for every 5 failures after that). One day without failures after the last block, or a correct login, resets the count. Everything
  adjustable in `web.firewall` of `config/settings.yaml` (`fails`, `stages`, `reset_after`), applied without restarting; the
  screen and `check-config` warn about an invalid value (and use the default). A blocked IP
  gets an "Access blocked" page (403) on the whole panel, without menus. On the screen: failures of the last 24 h
  per IP (users tried), active blocks with **Unblock**, **manual block** of an IP or network (10 min to 30
  days or no limit; refuses networks larger than /16 or /48 and one that includes your IP) and **allow list** (IPs and networks
  never blocked; the failures stay in the Audit log). The administrator's home screen warns about the failures of the last
  24 h and the blocks. State in `state/web_firewall.json` (600); everything audited (`firewall-*`). The IP comes from nginx's
  `X-Forwarded-For` (`web.behind_proxy: true`): keep the panel listening on 127.0.0.1 only. The IP comes from `X-Forwarded-For` (or, if missing, from `X-Real-IP`) and is only accepted when the connection comes from nginx itself (loopback) or from `web.trusted_proxies` — a direct client cannot forge the IP. If nginx passes neither, full-access users see a banner at the top of the panel with the lines to put in the `location` (`proxy_set_header X-Forwarded-For $remote_addr;` and `proxy_set_header X-Real-IP $remote_addr;`), and login failures coming from 127.0.0.1 do not block (it would lock everyone out). Direct access on the panel port (SSH tunnel) does not raise the banner.
- **Session key rotation** (since 1.11): the key that signs the cookies (`state/web_secret.key`) is replaced by itself every `web.session_key_rotation_days` days (default 30; 0 turns it off). The previous one goes to `state/web_secret.prev.key` and is still accepted, only to check cookies, until `web.session_hours` after the change: nobody is logged out, and a cookie signed with a leaked key stops working at most one rotation + `session_hours` later. Several panel processes: the change uses a file lock and each one rereads the key (checked every 5 min). Audit `chave-sessao-rotacionada`. Restoring a backup deletes both (everyone logs in again).
- **Request limit per endpoint** (since 1.11, `web.rate_limit`): each panel function has a limit per logged-in user (without login, per IP), in a sliding window. Default `120/min`; the heavy ones and the login ones have their own limits: `login` and `2fa` (POST) 10/min per IP, starting a collection 6/min, PDF (report, problems, manual) 6/min, Totals and problems in CSV 10/min, handling marks (JSON API) 60/min to mark/remove and 120/min to read, jump host/credential/backup tests 10/min, backup actions 6–10/min. Adjust in `web.rate_limit.endpoints` by the endpoint name (with `:POST`/`:GET` for a single method), `off` turns one off, `enabled: false` turns everything off; format `N/s`, `N/min`, `N/h` (or `N/30s`). Changes apply without restarting. Over the limit: 429 with `Retry-After` (JSON for JSON calls) and one `limite-requisicoes` line in the audit log per window. The count lives in each process's memory.
- **Session:** `HttpOnly`, `SameSite=Strict` cookie, signed with `state/web_secret.key` (600, generated the first time and replaced according to the rotation above); expires in `web.session_hours` (8 h). Changing a user's password or profile closes their sessions. **Each session is registered on the server**
  (`state/web_sessions.json`, 600: start, last access, IP and summarized browser; never password or token): the cookie only
  works if the record exists, so **Log out** invalidates the session at once (a copied cookie stops working) and
  **My account → Open sessions** lists the sessions and has **Close the other sessions** (audit
  `sessoes-encerradas`). When updating to 1.4.0 everyone logs in again once. **HTTPS:** `web.cookie_secure: auto`
  (default) marks the cookie as `Secure` when the access arrives over HTTPS and the panel sends `Strict-Transport-Security`
  (`web.hsts`); without HTTPS, administrators see a warning (`web.http_notice`). nginx site with HTTPS:
  `scripts/install_web.sh --tls-cert FILE --tls-key FILE` or `web/nginx-web-https.conf.example`. To serve HTTP and HTTPS at
  the same time, add `--allow-http` (`web/nginx-web-dual.conf.example`): the panel identifies each access, and HSTS is
  not sent.
- **Hardening (1.5.0):**
  - **Reports opened through the panel** use a CSP without `'unsafe-inline'`: only the toolkit templates' `<script>` run,
    authorized by SHA-256 (`noc_toolkit/web/report_script_hashes.txt` keeps those of previous versions, so old
    reports keep working). A script injected into a report does not run. When changing a template
    `<script>`: `python3 scripts/report_script_hashes.py`.
  - **Login**: 5 errors lock the user + IP pair for 15 min; the whole user is only locked after 50 errors added up from
    several IPs (before, 5 errors from any IP locked out the legitimate administrator).
  - A request with a `chunked` body without `Content-Length` outside backup restore: refused (411).
  - SVG favicon served with `Content-Security-Policy: sandbox` (no script, even when opened directly).
  - **PDF as root is refused** (Chromium only opens as root without the sandbox): run the panel/CLI with the installation
    user, or `general.pdf_allow_root: true` at your own risk.
  - `.env` written with a lock and atomically (new file + rename, same owner and 600).
  - Panel users, inventory, settings, schedules, history, `known_hosts`, audit log and crontab are also changed under a
    lock between processes: panel, collections, cron and CLI running together do not erase each other's changes. The
    `.<name>.lock` files next to them are empty and are not included in the backup.
  - Inventory, settings and schedules are swapped at once, with the same owner, permission and ACL: whoever reads during a
    write sees the old file or the new one, whole. If the access cannot be kept (e.g. a file owned by someone else), the
    write is done on the file itself.
  - Locks of the schedules, the automatic backup and the restore test in `state/locks/` (before in `/tmp`, where
    another server user could hold the lock); the PHP panel uses its own temporary folder (0700).
  - **SSH algorithms with SHA-1** (kex `diffie-hellman-group1/14-sha1`, `group-exchange-sha1`, host key/signature
    `ssh-rsa`/`ssh-dss`, MAC `hmac-sha1`): `ssh.legacy_algorithms: true` (default, compatible) lets paramiko use them
    when the device offers nothing better; `false` turns them off for all, and `legacy_ssh: true` on the inventory device or
    group allows them only where needed. Host key fetching uses the same rule.
    **Devices → SSH with SHA-1** (admin, since 1.6.0) shows who still negotiated SHA-1 in the last collection (each
    collection writes the algorithms to `state/ssh_algos.json`, including those that refused the connection for lack of them), with
    **Allow SHA-1 on the checked ones** (`legacy_ssh: true` in the inventory) and **Turn SHA-1 off on the others**
    (`ssh.legacy_algorithms: false`, only after everyone on the list has the exception, or confirming).
  - **systemd unit** (`web/noc-toolkit-web.service.example`): `PrivateTmp`, `ProtectKernel*`,
    `ProtectControlGroups`, `ProtectClock`, `ProtectHostname`, `RestrictRealtime`, `RestrictSUIDSGID`,
    `LockPersonality`, `SystemCallArchitectures=native`, no capabilities and only UNIX/IP/netlink sockets.
    `NoNewPrivileges` is left out (`crontab` is setgid). On an existing installation: `sudo scripts/install_web.sh
    --force ...` recreates the unit; then generate a PDF, install the schedules and run a collection to check.
  - **Panel without login (mode A, PHP):** `web/nginx.conf.example` comes with `allow` for private networks and `deny all`
    active, and "Generate PDF" and "Generate executive report" come off (`pdf_generate`/`exec_generate` in
    `web/config.php`, or `NOC_PDF_GENERATE=1`/`NOC_EXEC_GENERATE=1`), because they start processes on the server for
    any visitor.
- **Forms:** CSRF token on every POST; Content-Security-Policy without external resources; `X-Frame-Options: DENY`.
- **Device passwords:** stored only in `.env` (600), in quotes, never shown or logged; the panel does not load `.env` — each collection reads it when starting, so a new password applies on the next collection.
- **YAML files** (`devices.yaml`, `settings.yaml`, `schedule.yaml`): each change is validated on a copy before writing (error = nothing changes), keeps comments, owner and ACL, and creates `*.bak-<date>`.
- **Runs:** `noc-toolkit <module>` with the chosen filters (validated values, no shell), at most 2 at the same time, log in `state/web_jobs/` (the last 200). Read-only on the devices, as on the command line.
- **Crontab:** the schedules become a marked block (`# >>> noc-toolkit (painel web) ...`) in the service user's crontab; the rest of the crontab is not changed. "Install in cron" rewrites only that block.
- **Network (start screen):** matrix of device by protocol (BGP, IGP, LDP, TE/SR, L2VPN, System and Environment; GPON, BNG and CGNAT in their own tables), built from each device's latest reading. A filtered collection (`-d`, `--tag`) updates only its devices; the others keep the previous reading, back to the module's last unfiltered collection. Clicking a cell opens the problems alongside, with **Handle**, **Undo**, **Open report** and **Collect only this device** (`/?eq=NAME&col=bgp`). Below: last run of each module (with BGP peers and active interfaces without description), reports per day (14 days, with "View data") and recent collections.
- **Groups per module** (Settings → **Groups**, full access only): each group grants modules — `bgp`, `ospf-mpls`, `system` (includes unsaved configuration), `environment`, `gpon`, `bng`, `cgnat` and the executive report — with **view** (reports, PDF and runs of the module) or **run** (also runs collections of the module; for the executive report, generates it). Members are checked in **Users** (read-only profile). A user in several groups gets the sum; read-only **without a group** still sees everything and generates the executive report; full access ignores the groups. Reports, Network, TV mode, PDF, Runs and the run screen respect the permissions (access denied = 403). Inventory, credentials, tags, identification, schedules and users stay full access only. Since 1.28.0, a group that is the only one of some read-only user cannot be deleted: without a group, that user would see everything.
- **Jump hosts / SSH gateway** (Settings → **Jump hosts**, full access only to change): devices that cannot be reached directly from this server go through an intermediate SSH server (bastion), like `ssh -J`. Entry: name, host, port, **Credentials** profile (password in `.env`, never in YAML), description and **"Accept the device key the jump host already knows"**; written to `jump_hosts:` of `config/settings.yaml` (see `settings.example.yaml`). **Test** connects, shows the jump host fingerprint and, if it is not in known_hosts yet, the **Trust this key** button (writes only if the key is exactly the one shown in the test). A jump host in use cannot be deleted or renamed. In the **device add/edit form** there is the **Jump host** field — *(from group/default)*, **direct** (overrides the group's/default) or one of those registered; in **Device management**, the bulk action **Link jump host** applies one from the list (or direct/remove) to the checked devices, and the list shows the Jump host column. In the inventory: `jump_host: <name>` (in `devices`, `groups` or `defaults`). **Host keys through the jump host:** authentication and device key verification stay end to end, from this server (the jump host only forwards, `direct-tcpip` — it needs `AllowTcpForwarding yes`). Key already in this server's known_hosts = proceeds normally. No key here and learning on: the toolkit asks the jump host (`ssh-keygen -F`, in its `~/.ssh/known_hosts` and in `/etc/ssh/ssh_known_hosts`); if it already knows the device **with the same key** the device presented, the key is written to the known_hosts here (comment "learned through jump host X") and the collection proceeds. A different or unknown key on both sides = refused ("Unknown host key"). **Security recommendation:
turn learning off** (uncheck the option in the entry, or `learn_host_keys: false` on each jump host in
`settings.yaml`). When on, trust moves to the jump host: if it is compromised, it presents a fake device
key and confirms that same key in `ssh-keygen -F`, and it is written to the known_hosts here for good, which
voids the end-to-end verification. When off, device keys come in through `hostkeys scan` (or Host keys in the
panel), checked by you. The default stays on for compatibility; it is the administrator's choice.
**Learning requirements on the jump host:** `ssh-keygen` (package `openssh-client`, which every Linux bastion with OpenSSH
already has) and permission to run a command as the profile user (no `ForceCommand` blocking it). Without `ssh-keygen`,
or without exec (a bastion that only forwards), the toolkit uses the **paramiko fallback** (since 1.11): it reads over SFTP the user's
`~/.ssh/known_hosts` and `/etc/ssh/ssh_known_hosts` (read-only, up to 4 MB each) and looks for the device
with paramiko, which understands hashed names (`HashKnownHosts yes`) and `[host]:port` entries; `@revoked`
and `@cert-authority` lines are ignored (when in doubt, it does not learn). Without exec and without SFTP, it does not learn: write the keys
through `hostkeys scan`. The jump host's **Test** shows which path applies: "ssh-keygen available", "reads its known_hosts
over SFTP (fallback)" or the warning that learning is not possible. One SSH session per jump host is reused by all the devices of the collection. `check-config` validates the jump hosts (host, port, profile) and points out devices with a missing jump host; in the list of those without a host key, it shows which will be accepted through the jump host. Audit: `jump-host-novo`, `jump-host-editado`, `jump-host-apagado`, `jump-host-teste`, `jump-host-confiar` and the bulk action.
- **Chained jump hosts (up to 5, since 1.8.0):** in the entry, **Reached through** picks the previous jump host
  (`via: <name>` in `jump_hosts` of `config/settings.yaml`). The device still points only to the last one
  (`jump_host: pop-norte`) and the path comes from the chain, like `ssh -J bastiao-sul,pop-norte`. Each hop is a
  `direct-tcpip` channel opened on the previous one, with login (credential profile of each hop) and host key checked from this
  server; the device only gets a connection from the last one. The list shows the **Path** (`a → b → c`, number of hops) and who
  goes through each one. **Test** and **Trust this key** reach the jump host through its path: trust the keys from the
  first to the last. Refused when saving (and pointed out by `check-config`): a missing `via`, pointing to itself, a
  loop or more than 5 hops. A jump host that another goes through cannot be deleted; renaming carries the `via` along. The
  sessions of all hops are reused during the collection and closed at the end.
  **Test path** (on chained jump hosts, since 1.9.0) tests the whole chain at once, from the first hop
  up to it: on each one, whether it was reached (directly or through the previous one), whether the host key matches known_hosts and whether the
  login with its profile passed. It stops at the first one that fails and shows the hop, the stage (network, host key or login) and
  the reason; the following ones show as "not tested". It writes no key and runs no command. Audit
  `jump-host-teste-caminho`.
  ```yaml
  jump_hosts:
    bastiao-sul: {host: 10.20.0.5, credential: jump}
    pop-norte:   {host: 172.16.9.10, credential: jump, via: bastiao-sul}
  ```
- **Jump host on import:** `jump_host` column (9th in the default order, or through the `jump_host`/`jump`/`bastiao`/`gateway`/`proxy` header) with the registered name or `direto`; on the import screen, the list **"Jump host for lines without the jump_host column"** (on upload and in the preview) applies a jump host to all lines that come without one — the preview shows how many go to each jump host. A name that does not exist = line with an error. A jump host with an invalid path (missing via, loop or more than 5 hops) = warning in the preview and on the CLI, with the affected lines; they are imported, but do not connect until the path is fixed. On the CLI: `--jump-host NAME`. The host keys of the imported devices are fetched **through each one's jump host**.
- **`default` profile:** exists even without being in `config/settings.yaml` (internal default: `username_env: NOC_SSH_USER`, `password_env: NOC_SSH_PASSWORD`). When edited through the panel, it is created in the file with those values; when switching to a fixed user, the panel writes `username_env: null` so the default does not apply again. It cannot be deleted.
- **New credential profile** (Settings → Credentials → New profile): name, SSH user and **how it logs in** — **Password** (with confirmation, written to `.env`), **SSH key** (generates the ed25519 on the spot; copy the public key shown in the profile to `authorized_keys`) or **Set later**. All on the screen: the profile already works for collections, cron and jump hosts. Each profile shows **ready** or **incomplete** with the reason (no user, no password, missing key, missing key passphrase, `.env` the service cannot read); a jump host with an incomplete profile is also flagged, and **Test** explains what is missing instead of trying to log in.
- **Test login** (Settings → Credentials, on each profile; full access only): type/pick a device from the inventory and click **Test login** — the panel opens a real SSH session with **that profile** (even if the device uses another one), through its jump host when there is one, and shows the result: login accepted (password or key, time, prompt, SSH algorithms) or the reason for the failure (authentication, unknown host key — with the way to fetch it —, timeout, enable...). Useful to validate a profile before applying it in bulk (Device management → **Change credential**). It only opens and closes the session (like the collection, no configuration commands); the inventory does not change. Audit: `credencial-teste` (device and result, never the password).
- **SSH key login** (Settings → Credentials → *password / key / user / delete* → **SSH key**): **Generate ed25519 key** creates `state/ssh_keys/<profile>_ed25519` (600; `.pub` next to it), writes `key_file` in the profile and shows the **public key** and the fingerprint to paste into the user's `~/.ssh/authorized_keys` on the jump host (or device) — the private key never shows. **Use a server key**: absolute path of an existing key (refuses a file readable by other users — `chmod 600` — or one that is not a key; optional key passphrase, written to `.env` as `NOC_<PROFILE>_KEY_PASSPHRASE`). **Remove the key from the profile** goes back to the password (a key generated by the panel is deleted; a file given by path is kept). With a key and a password in the same profile, the key is tried first and the password only after, if the device keeps the connection. **Caution:** link a key only to profiles whose user logs in by key on all the devices that use the profile; devices that disconnect when refusing the key (some Huawei S, for example) never get the password, and login fails with "key ... refused and connection closed by the device; password not tried". For those that log in by password, use a separate profile, without a key. The login failure message says what was actually tried: each method (key and its type, password through `password` or keyboard-interactive), the result, whether the device closed the connection and whether the password went untried. The Jump hosts screen shows whether each one logs in by password or key, and **Test** checks the login with the current `.env` (without loading the passwords into the panel process). Audit: `credencial-chave-gerada`, `credencial-chave-definida`, `credencial-chave-removida`. Generated keys go into the backups (like `.env`).
- **Host keys × jump host:** `hostkeys scan` (and the automatic fetch when importing/restoring) and replacing a key in alert go through each device's jump host. A new key the jump host already knows identically = written as "learned through jump host X"; one it does not know = written as in direct access (first contact), marked "without jump host confirmation"; one it knows **differently** = not written (shows as no response, with the reason). In **Host keys**, the **Through jump host** section lists those devices, the jump host, the key status and the origin (read from the known_hosts comments); pending changes and those without a key show "via X". In the **reports**, each device accessed through a jump host shows **via X** next to the IP (hover: host key status in that collection — known, learned, ...).
- **Severity per item** (Device management → edit): adjusts the severity of an item only on that device (`severity_overrides`, see `system`); the list shows how many adjustments the device has.
- **Settings → System (settings.yaml)** (everyone sees it; only full access saves): the `config/settings.yaml` options on one screen, one section at a time — **General**, **SSH**, **Web panel** and each **module** (bgp, ospf-mpls, system, environment, gpon, bng, cgnat). The fields come from `config/settings.example.yaml` (with each option's comment as help, translated since 1.14.0) and from the code defaults, so a new documented option shows up by itself. Each field shows the value in the file; empty shows the **default** (or the example) in gray. Types: yes/no, number, choices (e.g. `keyboard_interactive`: true/first/false), text and **lists (one item per line**; regex checked). **Blank = the default applies:** the key leaves the file and the line is **commented out** (`# chave: valor antigo  # vazio no painel: vale o padrão — comentário original`), without losing what was there; a section left with only commented lines applies entirely by default. Before saving, the new file is checked (invalid does not save) and the copy `settings.yaml.bak-YYYYMMDD_HHMMSS` is kept; the line comments are kept. Options marked **restart** (threads, folders, proxy) only apply after `sudo systemctl restart noc-toolkit-web`. They stay on their own screens: Identification (name, logo, colors), Credentials, Jump hosts, Application firewall; commands/features per platform and maps (`pool_groups`) stay in the file. Audit: `configuracoes-sistema` (section, what changed and what went back to default).
- **System — review before saving:** **Review and save** shows the table of what changes in the section (option, value in the file today → how it will be; "default (X)" for what is left blank, with a warning that the line will be commented out and which ones need a restart). It only saves on **Confirm and save**; Cancel keeps the file.
- **System — previous versions:** at the end of the screen, the last 30 `settings.yaml.bak-…` copies with the date, **who made the save that replaced that version** (user, IP) and from where (e.g. "System → SSH", Credentials, Jump hosts). **see differences** shows what changes from the version to the current file (− only in the version, + only in the current); **Restore** checks the copy (invalid does not come back), keeps the current one as a new version (the restore can be undone) and rewrites the file in place (keeps owner/ACL). Who saved each version is kept in `state/settings_backups.json`. Audit `configuracoes-restaurar`.
- **Devices → Authentication failures:** list of the devices where the **SSH login was refused** (user, password or key), **one per device** — repeated failures add up in the count (how many times, first and last, module, profile used, jump host and the message). A collection that fails at login writes or updates the device; the first collection (of any module) or test in which the login **passes** removes it from the list — including when the error is after the login (enable, prompt, command without permission). The message of a refused login ends in "no access: login refused, no command run"; a command denied with the login accepted shows as "No permission" in the collection's report, not here. Network and host key failures do not count. Next to each one, **Test authentication** opens an SSH session with the device's current profile (through its jump host; login only): passed, it leaves the list; failed, it shows the reason and keeps the test (when, who). **Test all** tests the whole list in the background, one at a time: the screen shows the progress and, at the end, how many passed and how many still fail. A device deleted from the inventory disappears from the screen (and leaves the file on the next **Test**; opening the screen writes nothing). The menu shows the count. File: `state/auth_failures.json` (660; with `general.state_group`, in that group). Testing requires full access; audit `falha-autenticacao-teste`. The read-only profile sees the list without the credential profile and the jump host, as in Device management (column, search and device form).
- **Password confirmation with a limit** (since 1.9.3): changing your own password, turning 2FA off, downloading, deleting and restoring a backup, generating the encryption password and accepting a changed host key ask for your password (and the code, with 2FA) with the same limit as the login: 5 errors per user + IP in 15 minutes (50 adding up all IPs). On the 5th error the session is closed and, until the end of the block, the confirmation is refused (429) without testing the password. Audit: `reautenticacao-falhou`, `reautenticacao-bloqueada`.
- **Limits for one device only** (Device management → edit → **Module limits for this device only**): the limits of the **system, environment, gpon, bng and cgnat** modules (CPU, memory, disk, temperature, Rx, pools, sessions...) only for that device, on top of the global ones. Each field shows the global value (from settings.yaml or the default); blank = follows the global. Written to `devices.yaml` (`system: {cpu_warning: 85}` on the device), with backup; the button on the device shows how many own limits it has. Lists such as `alarm_ignore` are **added** to the global ones (as before). Audit `equipamento-limites`.
- **Settings → Performance** (full access only to change): how many tasks run at the same time, written to `config/settings.yaml`. **Collections — simultaneous SSH connections** (`general.workers`, 1 to 200; the wait is network, it can exceed the number of cores; applies on the next collection). **Panel — threads** (`web.threads`, 2 to 64; applies when the service restarts — the screen shows how many it is running with). **Server totals — reading processes** (`web.totals_workers`, 0 to 64; **0 = automatic: cores − 1**). The screen shows the server cores, how many reports have not been read yet, the last reading (how many, in how many seconds, with how many processes) and the buttons **Read the pending ones now** and **Clear the cache and read everything again**. Audit: `desempenho`, `totais-cache-limpo`.
- **Server totals — fast, parallel reading:** each report is read ~15× faster than before (the old reader rescanned the whole file on every line that was not from the Issues table) and those not read yet are processed in **several processes** at the same time (`web.totals_workers` — processes, not threads: Python only uses more than one core in this kind of work with processes). With more than 40 unread reports (first opening on the server or after clearing the cache) the reading runs **in the background**: the Totals tab shows "Computing the totals… X of Y" with a progress bar and refreshes by itself, and the rest of the panel keeps responding; the CSV is available when it ends.
- **Network — Latest reading × Server totals:** two tabs at the top of the Network screen. **Latest reading** is the matrix (latest reading of each device). **Server totals** (`/?view=totais`) adds up the problems (critical and warning) of **all** reports in the `reports/` folder — without the executive report and, if there are real collections, without the demos — counting **each problem only once**: same module, device, object and description, with the numbers set aside ("CPU 87%" and "CPU 95%" on the same device are the same problem). For each one it shows the worst severity seen, how many times it appeared, first and last time and the link to the latest report; **open** = appeared in the latest report of that module that checked the device, **resolved** = the device was checked afterwards without the problem. Cards (distinct problems, critical, warnings, open, devices), totals **per module** and **devices with the most problems** (clicking filters the device). **Tag filter:** lists all tags already created (with the number of devices) to check; with **two or more** checked, **OR** (devices with any of them) or **AND** (only those with all) appears. The filter stays in the URL (`/?view=totais&t=core&t=pe&op=and`), so it can be bookmarked. **Period:** All or the last 7, 15, 30, 45, 60 or 90 days (only reports of the period count). **Status:** All, **open only** or **resolved only** (cards and tables then count only the chosen status). **⬇ CSV** downloads the problem list with the current filters (`;`, UTF-8 with BOM — opens directly in Excel; text that would start with `=`, `+`, `-`, `@`, tab or CR gets a leading apostrophe, so it never becomes a formula; recorded in the audit log as `exportar-totais`). **Evolution — open problems per day:** line chart with the open and the open critical ones on each day of the period (up to 90 days; open on the day = it was in the last report of the module that checked the device up to the end of that day), with the comparison from the first to the last day (▼ improving / ▲ worsening) and **See data**. On the chart, **Total** / **Per module** (one line per module, the 7 with the most volume). When the trend is up, **Where the increase came from** lists the 5 devices and the 5 problem types that grew the most between the first and the last day. **Most repeated problems (open)**: the same type (module + description without numbers) on several devices — candidates to fix in bulk, ignore or downgrade. The totals result stays in memory while reports, tags and filters do not change (the next openings are immediate). Each report's reading is kept in a **disk cache** (`state/cache/relatorios/`, one JSON per report, redone when the HTML changes; those of deleted reports are cleaned every hour) — after restarting the service, the totals do not need to reread all the HTML. Respects group permissions (only reports the user can see count).
- **Problem handling (Actions menu):** with a module report opened **through the panel**, each issue gets the **Handle ▾** button (full access, or a group with **run** on the module; read-only only sees). The options apply to the **same problem on the same device** (module + device + object + description, numbers set aside) and take effect on the module's **next run**:
  - **Resolved** — the next run checks. If the problem disappeared (device checked), the mark becomes **validated**. If it remains, it comes back in the report with the warning "solution not validated" and the mark changes to **Solution not validated, check report XYZ.** (link to the report). An unreachable device does not validate: it stays waiting.
  - **Ignore** — the problem leaves the issues, the count and the status; it shows at the end of the report in **Suppressed/Ignored problems** (with who ignored it and the comment) until the mark is removed.
  - **Change severity** — only on that device: Critical, Warning or Info. The report shows the new severity with **▲** (raised) or **▼** (lowered); hovering shows "Severity raised/lowered from X to Y by user on date". Downgraded to Info it stays listed in the issues (with the arrow), but does not count as a warning.
  - **Ready-made comments** in the dialog (a click fills it): `web.marks_comments` in `settings.yaml` (list; `[]` turns it off). **Undo** in the confirmation notice (8 s): restores the previous mark or removes the new one. On the **Handling** screen, each line has an expandable **History**.
  - In the **Handle ▾** dialog: **Enter** saves and **Esc** cancels; the **history** of that problem (previous marks, who, when, comment and validation result) shows in the dialog itself; when saving or removing, a short notice confirms it in the corner of the screen.
  - The **Handling** screen lists the active and the not-validated marks (or the whole history), with the report where it was marked, the note and **Remove**. Everything goes to the audit log (`tratativa`, `tratativa-removida`). It lives in `state/tratativas.json` (660, group of `general.state_group`) and goes into the `state/` backup. The report HTML file does not change: the button only shows when opened through the panel; opened from disk or as PDF, the report stays static (arrows, warnings and the suppressed section are already written). Each device's detail tables still show the original measurement.
- **Pagination:** Totals (problems), Reports, Handling, Schedule runs, Audit and Devices show **20** items per page, with **Per page: 20 · 50 · All** (the choice is kept in the session) and the counter "Showing 1–20 of N". Filters still apply when changing pages.
- **Performance:** the panel only rereads `settings.yaml` and the inventory when the files change, and reads YAML with the C loader (libyaml) when available.
- **New version notice:** for full-access users, a banner at the top of the panel warns when there is a release newer than the installed one (with the update commands). The check reads the repository tags with `git ls-remote` in the installation folder (read-only, uses the same credentials as `git pull`), in the background and at most every 6 h; without access to the repository, it shows nothing. Turn it off: `web.update_check: false`.
- **Schedule runs (Settings → Schedules):** each schedule run — by cron, by the "run now" button or on the terminal — is recorded in `state/schedule_runs.jsonl` with start, origin (schedule/cron, panel — user, terminal), duration, result (OK, warning, critical, error) of each module and the link to the generated report. The **Schedule runs** table filters by schedule and result; the schedule list shows each one's **last run**. **Interrupted** = started and did not finish within 6 h. Full-access users also see the cron output (`logs/schedule.log`, last 1,500 lines). **Schedule that did not run:** if an active schedule passed its expected time (with 20 min of tolerance) without any recorded run, full-access users see a warning on the **Network** screen and in Schedules, with the expected time, the last run and the likely reason (cron not installed, outdated or unreadable; with the right cron, see the cron output). It only counts times after recording started (`state/schedule_runs.jsonl.since`), so it does not flag the past. **Run duration:** chart of the last 30 days with one line per schedule (up to 8; average, maximum and latest of each), points with a red outline on those that ended in error/critical; the "Schedule" filter shows a single one.
- **Theme and TV mode:** in the menu, between the access type and **Log out**: the theme button toggles **Automatic → Light → Dark** and is saved per user (applies on any computer); **TV mode** opens the Network screen for a wall screen — dark, larger font, clock, only the essentials (the matrix and the last run of each module) and automatic reload every `web.tv_refresh` seconds (default 120; `?refresh=60` and `?theme=light` in the URL). The session renews on each reload, so the TV does not leave the panel.
- **Reports — multiple-selection filters:** the free text also searches the tags of the report's devices and the run filters; `#tag` searches the exact tag. **Tags**, **Devices** and **Modules** are checkbox lists (with search when the list is long and **clear**): check as many as you want. With **two or more tags**, the choice **OR** (devices with any of them) or **AND** (only those with all) appears; several devices or several modules are always **OR**. The filter stays in the URL (`/relatorios?t=core&t=pe&op=and&h=CORE-HW-01&modulo=system&modulo=environment`); `?tag=x` still works. Tags show on each line (a click filters). **Problems in the latest reading** (above the list, open when there is a filter): critical and warning issues of the latest report of each module in the filter, only for the devices in the filter. The same problem on the same device (same object and description, numbers set aside) that appears in more than one module — e.g. an unreachable device in System and in Environment — is listed only in the **first module** of the priority order (default: BGP, IGP & MPLS, System, Environment, GPON, BNG, CGNAT; configurable in `web.module_priority`), with "also in: …"; the others get a **REPEATED** line with the link to the first one. **Period:** All, last 24 h, 7 days, 30 days or **chosen dates** (from/to), combinable with the lists — applies to the list and to the problems. **Export for a ticket:** in the problems section, **⬇ CSV** (`;`, UTF-8 with BOM — only the unique problems, with the "also in" column; cells that would start with `=`, `+`, `-` or `@` get an apostrophe, so Excel does not run a formula coming from the device text) or **⬇ PDF** with an optional title (e.g. "Ticket 12345"), logo, applied filter, who generated it and the tables per module (needs Chromium, like the other PDFs); recorded in the audit log (`exportar-problemas`). **Saved filters:** with a filter applied, **Save this filter** with a name (e.g. "Core South"); saved filters show at the top of the screen, only for your user (up to 30; the same name replaces; ✕ deletes).
- **PDF and executive report:** in **Reports**, each report has **Generate PDF** (or **Regenerate PDF**), with an optional title at the top (up to 50 characters), the option "only devices with problems" and the PDF opening **in a new tab** — same Chromium/Chrome as `--pdf`. Devices → **Executive report** generates the executive report (last 24 h/7/15/30/60/90 days or a date range, modules, PDF with title, JSON) and lists those already generated; the option is still also in **Runs**. The run screen shows buttons to open the generated report, PDF and JSON.
- **Audit:** each login, login failure and change goes to `logs/web-audit.log` (user, IP, action, target — never passwords), visible in **Audit** to full-access users. Since 1.16.0 the *Action* column shows a readable label in the viewer's language ("Backup generated", "Login failed"; hovering shows the written key, such as `backup-gerado`), search matches the label or the key and the exported CSV has headers in the language, the key and the label. The file keeps the key (the SHA-256 chain and the signature depend on the written text). Problem CSVs (Totals and Reports) also come with headers, status and severity in the exporter's language, and the notes the panel itself writes in the firewall ("allowed from the failure list") and the server block reason show translated.

Optional configuration in `settings.yaml`:

```yaml
web:
  session_hours: 8        # session length
  cookie_secure: auto     # auto: Secure when the access arrives over HTTPS (nginx X-Forwarded-Proto); true/false fixes it
  hsts: true              # Strict-Transport-Security on HTTPS responses
  http_notice: true       # warning for administrators when the panel is accessed without HTTPS
  behind_proxy: true      # client IP from nginx's X-Forwarded-For (or X-Real-IP)
  trusted_proxies: []     # besides loopback, proxies whose headers count (e.g. [10.9.0.5/32])
  proxy_hops: 1           # proxies in front of the panel (2 = load balancer + nginx, with $proxy_add_x_forwarded_for)
  require_2fa_admin: false # true = every full-access user needs the authenticator app (default: 2FA per user)
  mfa_notice: true        # banner at the top for those without 2FA
  tv_refresh: 120         # TV mode: reloads every N seconds (30 to 3600)
  update_check: true      # new version notice for full-access users (git ls-remote every 6 h)
  module_priority: [system, environment, bgp]   # Reports → problems: where the repeated one stays (the other modules come after, in the default order)
  marks_comments:         # ready-made comments of the "Handle" dialog (list; [] turns it off)
    - Manutenção programada
    - Falso positivo
    - Equipamento em desativação
    - Chamado aberto com a operadora
    - Corrigido em campo
    - Aguardando janela de manutenção
```

The PHP panel (`web/index.php`, README section 2.3 — Mode A) is still available as a viewer without login; with the web
panel, it can be disabled. Since 1.14.0 it follows `general.language` too, or `'language'` in `web/config.php` (env `NOC_LANG`).


**Blocking on the server too (nftables or fail2ban).** With `web.firewall.server_ban.method`, blocks from
`min_block` up (default 1 day; manual ones from it up or without a limit too, `manual: true`) are stopped in the system's
firewall, before nginx — the IP does not even reach the panel. The panel runs without root, so a root component
applies them, installed once:

```bash
sudo scripts/install_server_ban.sh nftables      # or: fail2ban · remove to turn off · --dry-run to see
```

and, in `config/settings.yaml`:

```yaml
web:
  firewall:
    server_ban: {method: nftables, min_block: 1d}
```

| Method | How it works | Unblocking in the panel |
|---|---|---|
| `nftables` | A 1-minute timer runs `/usr/local/sbin/noc-toolkit-nft-sync` (root:root copy of `scripts/nft_sync.py`, standard library only — root never runs code from the installation folder). It reads `state/web_firewall.json` and rebuilds the `inet noc_toolkit` table at once: `ban4`/`ban6` sets with each block's expiry and `drop` on the `ports`. Accepts networks. Check: `sudo nft list table inet noc_toolkit` | leaves on the next sync (up to 1 min) |
| `fail2ban` | The panel writes `… noc-toolkit BAN <ip>` to `logs/web-firewall.log`; the `noc-toolkit` jail (`maxretry = 1`, `bantime` = the installer's `--bantime`, action `nftables-multiport`) blocks. IPs only (networks: use nftables). Check: `sudo fail2ban-client status noc-toolkit` | fail2ban does not read unblocks: the panel shows the command `sudo fail2ban-client set noc-toolkit unbanip IP` |

**Sync status** (Firewall screen, "Server block" box, and `web-firewall list`): the
synchronizer writes to `/run/noc-toolkit/nft-sync.json` when it ran, whether it worked and a signature of what it applied
(blocks, country and ports). The panel compares it with what should be there: **Synchronized**; **Waiting for
sync** (changed less than 1 min ago, or ports differ between settings.yaml and the installer's `--ports`);
**Sync stopped** (more than 3 min without running: check the timer); **Error** (with the `nft` message); **Not
installed**. With fail2ban the panel cannot read the state (only root can) and shows the command to check it.

**Country blocking** (`web.firewall.geo.allow_countries`, e.g. `[BR]`): only these countries open the panel; those coming
from elsewhere get "Access blocked" (403). Private networks, loopback and the **allow list** always pass — use it for a
technician outside the country. Each country's networks come from ipdeny.com's aggregated lists (`geo.source_v4`/`source_v6` for
another https source with `{cc}`) and live in `state/geoip/allow.json`:

```bash
noc-toolkit web-firewall geo-update                    # downloads the networks of the countries in settings.yaml
noc-toolkit web-firewall geo-update --from-file BR=br.txt   # server without internet: one network per line
```

or the **Update networks** button on the screen. Update every week — the installer adds a timer (Monday, 4 a.m., as the
panel user, never root):

```bash
sudo scripts/install_server_ban.sh geo      # noc-toolkit-geo-update.timer; "remove" takes it off
```
The Firewall screen shows the **Automatic update of the country lists** box: **Up to date**, **Last one failed**
(with the error), **Stopped** (more than 8 days without the schedule running) or **No schedule**, the date of the last
automatic update and the last 5 updates from any origin (schedule, command line or panel
button, with who clicked). History in `state/geoip/updates.json`; `web-firewall list` shows the same summary.

**Country of each IP.** The login failure list, the active blocks and the home screen warning show the country of each
IP (green = allowed country, orange = outside it; "local network" for private ones). It comes from the **DB-IP lite** database (CC BY 4.0,
"IP Geolocation by DB-IP"), downloaded by the same `geo-update` (button or timer) once a month to
`state/geoip/countries.bin`; it works even without country blocking. Turn it off: `web.firewall.geo.lookup: false`. Server
without internet: `geo-update --lookup-file dbip-country-lite-YYYY-MM.csv.gz`. So as not to lock everyone
out: **without the list, nobody is blocked by country** (the screen warns), and a downloaded list that is too small (fewer
than 20 networks) is refused, keeping the previous one. With `server_ban.method: nftables` (and `geo.server: true`, the default), the
country also applies in nftables (only on the panel ports); fail2ban does no country blocking.

The allow list applies here too: what goes into it leaves the server block. On the screen, a block that is also on the
server gets the **server** label. `logs/web-firewall.log` records BAN/UNBAN with both methods.

### `web-firewall` — panel IP blocks and allow list

The same state as the Settings → Application firewall menu. Useful to unblock yourself when the panel refuses your
IP (run it in the installation folder, as the service user):

```bash
noc-toolkit web-firewall                           # = list: 24 h failures, active blocks and allow list
noc-toolkit web-firewall unblock 203.0.113.9
noc-toolkit web-firewall allow 10.10.0.0/16 --note "NOC network"
noc-toolkit web-firewall disallow 10.10.0.0/16
noc-toolkit web-firewall block 198.51.100.0/24 --duration 7d --note scanner
noc-toolkit web-firewall nft-sync --print          # rules nftables would get
noc-toolkit web-firewall geo-update                # networks of the countries in web.firewall.geo.allow_countries
```

| Option | Description | Default |
|---|---|---|
| `list` / `unblock` / `block` / `allow` / `disallow` / `nft-sync` / `geo-update` | Action (`list` also shows the policy and the server block; `nft-sync` applies to nftables — as root, prefer the installer's timer) | `list` |
| `IP_OR_NETWORK` | IP or network (CIDR) for the actions | — |
| `--duration` | `block`: `10m`, `1h`, `1d`, `7d`, `30d` or `perm` (no limit) | `1h` |
| `--note TEXT` | Reason (`block`/`allow`) | — |
| `--print` | `nft-sync`: only shows the rules, without applying | — |
| `--from-file COUNTRY=FILE` | `geo-update`: the country's networks from a file (one per line), without downloading; repeat for several countries | downloads from ipdeny.com |
| `--lookup-file FILE` | `geo-update`: local country database (CSV `start,end,country`, the DB-IP lite `.csv.gz`), without downloading | downloads from db-ip.com |
| `--force` | `geo-update`: downloads the country database even if the local one is from this month | — |

Everything goes to the Audit log with the system user and IP `cli`.

### `backup` and `restore` — full data backup

Full application backup as `.tar.gz`, through the panel's Settings → **Backup** menu (full access) or the command line:

```bash
noc-toolkit backup                                   # state/backups/noc-toolkit-backup_YYYYMMDD_HHMMSS.tar.gz
noc-toolkit backup --with-reports --label before-migration
noc-toolkit backup --auto                            # what cron runs: backup.auto + sending per backup.remote
noc-toolkit backup --send noc-toolkit-backup_20261211_101500.tar.gz   # only sends an existing one
noc-toolkit backup --decrypt noc-toolkit-backup_20261211_101500_automatico.tar.gz.enc   # decrypts one downloaded from the destination
noc-toolkit backup --verify                          # restore test of the latest one at the destination (without restoring)
noc-toolkit backup --verify --local                  # same with the latest in state/backups
noc-toolkit backup re-encrypt --dry-run              # lists the .enc with old scrypt (state/backups)
noc-toolkit backup re-encrypt --remote               # rewrites those in state/backups and on the external server
noc-toolkit restore FILE.tar.gz.enc                  # restores an encrypted one (password from NOC_BACKUP_ENCRYPTION_PASSWORD or asks)
noc-toolkit restore state/backups/noc-toolkit-backup_20261211_101500.tar.gz --check   # only checks
noc-toolkit restore state/backups/noc-toolkit-backup_20261211_101500.tar.gz           # asks for "RESTAURAR"
noc-toolkit restore FILE.tar.gz -y                   # no question (scripts)
```

| Option | Description | Default |
|---|---|---|
| `--with-reports` (`backup`) | Includes the reports folder (can get large) | no |
| `--label TEXT` (`backup`) | Identification in the file name | — |
| `--auto` (`backup`) | Automatic backup: generates it with the `automatico` label (reports per `backup.auto.with_reports`), deletes the automatic ones beyond `backup.auto.keep` and, with `backup.remote.enabled`, sends it and applies the remote retention. Result in `state/backup_auto.json` and in the audit log; exit code 1 if the backup or the sending fails | — |
| `--verify [NAME]` (`backup`) | Restore test without restoring (what cron runs): downloads the latest backup from the external server (or NAME), decrypts it if it is `.enc`, checks the manifest, the SHA-256 and size of each file and the presence of `config/settings.yaml` and `inventory/devices.yaml`, and deletes the copy. A failure opens the panel alarm; success closes it. Exit code 1 on failure | — |
| `--local` (`backup`) | With `--verify`: uses `state/backups` instead of the external server (default when `backup.remote` is off) | — |
| `--decrypt FILE` (`backup`) | Decrypts a `.tar.gz.enc` into a `.tar.gz` next to it (password from `NOC_BACKUP_ENCRYPTION_PASSWORD` or asked on the terminal). `restore` decrypts by itself | — |
| `--send FILE` (`backup`) | Only sends an existing backup (name in `state/backups` or a path) to the `backup.remote` server | — |
| `re-encrypt [FILE...]` (`backup`; the files are the `files` argument) | Rewrites the encrypted backups (`.tar.gz.enc`) with the current scrypt parameters (since 1.11: N=2^17, r=8, p=1; up to 1.10: N=2^15). Without FILE, all `.enc` in `state/backups` with weaker parameters; with FILE (name in `state/backups` or a path), only those. Decrypts and encrypts as a stream, without the plain backup on disk, and only replaces the file after checking the original's tag (wrong password or altered file: error, original intact); keeps the file date. Password from `NOC_BACKUP_ENCRYPTION_PASSWORD` (or asked on the terminal). Audit `backup-recifrado` | — |
| `--remote` (`backup re-encrypt`) | Also the `.enc` on the external server: downloads each one, rewrites it and sends it back with the same name (the remote one is only replaced if everything works) | only `state/backups` |
| `--force` (`backup re-encrypt`) | Rewrites even those already with the current parameters (new salt and nonce) | only the old ones |
| `--dry-run` (`backup re-encrypt`) | Only lists what would be rewritten (those on the external server are only checked after downloading) | — |
| `--check` (`restore`) | Only checks the file (manifest, paths), without restoring | — |
| `-y`, `--yes` (`restore`) | Does not ask for confirmation | — |
| `--with-php-config` (`restore`) | Also restores `web/config.php` (PHP code the PHP panel loads with `require`). Without the option, the current one stays and the backup's is listed as not restored | does not restore |
| `--no-hostkeys` (`restore`) | Does not check the SSH host keys of all devices afterwards | checks, if `ssh.auto_hostkeys` |

| Goes into the backup | Does not |
|---|---|
| `config/`, `inventory/`, `.env` (passwords), `state/` (history, panel users with 2FA, groups, host key alerts), `web/config.php`, a copy of `logs/web-audit.log`, the known_hosts (`ssh/known_hosts`, from `ssh.known_hosts_file`); reports only with `--with-reports` | `state/backups/` (other backups), panel run outputs (`state/web_jobs/`), **the panel session keys (`state/web_secret.key` and `state/web_secret.prev.key`)**, the block counters (`state/web_throttle.json`), `.venv` and the code |

- The file has a `MANIFEST.json` with the SHA-256 of each file. The restore **checks everything before writing**
  (refuses absolute paths, `..`, links and anything outside the folders above) and **first makes a backup of the current
  state** (`..._antes-da-restauracao.tar.gz`).
- Existing files are swapped atomically (keep owner and ACL); new `.env` and `state/` files get 600.
- **`web/config.php`** is PHP code (the PHP panel does `require` on it): it is only restored with `--with-php-config` (CLI) or
  with the **Also restore web/config.php** option checked (panel, server backup or by file). From the external
  server, never.
- Backups **contain the passwords**: `state/backups` has permission 700 and the files 600. In the panel, downloading, restoring and
  deleting ask for the user's password (restoring also asks to type `RESTAURAR`).
- After restoring, restart the panel: `sudo systemctl restart noc-toolkit-web`.
- **Session key:** `state/web_secret.key` signs the panel session cookies; whoever has the key can
  impersonate any user (without password or 2FA). So it **never goes into the backup**, the one from an old backup is
  ignored on restore and the restore **deletes the current key**: the panel generates another when restarting and everyone logs in
  again. To replace it by hand (e.g. after an old backup left the server): `noc-toolkit web-user rotate-key` and
  restart the panel. The panel also fixes the file permission to 600 when starting.
- **Host keys:** only the backup's keys for devices not yet in known_hosts are added (no key already
  stored is replaced); then `hostkeys scan` runs on all (writes the missing ones, alerts on changed ones).

#### Automatic backup and external server

In the panel, Settings → **Backup** has two tabs: **Backup** (generate now, local automatic backup, external
server and the list with download, send and delete) and **Restore** (restore a backup from the server or an uploaded file).

- **Local automatic backup** (`backup.auto` in `config/settings.yaml`): daily or weekly, at the chosen time,
  keeping the most recent `keep` automatic ones in `state/backups` (manually generated ones are never deleted by the retention).
  Saving installs the line in the service user's crontab, in a block of its own (installing the schedules does not touch it):
  `M H * * D cd <installation> && flock -n /tmp/noc-toolkit-backup-auto.lock noc-toolkit backup --auto >> logs/backup.log 2>&1`.
  **Run now** runs the same process in the background. The screen shows the result of the last run.
- **External server** (`backup.remote`): each automatic backup is also sent to the destination. Protocols:

| Protocol | Fields | Notes |
|---|---|---|
| `ftp` | server, port (21), user, password, folder, `tls` (explicit FTPS, recommended), `passive`, `tls_verify`, `tls_fingerprint`, `ca_file` | creates the folder if missing; sends as `.part` and renames at the end; FTPS checks the certificate (below) |
| `sftp` | server, port (22), user, password and/or SSH key (`key_file`), folder | checks the host key in known_hosts; creates the folder; sends as `.part` and renames |
| `scp` | like SFTP | the folder must exist; **does not delete** old ones (remote retention unavailable) |
| `s3` | bucket, region, prefix (`path`), `endpoint` (S3 compatible: MinIO, Wasabi...; empty = AWS), access key and secret key | own AWS SigV4 signature (no new dependency); AWS uses `bucket.s3.<region>.amazonaws.com`, a custom endpoint uses the `/<bucket>/` path |

  Secrets only in `.env`: `NOC_BACKUP_REMOTE_PASSWORD`, `NOC_BACKUP_KEY_PASSPHRASE` (SSH key passphrase, if any),
  `NOC_BACKUP_S3_ACCESS_KEY`, `NOC_BACKUP_S3_SECRET_KEY`. The panel fields never show the stored value (blank
  keeps it). `keep` at the destination deletes only automatic backups (`*_automatico.tar.gz`); if the remote retention fails, the sending
  still counts and the failure shows as a note. **Test sending** sends and deletes a small test file.
  Unknown host key on SFTP/SCP: the test shows the fingerprint and the **Trust this key** button (writes it to
  known_hosts only if the key is still the same); a key different from the stored one is always refused.
  **FTPS certificate** (TLS 1.2 or newer): by default (`tls_verify: true`) the certificate must be signed
  by a system CA, or by the one in `ca_file` (PEM, absolute path), and be valid for the name in `host`. A server with a
  self-signed certificate: the test shows the SHA-256 fingerprint and the **Trust this certificate** button, which writes
  `tls_fingerprint` (only if the certificate is still the same); with it, only that certificate is valid, checked on the
  control channel and on each data channel, and a different certificate is refused. You can also paste the fingerprint
  (`openssl x509 -noout -fingerprint -sha256 -in cert.pem`). `tls_verify: false` without a fingerprint accepts any
  certificate (warning on the Backup tab: whoever is in the path gets the password and swaps the backups).
- In the backup list, **Send to the external server** sends an existing backup right away.
- **Encryption** (`backup.remote.encrypt: true`): the backup leaves the server as `.tar.gz.enc`, encrypted with
  AES-256-GCM and a key derived from the password by scrypt (N=2^15, r=8, p=1); the GCM tag checks the whole file (wrong
  password or altered file produce no output). Password in `NOC_BACKUP_ENCRYPTION_PASSWORD` in `.env`: in the panel,
  **Generate strong password** (shown once, only to whoever generated it and for up to 2 minutes; never goes in the cookie or the URL) or set your own (minimum 12), both ask for your panel password. **Keep the
  password off the server**: without it the encrypted backups cannot be restored. Changing the password does not re-encrypt the
  old ones. The scrypt parameters are in each file's header: since 1.11 new ones use N=2^17 (128 MiB
  to derive the key, the minimum recommended by OWASP); old ones (N=2^15) still open and are rewritten with
  `noc-toolkit backup re-encrypt` (see the options above).
- **Encrypted local backups** (`backup.encrypt_local: true`, or **Encrypt local backups** on the Backup tab): every
  backup generated in `state/backups` (manual, automatic, CLI and the copy made before a restore) comes out as
  `.tar.gz.enc` with the same `NOC_BACKUP_ENCRYPTION_PASSWORD` password; the plain `.tar.gz` is deleted when the
  encryption ends. Without the password in `.env` the backup is not generated (error), except the copy before the restore, which uses the password
  typed to decrypt or comes out plain with a warning. Restoring and testing decrypt into a temporary copy, deleted at the
  end. The external sending sends the `.enc` as is (does not encrypt twice). Off (default), local backups stay
  plain as before.
- **Automatic encryption** (default `backup.remote.encrypt: auto`): sending is encrypted whenever the
  `NOC_BACKUP_ENCRYPTION_PASSWORD` password exists; without it, the Backup tab shows the warning "backups leave the server WITHOUT
  encryption". `true` requires the password (without it, nothing is sent); `false` never encrypts. The tab also warns about FTP without TLS.
- **S3 over HTTPS only** (since 1.11): an `http://` endpoint is refused (not saved through the Backup tab, and sending, listing and
  downloading fail with "S3 endpoint over http:// blocked"), because without TLS whoever is in the path reads and swaps the
  backups. Lab only (local MinIO, for example): `backup.remote.allow_http: true` (or **Allow http://
  endpoint** on the tab), with a permanent warning. S3 also does not follow redirects: the signature (`Authorization`)
  would go along to another address.
- **Restore from the external server** (Restore tab): **List backups on the external server** connects to the destination
  (FTP, SFTP or S3; SCP does not list) and shows the toolkit backups, encrypted or not. **Download and restore** asks for your
  password and `RESTAURAR`, downloads to `state/backups` (a partial file never gets the final name), decrypts with the
  `.env` password (or the one given, on a new server) and restores like the others. Restoring from a file also accepts
  `.tar.gz.enc`. Only encryption proves that the backup was generated by someone who has the password (the manifest SHA-256 only
  checks the file against itself), so, to keep whoever controls the destination or intercepts the connection from swapping
  the backup: an `.enc` file with unencrypted content is always refused; an unencrypted backup is refused when
  the encryption password is configured (it shows in the list as "unencrypted: refused"); without a password
  configured, it is only restored by checking **Restore even without encryption**. `web/config.php` never comes from the
  external server. Refusals stay in the audit log (`backup-externo-recusado`). The external server restore test
  fails (alarm) in the same cases of a swapped file or no encryption with the password configured.
- **Restore test** (Restore tab, `backup.verify`): **Test the latest backup now** (from the external
  server, or local if it is off), **Test** on each backup of the local and external lists, and the **periodic
  test** (daily or weekly, at the chosen time, a `noc-toolkit backup --verify` line in the same crontab block as the
  automatic backup). Nothing is restored: the downloaded/decrypted copy stays in a temporary folder in `state/backups` and is
  deleted at the end. The screen shows the last result and the history (last 30 in `state/backup_verify.json`).
- **Backup alarm**: a test that fails opens an alarm in **red, at the top of every screen, for all
  administrators**, with the failure and the **Acknowledge alarm** button (with an optional note). Acknowledged, it becomes a
  notice "waiting for a successful restore test" (also for all administrators) and keeps counting the
  new failures, without going back to red. The first successful test, manual or periodic, closes the alarm (the
  record of the last alarm stays on the tab). Audit: `backup-teste-restauracao` (with the result and the change in the alarm),
  `backup-alarme-reconhecido`, `backup-teste-restauracao-config`.
- **Notice on the Network screen** (full access): the last automatic backup failed (with the reason, including the sending) or is
  late (more than a day, or a week for weekly, plus 3 h of tolerance, without running).
- Audit: `backup-automatico-config`, `backup-externo-config`, `backup-externo-teste`, `backup-externo-confiar`,
  `backup-automatico`, `backup-automatico-falhou`, `backup-enviado-externo`, `backup-envio-externo-falhou`,
  `backup-cifra-senha`, `backup-externo-baixado`, `backup-externo-baixar-falhou`.

**Append-only audit log.** Generating, downloading, sending, restoring and deleting a backup (and the failures and wrong passwords) go
to Settings → **Audit**; from the command line, with the system user and IP `cli`. The `logs/web-audit.log` log has no
delete or edit function in the panel or the CLI, and **a restore never replaces it** (the backup copy is only for
reference). Each line carries the SHA-256 of the previous one (`prev`): the Audit menu shows "Log intact" or the line where the
chain breaks, if someone touches the file from outside. `scripts/install_web.sh` applies `chattr +a` to the file —
not even the owner can delete or rewrite it; only root, by removing the attribute (`sudo chattr -a`). On an existing installation:

```bash
sudo chattr +a /opt/sistemas/noc-toolkit/logs/web-audit.log && lsattr /opt/sistemas/noc-toolkit/logs/web-audit.log
```

`cleanup` does not touch this file; if you use `logrotate` on the `logs/` folder, leave it out (with `+a` the rotation fails).

**HMAC signature (1.5.0).** The chain alone does not stop someone who has the file from rewriting a line and rebuilding the
whole chain consistently. So each new line also carries `mac` = HMAC-SHA256 of the line, with the key
`logs/.web-audit.key` (600, created on the first write, **never goes into the backup**). The Audit screen shows how many
lines have a verified signature, those from before the signature, those signed with a key that is not on the server
(a log brought from another machine) and, if any does not match, the line. **Copy off the server:**
`general.audit_syslog: true` also sends each record to syslog (`noc-toolkit-audit`, facility AUTHPRIV);
forward it to a central log server (rsyslog/journald) to have a copy that whoever touches the toolkit
files cannot reach.

---

## 20. Environment variables

They can go in the `.env` file in the project folder (protect it with `chmod 600 .env`).

| Variable | Use |
|---|---|
| `NOC_SSH_USER` / `NOC_SSH_PASSWORD` | Credential of the `default` profile (names defined in `settings.yaml`) |
| `NOC_JUNIPER_USER` / `NOC_JUNIPER_PASSWORD` | Credential of the example `juniper` profile |
| `NOC_SSH_KEY_PASSPHRASE` | SSH key passphrase, if the profile uses `key_passphrase_env` |
| `NOC_TOOLKIT_SETTINGS` | Default path of `settings.yaml` |
| `NOC_TOOLKIT_INVENTORY` | Default path of the inventory |

Password lookup order: **environment variable → keyring → interactive prompt**. The prompt only shows if there is a terminal.

---

## 21. Exit codes

| Code | `bgp`, `ospf-mpls`, `system`, `environment`, `gpon`, `bng` | `bgp-discover`, `ospf-mpls-discover` | `check-config`, `executive-report`, `inventory-import` / others |
|---|---|---|---|
| `0` | All OK (or only INFO) / `--dry-run` | Written successfully / `--dry-run` / `--demo` | OK |
| `1` | There are WARNINGS | Written, but a device failed | — |
| `2` | There are CRITICAL issues | — | — |
| `3` | Configuration/execution error, no target | No device updated, no filter/`--all`, configuration error | Error (e.g. `--since` after `--until`) |

```bash
noc-toolkit bgp -r borda -q
case $? in 0) echo OK;; 1) echo WARNING;; 2) echo CRITICAL;; *) echo ERROR;; esac
```

---

## 22. Generated files

| File | Generated by | Permission |
|---|---|---|
| `reports/bgp_health_YYYYMMDD_HHMMSS.html` | `bgp` | 640 |
| `reports/bgp_health_YYYYMMDD_HHMMSS.json` | `bgp --json` | 640 |
| `reports/bgp_health_..._DEMO.html` | `bgp --demo` | 640 |
| `reports/ospf-mpls_health_YYYYMMDD_HHMMSS.html` / `.json` | `ospf-mpls` / `ospf-mpls --json` | 640 |
| `reports/system_health_YYYYMMDD_HHMMSS.html` / `.json` | `system` / `system --json` | 640 |
| `reports/executivo_quedas_<start>-<end>_<date-time>.html` / `.json` | `executive-report` | 640 |
| `state/history.json` | `bgp`, `ospf-mpls` and `environment` (without `--no-history`; includes the `environment` interface counters) | 600 |
| `reports/environment_health_YYYYMMDD_HHMMSS.html` / `.json` | `environment` / `environment --json` | 640 |
| `reports/gpon_health_YYYYMMDD_HHMMSS.html` / `.json` | `gpon` / `gpon --json` | 640 |
| `reports/bng_health_YYYYMMDD_HHMMSS.html` / `.json` | `bng` / `bng --json` | 640 |
| `state/bng_cache.json` | `bng` on Huawei with `ip-pool-group` (group members, reread every `pool_group_cache_hours`) | 600 |
| `state/events.jsonl` | `bgp`, `ospf-mpls`, `system`, `environment`, `gpon` and `bng` (without `--no-history`) | 600 |
| `state/events_arquivo/YYYY-MM.jsonl.gz` | events older than `general.events_archive_days` days | same as `events.jsonl` |
| `inventory/devices.yaml` (created or updated) | `bgp-discover`, `ospf-mpls-discover`, `inventory-import` | keeps the original (640 if created) |
| `inventory/devices.yaml.bak-YYYYMMDD_HHMMSS` | `bgp-discover`, `ospf-mpls-discover`, `inventory-import` (without `--no-backup`) | keeps the original |
| `logs/noc-toolkit.log` (rotation 5 × 5 MB, passwords masked) | all | — |

---

## 23. Everyday recipes

```bash
# First setup
cp config/settings.example.yaml config/settings.yaml
cp inventory/devices.example.yaml inventory/devices.yaml
noc-toolkit keyring-set default
noc-toolkit check-config

# Fill the inventory with the real peers (once, then periodically)
noc-toolkit bgp-discover -r borda --dry-run
noc-toolkit bgp-discover -r borda

# Fill the inventory with the expected IGP, LDP, LSPs and L2 services
noc-toolkit ospf-mpls-discover -r core --dry-run
noc-toolkit ospf-mpls-discover -r core

# Morning check of the edges
noc-toolkit bgp -r borda --open

# Box health (CPU, memory, disk, logs, alarms)
noc-toolkit system -r core -r borda --open

# Hardware and physical layer: power supplies, fans, temperature, optical signal and CRC
noc-toolkit environment -r core -r borda --open

# OLTs: PONs down, ONUs in LOS/dying-gasp and bad signal
noc-toolkit gpon -r olt --open

# BNGs and CGNAT: subscribers, pools, RADIUS, licenses, NAT sessions
noc-toolkit bng -r bng -r cgnat --open

# MPLS core health (IGP + LDP + TE + SR)
noc-toolkit ospf-mpls -r core --open

# L2 customers (VPLS/VPWS) on the PEs, with drops since the last check
noc-toolkit ospf-mpls -r pe -F vpls -F vpws --open

# After maintenance on a Datacom aggregation link
noc-toolkit ospf-mpls -p datacom -s "Filial Norte" --open

# Full check with history
noc-toolkit bgp --json -q --open

# Incident on a transit: evidence with raw outputs
noc-toolkit bgp -t transito --include-raw --json --open

# Weekly drop report for management
noc-toolkit executive-report --days 7 --open

# After a maintenance window on a PE
noc-toolkit bgp -d PE-CSC-01 --open

# Device throwing errors: investigate
noc-toolkit bgp -d BORDA-HW-01 -v
tail -50 logs/noc-toolkit.log

# Reports and terminal output in English for one run
noc-toolkit --lang en system -r core --open
```

---

### `schedule` — schedule runs by tag

```
noc-toolkit schedule {list|run|crontab} [JOB...] [--file FILE] [--all] [--dry-run] [--log FILE]
```

| Option | Description | Default |
|---|---|---|
| `list` (`action`) | Jobs in the file, with modules, filters, times (in cron) and how many devices each one takes | — |
| `run JOB...` (`jobs`) | Runs the given jobs now: each module of the job, in sequence, with its filters | — |
| `crontab` | Generates the cron lines (one per time), with `flock` so the same job does not run twice | — |
| `--file FILE` | Schedule file | `$NOC_TOOLKIT_SCHEDULE` or `config/schedule.yaml` |
| `--all` | `run`: all active jobs | off |
| `--dry-run` | `run`: shows the commands and targets of each module, without connecting | off |
| `--log FILE` | `crontab`: file where cron writes the output | `logs/schedule.log` |

`config/schedule.yaml` (template in `config/schedule.example.yaml`, kept out of git) has a `jobs` list:

```yaml
jobs:
  - name: sul-manha
    modules: [system, environment]      # run in sequence
    tags: [regiao-sul]                   # filters: tags, credential, site, role, platform, device
    at: ["06:00", "18:00"]               # times HH:MM...
    days: [seg-sex]                      # ...on the days (seg ter qua qui sex sab dom; default: all)
  - name: senha-legada
    modules: [system]
    credential: [legado]
    cron: "40 7 * * 1"                   # or a cron expression (for intervals: "*/30 * * * *")
    pdf_only_problems: true              # options: json, pdf, pdf_only_problems, include_raw, workers
    lang: en                             # language of the reports of this job (default: general.language)
```

Filters follow the same rule as the modules (same field repeated = OR, different fields = AND; none = whole inventory).
`enabled: false` disables without deleting. Values are validated (no spaces or shell characters) and unknown
fields are refused. The exit code of `run` is the worst among the modules run.

```bash
cp config/schedule.example.yaml config/schedule.yaml      # adjust
noc-toolkit schedule list                                  # check
noc-toolkit schedule run sul-manha --dry-run               # targets and commands, without connecting
noc-toolkit schedule run sul-manha                         # run now
noc-toolkit schedule crontab                               # lines for cron
noc-toolkit schedule crontab | crontab -                   # installs (REPLACES the user's crontab)

> Crontab safety: free texts (such as `description`) go into the crontab only as a one-line comment,
> without control characters (line break, `\r`, vertical tab...). Before writing, the panel also checks
> the whole block: any line that is not a comment or an entry generated by the toolkit (`cd <installation> && ...`)
> makes the write be refused.
```

**Simultaneous runs (queue):** `general.schedule_max_parallel` (default `0` = no limit) sets how many schedules
can run at the same time; `general.schedule_queue_minutes` (default 30) how long a schedule waits in the queue for a
slot. Each `schedule run` takes one slot **per job** (all its modules) — the panel's "run now" too. Without a
slot, the output shows who is running and the job waits; past the limit, it is **skipped**: error exit code,
`PULADA` line in the cron log and a **skipped** record (with the reason) in the panel's schedule history. The slots are
`flock` locks in `state/locks/agenda-vaga-N.lock`: if the process dies, the slot frees by itself. Through the panel:
**Settings → Schedules → Simultaneous runs** (also shows what is running now); applies on the next
run, without reinstalling the cron. Audit `agendas-limite`. Not to be confused with `general.workers` (devices at the
same time within each collection).

**Simultaneous logins per profile:** `ssh.max_logins_per_credential` (default `0` = no limit) sets how many logins of the
same credential profile can be in progress at the same time, adding up all schedules, manual collections and the panel's
login tests. Use it when TACACS/RADIUS refuses the right password because of too many logins. Only the login waits for a
slot: after it, the collection runs with all `workers`. The waiting time counts in the device's time on the progress line.
The login on the jump host itself does not count. The slots are locks in `state/locks/login-<profile>-*.lock`; if they
cannot be used (e.g. permission), the login goes on without a limit and the log warns.

In `executaTudo.sh`, each region block can become `noc-toolkit schedule run <job>` (or `--all`). Times
follow the server's time zone; run `crontab` from inside the toolkit folder and with the user that has access to `.env`.

---

## 24. Maintaining this documentation

### Translations (`scripts/i18n_check.py`)

Screen texts go through `_("texto em português")` (Python and screens), `_s(...)` (attributes and plain texts in
screens), `N_("...")` (constants translated at display time) and `_t('...')` (panel scripts). The PHP panel uses
`t('...')` and the constants block between `// i18n:begin` and `// i18n:end` in `web/panel_text.php`; the help of the
options in Settings → System comes from the comments of `config/settings.example.yaml`. The catalog of each
language (`noc_toolkit/i18n/<code>.json`) maps the Portuguese text to the translation, and `i18n_check.py` collects all of these sources.

```bash
python3 scripts/i18n_check.py                 # marked texts and what is missing in each language
python3 scripts/i18n_check.py --missing en    # lists what is missing in English (with the source file)
python3 scripts/i18n_check.py --template es   # creates es.json with all texts empty
python3 scripts/i18n_check.py --strict        # code 1 if a translation is missing or a placeholder differs (test)
```

**Run log messages.** `logs/noc-toolkit.log` is written in Portuguese, always in the same format. The key of each
message is the logger call's template (`log.warning("Falha em %s: %s", host, exc)`); `i18n_check.py` collects these
templates and the translations live in the catalog's `"_log"` section (`{"Falha em %s: %s": "Failure on %s: %s"}`, with
the same `%s`/`%d` in the same order). The panel compares each line with the templates and shows the translation
(`noc_toolkit/core/logmsg.py`). New log message: use `%s` with arguments (not an f-string) so the template becomes the key.

**Untranslated text in the code (`scripts/i18n_untranslated.py`).** Looks for untranslated Portuguese text in the Python
code (`_()`/`N_()`/`gettext()`/`msg()`), the templates (`_()`/`_s()`), the panel's JavaScript (`_t()`) and the PHP panel
(`t()`). Docstrings, dictionary keys, comparisons, logger templates, the audit log, regular
expressions, routes and keys (`kebab-case`, `snake_case`) do not count. Texts that stay in Portuguese on purpose
(history keys, metric labels, CSV headers, comments generated in files) are listed in
`scripts/i18n_untranslated.txt`. The test fails with new text outside that list: wrap it with `_()` or, if it is on
purpose, mark the line with `# i18n: ok`.

```bash
python3 scripts/i18n_untranslated.py              # new texts (code 1 if any)
python3 scripts/i18n_untranslated.py --all        # all, including the exceptions
python3 scripts/i18n_untranslated.py --update     # rewrites the exception list (review the diff)
```

This reference exists in two files, `docs/COMANDOS.md` (Portuguese) and `docs/COMANDOS.en.md` (English). A change
to a command goes into both; `check_docs.py` and the tests check each one against the CLI.

### Security check (`scripts/security_check.sh`)

CI runs, in the `security` job (required by "CI ok"), static code analysis with `bandit` (medium or higher severity and
confidence) and `pip-audit` on the versions locked in `requirements.lock`. Locally:

```bash
pip install bandit pip-audit && bash scripts/security_check.sh
```

Besides the CI of each change, the **Weekly security** workflow (`.github/workflows/security.yml`) runs the same check
every Monday at 09:17 UTC, to catch a vulnerability published after the release. A failure triggers the standard
GitHub Actions e-mail; to run it right away: Actions → Segurança semanal → Run workflow. GitHub disables schedules of
repositories without commits for 60 days (re-enable on the same screen).

An exception in the code only with a `# reason  # nosec BXXX` comment on the line. A dependency exception stays in the script, with the
justification: today only `PYSEC-2026-2858`/`CVE-2026-44405` (paramiko 4.x accepts RSA signatures with SHA-1, CVSS 3.4).
The toolkit pins paramiko to 4.x on purpose, because 5.0 removed the SHA-1 that old devices require; the
mitigation is to turn SHA-1 off (`ssh.legacy_algorithms: false`) and allow it only where needed (Devices → SSH with SHA-1).

The `scripts/check_docs.py` script reads the real CLI and checks that this file mentions:

- each command, with its own section;
- each option, in all forms (`-w` and `--workers`);
- each value of options with fixed choices (e.g. platforms);
- each positional argument.

```bash
python scripts/check_docs.py                    # checks docs/COMANDOS.md and docs/COMANDOS.en.md
python scripts/check_docs.py --doc other.md     # checks another file
```

Exit `0` = complete documentation; `1` = lists the missing items. The same check runs in `pytest` (`tests/test_docs.py`). So a new module or option without documentation makes the tests fail.

**README and manual:** on each PR, the CI job `README e manual (aviso)` runs `scripts/check_docs_touched.py` and warns when
the toolkit changed and neither the README nor the manual did, or when only one of the languages was changed. It is only
a warning, it does not fail the PR. Locally: `python scripts/check_docs_touched.py` (compares with `origin/main`).

### Publishing a version (automatic tag and release)

1. Update the version in the three files: `pyproject.toml`, `noc_toolkit/__init__.py` and `web/index.php` (`const VERSION`).
2. Write the `## [X.Y.Z] - YYYY-MM-DD` section in `CHANGELOG.md`.
3. Push to `main`.

When CI passes, the **Release** workflow (`.github/workflows/release.yml`):

1. builds the assets with `scripts/build_release.sh`: the `noc_toolkit-X.Y.Z-py3-none-any.whl` package, the
   `noc-toolkit-X.Y.Z-arquivos.tar.gz` (examples from `config/` and `inventory/`, `web/`, `docs/`, `.env.example`) and
   `SHA256SUMS` (for the `.whl` and the `.tar.gz`; the one for the `.lock` files is `SHA256SUMS.locks`); before publishing, it
   installs the `.whl` in a clean environment, runs the demos of all modules and runs `update.sh` with those files
   (`scripts/check_update.sh`);
2. creates the `vX.Y.Z` tag on the tested commit and the release, with the CHANGELOG section and the installation commands as notes.

If the release already exists with the `.whl`, it does nothing. If it exists without the `.whl`, it builds it from the tag's code and attaches it. For hand-written notes
(e.g. a release that joins several versions), create `.github/release-notes/vX.Y.Z.md` — it takes priority.

Check before pushing:

```bash
python scripts/release_notes.py --check     # same version in the 3 files
python scripts/release_notes.py             # notes that will go to the release
./scripts/build_release.sh                  # builds dist/ and tests the package (optional)
```

### Installing and updating from the releases (`scripts/update.sh`)

With `gh` authenticated (or `GH_TOKEN` with read access to the repository), one command updates the server:

```bash
/opt/noc-toolkit/scripts/update.sh              # latest release
/opt/noc-toolkit/scripts/update.sh v0.16.0      # specific version — also works to roll back
/opt/noc-toolkit/scripts/update.sh --check      # only compares the installed one with the latest
```

| Option | Effect |
|---|---|
| `--dir DIR` | installation folder (default: the folder above the script, or `/opt/noc-toolkit`) |
| `--venv DIR` | Python environment (default: `DIR/.venv`) |
| `--repo OWNER/REPO` | repository (default: `ljbernardi/noc-toolkit`) |
| `--force` | reinstalls even if already on the version |
| `-y`, `--yes` | does not ask for confirmation (for `cron`) |
| `--require-attestation` | stops if the release attestation cannot be verified (e.g. without `gh`) |
| `--skip-attestation` | does not verify the attestation (server without access to `tuf-repo-cdn.sigstore.dev`); only SHA256SUMS |

What it does: downloads the `.whl`, the `arquivos.tar.gz` and `SHA256SUMS`; **checks SHA256SUMS** (if it does not match, deletes the
download and stops without changing anything); since 1.10.0, **checks the provenance attestation** with `gh attestation verify ...
--signer-workflow <repo>/.github/workflows/release.yml` (the `.whl` and the `arquivos.tar.gz` were built by the repository's release
workflow; SHA256SUMS comes from the same release and on its own only proves integrity). Without `gh` installed,
it warns and continues; a verification failure deletes the download and stops. Releases before 1.10.0 have no attestation. Then
it installs the dependencies **checked by hash** (the release's `requirements.hashes.lock`, via `scripts/install_deps.sh`,
with `--require-hashes`) and the package; updates the web panel, examples, documentation and the script itself
(a file of yours that differs gets a `.bak-<previous version>` copy); checks the installed version and runs
`check-config` and, if there is nginx/PHP-FPM on the server, `scripts/check_panel.sh` (PHP, Chromium, report
permissions and nginx — only points out pending items). **It never changes** `config/settings.yaml`, `inventory/devices.yaml`, `.env`, `web/config.php`, `state/`
or `reports/`. Downloads stay in `.releases/` (last 3 versions), so rolling back does not depend on the internet.
In a folder that is a clone of the repository, the script refuses to run: there, use `git pull && bash scripts/install_deps.sh -e .`.

First installation from the releases:

```bash
cd /tmp && gh release download vX.Y.Z -R ljbernardi/noc-toolkit --clobber && sha256sum -c SHA256SUMS
sudo mkdir -p /opt/noc-toolkit && sudo chown "$USER" /opt/noc-toolkit
tar xzf /tmp/noc-toolkit-X.Y.Z-arquivos.tar.gz -C /opt/noc-toolkit --strip-components=1
/opt/noc-toolkit/scripts/update.sh -y vX.Y.Z
```

The tool looks for `config/settings.yaml` and `inventory/devices.yaml` starting from the folder it runs in (or in the
`NOC_TOOLKIT_SETTINGS` and `NOC_TOOLKIT_INVENTORY` variables), so run it from `/opt/noc-toolkit`.

### Change workflow with a protected `main`

`main` only accepts changes through a **pull request with green CI** (the "CI ok" check, which only passes if the tests
pass on all Python versions **and** the panel and scripts pass on the PHP/bash of Debian 12 and 13 — the
`panel-debian` job, in a container, with Debian's `php-cli` without extra extensions, as on the servers — and on PHP 8.5 and 8.6, the `panel-php` job). A direct push to `main` is refused, even for administrators.

```bash
git switch -c my-change
# ... edit, update version and CHANGELOG ...
git push -u origin my-change
gh pr create --fill            # CI runs on the PR
gh pr merge --squash --delete-branch   # allowed when "CI ok" turns green
```

After the merge, CI runs again on `main` and the **Release** workflow publishes the tag and the release with the assets.
