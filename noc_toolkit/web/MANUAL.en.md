# Operation manual

Day-to-day guide to the NOC Automation Toolkit: what to do on each panel screen and the most used command-line commands. Installation and the full option reference are in `README.en.md` and `docs/COMANDOS.en.md`.

## Contents

1. [Panel access](#1-panel-access)
2. [Shift routine](#2-shift-routine)
3. [Network: latest reading and totals](#3-network-latest-reading-and-totals)
4. [Reports](#4-reports)
5. [Actions](#5-actions)
6. [Running a collection](#6-running-a-collection)
7. [Executive report](#7-executive-report)
8. [Devices and tags](#8-devices-and-tags)
9. [Credentials and jump hosts](#9-credentials-and-jump-hosts)
10. [Host keys and authentication failures](#10-host-keys-and-authentication-failures)
11. [Schedules](#11-schedules)
12. [Administration](#12-administration)
13. [Command line](#13-command-line)
14. [Common problems](#14-common-problems)
15. [Where each file lives](#15-where-each-file-lives)
16. [AI chat](#16-ai-chat)

## 1. Panel access

Sign in with your username and password. If the account has two-step verification (2FA), the panel asks for the 6-digit code from the app (Google Authenticator, Authy, Microsoft Authenticator or FreeOTP). On the first access with 2FA required, the panel shows the QR code to enroll the app and 8 recovery codes; keep the codes away from the computer.

There are two profiles:

| Profile | What it does |
|---|---|
| Read-only | Sees reports, totals, actions and the executive report of the allowed modules. Changes nothing and does not see the configuration screens (credentials, jump hosts, host keys, system, performance, identity). |
| Full access | Everything read-only does, plus runs, devices, credentials, schedules, users, backup, firewall and audit. |

Groups (Settings → Groups) grant specific modules to read-only users, including permission to run collections.

In **My account** (click your name at the top) you change your password, enable 2FA, pick the **language** and the color theme, and see your account's **open sessions**, with **End the other sessions** (use it if you left the panel open on another computer). **Sign out** ends the session on the server immediately. Each panel function has a requests-per-minute limit: the message "too many requests for this function" says how many seconds to wait (adjust it in `web.rate_limit`). The **Theme: automatic/light/dark** button switches the color mode and **TV mode** opens the view for the NOC wall screen.

Language: the panel is available in Portuguese (Brazil) and English. Each user picks theirs in **My account → Language**; on the login screen the links at the bottom switch the language, and without a choice the browser language applies. The system default (`general.language` in `config/settings.yaml`) is used by those who have not chosen one. Reports are stored in the system default and, when opened in the panel, appear in your language, with the problem descriptions translated (the downloaded file and the PDF keep the language the report was generated in); in a schedule, the **Report language** field changes the language of that task only. Dates follow the user's language (panel) or the report's.

Help in the panel: the **?** button next to each screen's title opens the section of this manual about it. In the **Manual** menu, the search field shows only the sections with all the typed words (Enter goes to the first match, Esc clears) and **Export PDF** downloads the whole manual for printing or training.

The **About** link, in the footer of every screen, shows the installed version, the project's author, the license and the source code address.

Lost the 2FA phone: ask an administrator for **Reset 2FA** in Settings → Users. You enroll the app again on the next login.

## 2. Shift routine

1. Open **Network** (the start screen) and look at the warnings at the top (replaced host key, schedule that did not run, authentication failures). They come first.
2. In the **Latest reading** tab, go through the matrix: red is critical, yellow is warning and black is a device with no reading. The dot in a cell marks a reading older than 24 h, a sign of a stopped schedule.
3. Click a cell to see its problems alongside. To work by tag or module, open **Reports** and use the "Problems of the latest reading" list.
4. For each problem handled, use **Handle** in the side panel or **Handle ▾** in the report (resolved, ignore or change severity). See section 5.
5. If there is a device in **Authentication failures**, test again after fixing the credential (section 10).
6. Need to confirm a fix right away: use **Collect only this device** in the side panel, or the Runs screen (section 6).

## 3. Network: latest reading and totals

The start screen has two tabs.

**Latest reading** shows a matrix with one device per row and one protocol per column, built from each device's latest reading. OLT, BNG and CGNAT have their own tables.

| Cell | Meaning |
|---|---|
| Red | There is a critical problem |
| Yellow | There is a warning and nothing critical |
| Text only | Read, with no problem |
| Black, "no reading" | SSH or the collection failed |
| Outline only | All problems were handled; waiting for the next collection |
| With a dot | Reading older than 24 h |
| Empty | The module did not read this device |

A fraction is active sessions over the total (11/14 in BGP: 11 of 14 established). A single number is the number of problems. The search field filters by device, site or tag: `regiao` finds `regiao-sul` and `regiao-norte`, `#regiao-sul` brings only devices with exactly that tag. **Only with problems** hides the normal rows.

Click a cell to open the side panel, with that device's problems in that protocol. There you can **Handle** each problem, **Undo**, **Open report** at the device and **Collect only this device**: the progress shows right there and the matrix updates at the end. Handling and collecting need the same permission as the Actions and Runs screens. The page address keeps the open cell, so the link can be sent to a colleague.

Below the matrix are the last run of each module, the reports per day for the last 14 days and the recent collections.

**Server totals** adds up all problems (critical and warning) of the stored reports, by tag, device and module. Use the **Filters** box to limit by tags, period (last N days) and status. Report reading runs in the background; if the numbers look behind, an administrator can use **Read the pending ones now** in Settings → Performance.

## 4. Reports

Menu **Reports**.

All filters are in the collapsed **Filters and search** box (click the title to open it). Fields:

- Search: free text that also searches the tags; `#tag` searches the exact tag.
- Tags, Devices and Modules: pick one or several.
- From / to: period of the reports.

**Save this filter** keeps the combination for later. The **Problems of the latest reading** box lists the problems of the latest report of each module within the filter, without repeating the same problem on the same device. **⬇ PDF** exports this list.

Click a report to open it. In the report, each occurrence has the **Handle ▾** button.

Reports older than 90 days (default of `general.archive_after_days`) become a monthly `.tar.gz` archive with a summary, listed under **Monthly archive** at the end of the page.

## 5. Actions

Mark a problem with the **Handle** button in the side panel of the Network screen or **Handle ▾** in a report opened through the panel. The mark applies to the same problem on the same device and takes effect on the module's next run.

| Mark | Effect on the next run |
|---|---|
| Resolved | If the problem is gone, it becomes *validated*. If it is still there, it comes back in the report as *Fix not validated*. |
| Ignore | Leaves the count and shows at the end of the report under *Suppressed/Ignored Problems* until the mark is removed. |
| Change severity | Changes the severity on that device only; the report shows ▲ or ▼ and who changed it. |

The **Actions** menu lists the active marks and the ones not validated; **All (history)** also shows the closed ones. Use **Remove** to undo a mark.

## 6. Running a collection

Menu **Runs** (full access or a group with run permission).

1. Choose the **Module**: bgp, ospf-mpls, system, environment, gpon, bng or cgnat.
2. Select the targets: Tags, Devices (names), Role, Platform, Site or Credential. Without a filter, it runs on all devices of the module.
3. Click **Run**. The screen follows the progress and, when it finishes, shows the report link.

The commands sent to the devices are read-only (`display`/`show`). The **History** on the same page lists previous runs.

A device with a login error goes to **Authentication failures**. A timeout shows in the report and in the logs (Audit → Run logs).

The result separates the two cases: **Authentication failed ... (no access)** means the login was refused and no command was run. **No permission** means the login passed and the device denied the command: if it denied only some, each one becomes a WARNING and the rest of the collection goes on; if it denied all, the device shows as critical, with "Login accepted, but no permission".

In the system module, if the device does not finish sending the logs, they become a WARNING and CPU, memory, disk and alarms are checked as usual.

## 7. Executive report

Menu **Devices → Executive report**. It gathers outages, recoveries, CPU peaks, description standardization and other indicators for the period from the collection history.

1. Enter the days of the period and tick the modules (none ticked includes all).
2. Optional: write a title for the top of the PDF.
3. Click **Generate executive report**. The generated ones are listed below for download.

## 8. Devices and tags

Menu **Devices → Device management**.

To register a device, click **+ New** and fill in Name, Host (IP or DNS) and Platform. The other fields are optional: port, group, role, site/POP, credential, jump host, tags and per-item severity. The role defines which checks each module applies (border, core, pe, olt, bng, cgnat).

To import in bulk, use **Import TXT/CSV**. The file can be TXT, CSV or an .xlsx spreadsheet (first sheet only). Download the template in **Templates: TXT · CSV**, fill it in, upload it and check the **preview** before **Import now**. The import accepts the `jump_host` column; lines without it get the jump host chosen on the screen. If a jump host has an invalid path (missing `via`, loop or more than 5 hops), the preview warns which lines are affected. The panel suggests the spelling of tags similar to existing ones. The import can be undone.

Bulk actions: tick the devices in the list and use **Action on the selected ones** (add tag, remove tag, change credential, link jump host or delete).

Per-device limits: on each device you can adjust a module's warning limits for that device only.

Tags (menu **Devices → Tags**): rename a tag on all devices, remove a tag or fix tags merged in a single field (e.g. `a+b` or `'a, b'` become two tags) and standardize spellings.

Every inventory change creates a backup of the previous file and an Audit log entry.

## 9. Credentials and jump hosts

Menu **Settings → Credentials**. A credential profile holds the SSH user and password (or key). Passwords stay in the server's `.env` or in the keyring, never in YAML, and the panel does not show a saved password.

1. Create the profile in **New profile** (name and SSH user).
2. Save the password in **Save password** or use a key: **Generate ed25519 key** or **Use a key from the server (path)**.
3. Click **Test login**, pick a device and check that the login passes before using the profile in bulk.
4. Link the profile to the devices (in the device record or with the bulk action).

Use a read-only user on the devices (README, section 12).

Careful with keys: link a key to a profile only when the user signs in with a key on every device that uses that profile. The toolkit offers the key first; if the device refuses the key and disconnects (it happens on some Huawei S), the password is never tried and the login fails with "key ... refused and connection closed by the device; password not tried". For users who sign in with a password, create a separate profile, without a key.

Menu **Settings → Jump hosts**: register the SSH gateway (name, host, port and credential), click **Test** and confirm the host key in **Trust this key**. Then pick the jump host in each device record or in the import.

When a jump host is only reachable from another one, pick the previous one in **Reached through** (up to 5 jump hosts in sequence). The device points only to the last one; the **Path** column shows the full sequence. Test and trust the key of each jump host from the first to the last. The **Test path** button checks the whole chain at once and shows at which hop it stopped (network, host key or login) and why.

## 10. Host keys and authentication failures

**Host keys** (Devices → Host Keys). The toolkit saves each device's SSH key on the first access and refuses the collection if it changes, to prevent man-in-the-middle attacks. When "SSH host key replaced" shows up:

1. Confirm with the team whether a device, controller board or reinstall was replaced.
2. If the replacement is expected, click **Accept the new one** (asks for your password). If not, do not accept it and investigate.

**Fetch the missing ones** saves the keys of the devices that do not have one yet, and **Check all** checks all of them.

**Authentication failures** (Devices → Authentication failures) lists the devices where the login failed in the last run, without repetition, with the profile used, the message and how many times it failed. Fix the password or the profile and click **Test** next to the device. **Test all** runs in the background, one at a time, and the screen shows the progress. When the login passes, the device leaves the list; it also leaves by itself on the next run that logs in successfully.

**SSH with SHA-1** (Devices → SSH with SHA-1, administrators only) lists the devices that, in the last run, still negotiated SSH with SHA-1 algorithms (or refused the connection without them), with what was negotiated and whether they already have the `legacy_ssh: true` exception. To turn off SHA-1 without losing access:

1. Click **Check all devices now** (or `noc-toolkit ssh-sha1`): it connects only up to the key exchange, without login, and shows who really needs SHA-1.
2. Tick the devices in the list and click **Allow SHA-1 on the selected ones** (saves `legacy_ssh: true` in the inventory).
3. Click **Turn off SHA-1 on the rest** (saves `ssh.legacy_algorithms: false` in `config/settings.yaml`). If there is still a device with SHA-1 without the exception, the panel warns and only turns it off when "turn off anyway" is ticked.

## 11. Schedules

Menu **Settings → Schedules**. Schedules are kept in `config/schedule.yaml` and run from the server's cron.

1. Create the schedule: name, modules (run in sequence), targets (tags, devices, role, platform, site or credential), days and times.
2. Click **Install in cron**. The screen compares what is expected with what is installed.
3. Use **run now** to test the schedule.

**Simultaneous runs** limits how many schedules run at the same time (0 = no limit) and how long a schedule waits in the queue. After that time, the run is marked as *skipped*. The same setting is in `config/settings.yaml`:

```yaml
general:
  schedule_max_parallel: 2
  schedule_queue_minutes: 30
```

**Simultaneous logins per profile:** if TACACS/RADIUS refuses the right password when many logins arrive together, limit them in **Settings → System → SSH** (0 = no limit, the default) or in `config/settings.yaml`. The count adds up all schedules, collections and login tests. Only the login waits; the rest of the collection does not get slower.

```yaml
ssh:
  max_logins_per_credential: 5
```

**Schedule runs** shows the history with the result (ok, warning, error, skipped) and the reason. A schedule that should have run and did not shows as a warning on the Network screen.

## 12. Administration

Settings menu items visible only to full access.

| Screen | Use |
|---|---|
| Users | Create a user (password with at least 10 characters), change profile, reset password, enable/disable 2FA, reset 2FA and add to groups. Creating a user, changing a role or password, and turning off or resetting 2FA ask for your own panel password. |
| Groups | Grant modules and collection runs per group. **Require 2FA from members** forces 2FA on everyone in the group. You cannot delete a read-only user's only group: change that user's group first. |
| Company identity | Provider name, department, logos (light and dark), favicon and color theme of the panel, the reports and TV mode. |
| Performance | Simultaneous SSH connections of the runs, panel threads and Totals reading processes. |
| System (settings.yaml) | Edits the options of `config/settings.yaml` with a preview of the changes and a version history to restore. A blank field uses the default. The system language is `general.language` (pt_BR or en). |
| Backup | Two tabs. *Backup*: **Create backup now**, local automatic backup (daily or weekly, time and how many to keep; installs in cron) and automatic upload to a remote server over FTP/FTPS, SFTP, SCP or Amazon S3 (with **Test upload**; with FTPS the certificate is checked, and a self-signed one is pinned with **Trust this certificate**), optionally encrypted (AES-256-GCM; keep the encryption password outside the server); **Encrypt local backups** makes the backups in `state/backups` come out as `.tar.gz.enc` with the same password; the list lets you download, upload and delete. *Restore*: restore a backup from the server, from the remote server (**List** and **Download and restore**) or from a file, including `.tar.gz.enc` (typing RESTAURAR and your password). From the remote server, an unencrypted backup is refused when the encryption password is configured (without it, only by ticking **Restore even without encryption**), and `web/config.php` never comes from there; in the other restores it only comes back with **Also restore web/config.php** ticked. A failure or delay of the automatic backup shows as a warning on the Network screen. In the Restore tab, the **restore test** (manual or periodic) downloads the backup, decrypts it and checks everything without restoring; if it fails, it opens a red alarm for all administrators, which stays until someone acknowledges it and then waits for a successful test. The backup contains secrets: keep it safe. |
| AI integration | API keys for Claude, Gemini, ChatGPT and NVIDIA, the system default AI and the one each user picks (section 16). |
| Application firewall | Block an IP or network, allowlist, country blocking and login failures of the last 24 h. |
| Audit | *Panel changes* tab: who did what, chained by SHA-256 and with no way to delete. *Run logs* tab: logs of the runs and of the cron output, with filters for tag, device, IP, keywords and level. In both tabs: download the full file or export the filter result (TXT or CSV). Logs are written in Portuguese; with the panel in another language, messages show translated on the screen (hovering a message shows the written text). In the changes tab, each action shows a label in the language (hovering shows the written key). |

Permanent configuration changes are made in the `config/settings.yaml` file. After editing it by hand, restart the panel:

```
sudo systemctl restart noc-toolkit-web
```

## 13. Command line

The commands run on the server, with the environment activated (`cd /opt/sistemas/noc-toolkit && source .venv/bin/activate`).

| Task | Command |
|---|---|
| Check configuration and inventory | `noc-toolkit check-config` |
| List modules / devices | `noc-toolkit list-modules` · `noc-toolkit list-devices` |
| BGP of the border routers | `noc-toolkit bgp -r borda` |
| Health of core and border | `noc-toolkit system -r core -r borda` |
| A single device, with detail | `noc-toolkit bgp -d BORDA-01 -v` |
| GPON | `noc-toolkit gpon -r olt` |
| Executive report for the last 7 days | `noc-toolkit executive-report --days 7` |
| Save a password in the keyring | `noc-toolkit keyring-set default` |
| Schedules: check and run | `noc-toolkit schedule list` · `noc-toolkit schedule run NAME --dry-run` |
| Panel users | `noc-toolkit web-user list` · `noc-toolkit web-user passwd NAME` · `noc-toolkit web-user reset-2fa NAME` |
| Backup (created in `state/backups`) and restore | `noc-toolkit backup` · `noc-toolkit restore FILE` |
| Host keys: fetch and check / pending | `noc-toolkit hostkeys scan` · `noc-toolkit hostkeys list` |

`--dry-run` shows targets and commands without connecting. `--open` opens the report at the end. All options are in `docs/COMANDOS.en.md`. The command-line output follows `general.language`; `--lang en` or `--lang pt_BR` changes it for one command.

Updating the tool:

```
cd /opt/sistemas/noc-toolkit && git pull && bash scripts/install_deps.sh -e .
sudo systemctl restart noc-toolkit-web
```

## 14. Common problems

| Symptom | What to do |
|---|---|
| Device in Authentication failures | Test the profile in Credentials → Test login. Check user, password and whether the right profile is on the device. Then click Test in the failures list. |
| Login refused on only some devices, and they log in when tested one at a time | TACACS/RADIUS may be refusing because of too many simultaneous logins. See the reason in its log and limit the logins per profile (section 11). |
| "No permission" or "Login accepted, but no permission" | The password is right. Allow the command shown for the toolkit user in TACACS/RADIUS or in the device's privilege level (README, section 12). |
| "key ... refused and connection closed by the device; password not tried" | The device does not accept the profile's key and disconnects before the password. Use a profile without a key on it, or register the key on the device. |
| "Password of profile X not found" | Save the profile's password in Credentials (or `noc-toolkit keyring-set X`). |
| Timeout or SSH port blocked | Test ping and SSH from the server. If the device needs a jump host, check that it is set in the device record. |
| "SSH host key replaced" | Follow section 10. Do not accept it without confirming the replacement. |
| Schedule did not run (warning on the Network screen) | In Schedules, compare expected and installed; reinstall in cron. See the Schedule output tab in Audit → Run logs. |
| "2 runs are already in progress" when starting a collection | The panel runs up to two collections at a time. Wait for one to finish and try again. |
| "Could not start the run" | The server could not open the process or write to `state/web_jobs/`. The reason is in parentheses (disk full, permission). Nothing was left running: fix it and try again. |
| Schedule marked as *skipped* | There was no slot within the simultaneous runs limit. Raise the limit or the queue time, or spread the times. |
| Server totals out of date | Settings → Performance → Read the pending ones now. |
| Automatic backup with ERROR in the last run | See the message in Settings → Backup and `logs/backup.log`. For the remote upload, use **Test upload**; an unknown host key asks for **Trust this key**. |
| ALARM: backup restore test failed | Read the reason in the alarm. Acknowledge it (with a note on what you are doing), fix it (encryption password, access to the destination, corrupted backup) and run **Test now** in the Restore tab; success closes the alarm. |
| Generate PDF fails | See README, FAQ 15.4 and 15.5 (Chromium on the server). |
| Lost the 2FA phone | Administrator: Users → Reset 2FA, or `noc-toolkit web-user reset-2fa NAME`. |
| AI chat: "No response from the AI" | Read the reason in the chat. Key refused: save another one in Settings → AI integration. Connection failure: the server needs internet access on port 443 (behind a proxy, set `HTTPS_PROXY` in the service). |
| AI chat: "add it again" next to the key | The key was encrypted on another server or `state/web_ai.key` was lost. Save the key again. |
| Error with no apparent cause | Audit → Run logs, filtering by the device or the IP and level ERROR. |
| Need to attach the log to a ticket | Audit → Run logs: filter by the device or period and use Export filtered (TXT). For support to analyze everything, Full files (.zip). |

## 15. Where each file lives

Paths relative to the installation folder (e.g. `/opt/sistemas/noc-toolkit`).

| File or folder | Content |
|---|---|
| `config/settings.yaml` | General configuration, limits and panel options |
| `inventory/devices.yaml` | Device inventory |
| `config/schedule.yaml` | Schedules |
| `.env` | Passwords of the credential profiles (permission 600) |
| `reports/` | HTML reports and monthly archives |
| `logs/noc-toolkit.log` | Run log of the collections (rotated .1 to .5) |
| `logs/schedule.log` | Output of the cron schedules |
| `logs/web-audit.log` | Panel audit log (append-only) |
| `state/web_ai.json` and `state/web_ai.key` | AI chat API keys, encrypted, and the key that opens them (permission 600; the `.key` is not in the backups) |
| `state/` | Internal state: history, authentication failures, queues and caches |
| `noc_toolkit/i18n/` | Translation catalogs (`en.json`; a new language is a new file) |

## 16. AI chat

The round button in the bottom right corner of every screen opens the chat. It shows only to people who have an AI they can use: read-only needs the system default AI; full access needs any system AI or a personal key. The AI answers networking questions and helps read a command output you paste. It does not access devices.

What you type leaves the server for the AI provider. Do not paste passwords, keys or subscriber data.

- Enter sends, Shift+Enter breaks the line, Esc closes. **Stop** interrupts the answer and **New conversation** erases everything.
- When you change screens the chat stays as it was: open or closed, with the conversation, the draft and even an answer that was still arriving. The conversation stays only in this browser tab and disappears when you sign out. The panel does not store it. Audit records who started a conversation and with which provider, and whether the AI was reading the reports, without the text.

### Setting it up

In **Settings → AI integration** (full access), paste the API key and click **Save and test**. The key is created on the provider's site, which charges for the usage. A Claude, ChatGPT or Gemini subscription does not work as a key.

| Who | What the chat uses |
|---|---|
| Read-only | Always the system default AI. Cannot save a key or pick another one. |
| Full access | The system default, another system AI or their own key, as set in **AI I use in the chat**. |

The first system key becomes the default. With more than one, use **Make default**. A personal key serves only its owner and is erased if the account is removed or becomes read-only.

### Reading the reports

Off by default. When adding a system AI, tick **May read the reports and the drop history** or, with the key already saved, click **Allow reports**. Personal keys have a single permission at the bottom of the screen, valid for all users.

- With each question the AI receives a summary of the latest reading, the problems and, for devices mentioned by name, the report tables. This includes names, IPs and descriptions. Credentials, configurations and raw outputs are not sent.
- Only the modules the person asking may see are included. Their group applies in the chat as it does on the screens.
- Mentioning the device, the site, a `#tag` or the subject (BGP, CPU, GPON) brings the right data.
- For the history of drops and flaps, ask for example "what went down this week?", "which BGP peers flapped in the last 30 days?" or "what happened on PE-01 on 2026-12-12?". With no period in the question, it uses 7 days; the maximum is 90.
- The history comes from comparing one collection with the previous one, the same base as the Executive report, and requires access to it in the group. Times are approximate, and a short drop between two collections may not show.
- A permission given in version 1.23.0 does not include the history: click **Include history**.
- On the Reports screen, **Ask the AI** opens the chat with that report's name already written. Finish the question and send it. Whatever you had typed stays there.
- For an older report, give its file name as shown on the Reports screen ("list host, IP and problem from bgp_health_20261229_153054.html"), the date and the subject ("yesterday's BGP report at 8:00") or "the previous BGP report". With a period ("BGP reports of the last week") the AI receives the list with a summary of each one, up to 90 days; a file name or a date has no such limit.
- Up to 6 older reports per question. A large report may not fit: normal rows go first, then the details per device, and the AI is told that it is incomplete. Archived months only have the occurrences.
- Check the answer in the report before acting. The chat shows **reads the reports and the history** when the permission is on.

### Files, CSV and images

File sending is off by default. When registering a system AI, tick **Accepts files attached in the chat** or, with the key already saved, click **Turn on file sending**. The same button turns it off. Personal keys share a single option at the end of the screen.

- Attach with the paper clip next to the question or paste a screenshot with Ctrl+V. Images, PDF and text (TXT, LOG, CSV, JSON) are accepted, up to 1.9 MB each and 6 per question. Large images are reduced before leaving the browser. Spreadsheets must be exported to CSV. NVIDIA does not read PDF.
- The whole file goes to the AI provider. Check first for passwords, keys or subscriber data, mainly in device configurations.
- The panel keeps the file only in memory. It is gone when you sign out or when the service restarts; then you have to attach it again. The 6 most recent files of the conversation go with each question.
- Below each table in an answer there are **Download CSV** and **Download image**.
- For an image that follows another one, attach the model and ask, for example, "build the problems of the latest BGP report in this style". The AI picks colors, title and columns from the model; the panel draws it with the data of the table shown right above. You can adjust it afterwards: "make the header blue".
- To avoid attaching the model every time, click **Save as my model** below the image. **Save as the system model** applies to everyone without their own, including read-only users. The next images, and **Download image** on any table, use that look. Only full access can save.
- The panel stores the colors, font, borders and color rules, with the title, footer and columns as an example. The attached image is neither stored nor sent again, so the model also works with file sending turned off.
- Another model attached to a question applies to that question only. The saved one is shown, and can be removed, under **Image model**, at the end of the AI integration screen.
- The logo registered under Company identity goes at the top of the image, to the right of the title (above it when the title is centered). Dark backgrounds use the dark mode version; without one, the normal logo sits on a white box. For an image without it, ask for "no logo".
- The drawing is always a table, with a title, number boxes and a footer. Logos from the attached model, photos, charts and diagrams are left out. Check the table against the report: the AI is the one copying the data into it.

### Model used

- **Claude, Gemini and ChatGPT:** always the mid-tier one, in the newest version the key allows (Sonnet, Flash and Sol lines).
- **NVIDIA:** when opened, the chat tests whether the model answers. If it does not, it moves on to the next one NVIDIA offers, for up to 45 seconds. If it stops in the middle of the conversation, the panel switches and says so in the chat.
