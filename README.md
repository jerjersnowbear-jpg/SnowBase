# SnowBase 0.1.0

Self-hosted single-computer application backend, with Executive Dining Facility (EDF) as the first integrated module. No paid database or API required. Unofficial evaluation software; use fictional data only. No security accreditation or production hardening is claimed.

## Start on your computer

1. Extract the ZIP. Install Python 3.10+ from https://www.python.org/downloads/ if needed. On Windows, use `py` instead of `python` if that is your Python launcher. If the America/New_York timezone is unavailable, install timezone data with `python -m pip install tzdata`.
2. Open a terminal in the extracted folder. Run `python start.py` and enter an administrator password of 16 or more characters. Remember it: it is used for both SnowBase and EDF staff operations. Do not use `demo`. The password is not written to disk by this launcher.
3. Open http://127.0.0.1:8080/console for SnowBase or http://127.0.0.1:8080/ for EDF. Keep the terminal running. The database lives in `data/`, not the browser. Stop with Ctrl+C; restart with the same password to retain access. A different password on restart replaces the previous administrator password.

## Test with two phones on one Wi-Fi network

For fictional reservations only, on a trusted private network. The LAN mode is plain HTTP and does not protect credentials in transit; do not enter actual personal information or use a reused password. Do not forward router ports or expose this mode on the public internet.

1. Stop the loopback server. Run `python start.py --host 0.0.0.0 --allow-insecure-lan`.
2. Find the computer's private IPv4 address (`ipconfig` on Windows, `ip addr` on Linux, or network settings on macOS). Example: `192.168.1.50` (not necessarily yours). If prompted, allow Python through the private-network firewall only. Restrict the firewall to trusted clients where possible.
3. Both phones join the same Wi-Fi network and open `http://<computer-ip>:8080/` (replace the placeholder). Guest slots and the staff daily roster poll the server every five seconds while visible. Refresh for changes to menu and service configuration. Some Wi-Fi networks isolate devices; if connection fails, check the private network firewall and Wi-Fi isolation.
4. Book a fictional slot on one phone. Check that the other phone shows it as taken. Try booking the same slot again: the server rejects it. The staff roster shows the reservation and each guest's food and beverage. Staff operations require your new administrator password.

The GitHub Pages demo remains separate and cannot share this server's database. Use the SnowBase-hosted address, not the existing GitHub Pages address. Remote access would require an authorized always-on server, a properly configured TLS reverse proxy or private VPN, secure identity management, rate limits, monitoring and a security review. The existing public GitHub repo is unchanged. There is no automatic import of localStorage reservations: recreate fictional test reservations manually.

## Project management

Open `/console`, sign in, and create a lowercase project name. Each project receives a separate SQLite file and a randomly generated API key; the key is shown once, and only its SHA-256 digest is stored. Rotating a key revokes the old one for subsequent requests. The project token grants full read/write access to its project, so store it in server-side environment variables, not public web pages. EDF has its own dedicated database and purpose-built endpoints rather than a generic project key.

General-purpose API (local development):

```
GET  /api/snowbase/health
GET  /api/snowbase/admin/projects              # administrator Basic authentication
POST /api/snowbase/admin/create                # {"name":"example"}
POST /api/snowbase/admin/rotate                # {"name":"example"}
GET  /api/snowbase/projects/example/items/records/list
POST /api/snowbase/projects/example/items/records/get
POST /api/snowbase/projects/example/items/records/put
POST /api/snowbase/projects/example/items/records/delete
```

Record endpoints use `Authorization: Bearer <project-api-key>`; JSON POST requests require `Content-Type: application/json`. To create a record, POST `{"id":"item-1","version":0,"value":{"title":"Example"}}` to `put`. An update must supply the current version (returns incremented version); stale updates receive HTTP 409. Get uses `{"id":"item-1"}`. Delete uses the record's current version. Lists return the first 100 records, sorted by ID; pagination and queries are not implemented. Values must be JSON objects and at most 64 KiB. Deleting and recreating an ID resets its version; do not use record versions as permanent identity. Collection names are lowercase; records use 1–100 alphanumeric, underscore, period or hyphen characters. There is no public anonymous generic API, end-user authentication, field-level permissions or row-level security. The EDF module exposes availability without guest names and restricts its roster to staff authentication.

## Email

Optional SMTP configuration uses environment variables: `EDF_SMTP_HOST`, `EDF_SMTP_PORT`, `EDF_SMTP_MODE` (`ssl` or `starttls`), `EDF_SMTP_FROM`, `EDF_SMTP_USER`, `EDF_SMTP_PASSWORD`, `EDF_NOTIFY_TO`. Configure an approved sender and staff recipient; no personal email address is hardcoded. For fictional demos, use test mailboxes only. Confirmed reservations are stored before notifications are attempted; unsuccessful notifications can be retried from the roster. An uncertain delivery or interrupted send needs manual reconciliation; automated exactly-once email delivery is not guaranteed. No live email provider was configured or tested.

## Backup and recovery

Stop the server for a coordinated backup of all project databases. Run `python snowbase.py backup ../snowbase-backup-01` (destination must not exist). Each SQLite file is copied using SQLite's online backup API and integrity checked. Individual backups can run while the server operates, but they are not an atomic cross-database snapshot. Backup contains sensitive data and API key hashes. Keep private and encrypted when stored externally. To restore, stop the server, rename the current `data/` directory as a safety copy, copy the backup directory into its place as `data/`, and restart. A restored catalog restores its previous project key hashes; rotate keys if necessary. Credentials and SMTP configuration are not stored in the backup. For alternate storage, set `SNOWBASE_DATA` to a private writable directory before startup or backup.

## Tests

`python -m unittest -v test_snowbase edf.test_server` runs 16 automated tests. They cover HTTP reservation concurrency, independent client reads, staff authorization, project isolation, record version checks, key rotation, cross-origin write rejection, backup integrity, menu validation, cancellation, individual meal persistence and mocked email delivery. This does not substitute for physical phone/browser testing, a penetration test or an accreditation review.

## Design decisions and limits

SQLite and Python standard library were selected to keep the first release simple and subscription-free. It is not a Supabase-compatible replacement. Single instance only; no replicated database, failover, automatic backups, fine-grained identities, MFA, abuse protection, audit log, or production HTTPS setup. Generic API keys are service-level credentials. Staff uses a single server-side Basic authentication password; never expose plain HTTP across the internet. The underlying Python HTTP server is intended for evaluation, not a production-grade internet-facing service. Actual military executive dining information requires authorized infrastructure, information assurance and privacy review before use. No real guest data or credentials are included.

## Technical references

Python Software Foundation. (n.d.). *sqlite3: DB-API 2.0 interface for SQLite databases*. https://docs.python.org/3/library/sqlite3.html

Python Software Foundation. (n.d.). *http.server: HTTP servers*. https://docs.python.org/3/library/http.server.html

SQLite. (n.d.). *SQLite online backup API*. https://www.sqlite.org/backup.html
