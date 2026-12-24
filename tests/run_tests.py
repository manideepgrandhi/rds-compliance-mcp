#!/usr/bin/env python3
"""Offline tests for rds-inventory-mcp. Uses only the mock files in tests/fixtures."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SERVER = os.path.join(ROOT, "rds_inventory_mcp.py")
FIX = os.path.join(HERE, "fixtures")
BACKUP = os.path.join(FIX, "rds_backup_compliance_111111111111_222222222222_333333333333_20261126_120000.json")
PATCH = os.path.join(FIX, "rds_patch_compliance_111111111111_222222222222_20261105_215800.json")
INV = os.path.join(FIX, "rds_inventory_explorer_111111111111_222222222222_20261017_120000_data.json")
INV_PARAMS = os.path.join(FIX, "inventory_with_parameters_data.json")

PASS = 0
FAIL = 0


def check(desc, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("  ok   %s" % desc)
    else:
        FAIL += 1
        print("  FAIL %s %s" % (desc, detail))


def write_conf(d, backup=BACKUP, patch=PATCH, inventory=INV, max_rows="200", log_file="", omit=()):
    path = os.path.join(d, "test.conf")
    lines = ["# test conf"]
    vals = {"backup_data": backup, "patch_data": patch, "inventory_data": inventory,
            "max_rows": max_rows, "log_file": log_file}
    for k, v in vals.items():
        if k not in omit:
            lines.append("%s = %s" % (k, v))
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    return path


class Client:
    def __init__(self, conf):
        self.p = subprocess.Popen([sys.executable, SERVER, "--config", conf], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8")
        self.n = 0

    def send(self, method, params=None, notify=False):
        msg = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            msg["params"] = params
        if not notify:
            self.n += 1
            msg["id"] = self.n
        self.p.stdin.write(json.dumps(msg) + "\n")
        self.p.stdin.flush()
        if notify:
            return None
        return json.loads(self.p.stdout.readline())

    def call(self, name, args=None):
        r = self.send("tools/call", {"name": name, "arguments": args or {}})
        res = r.get("result", {})
        return res.get("content", [{}])[0].get("text", ""), res

    def close(self):
        self.p.stdin.close()
        self.p.wait(timeout=10)
        err = self.p.stderr.read()
        self.p.stdout.close()
        self.p.stderr.close()
        return err


def main():
    tmp = tempfile.mkdtemp(prefix="rcm_tests_")
    try:
        print("== MCP handshake over stdio")
        log = os.path.join(tmp, "calls.log")
        c = Client(write_conf(tmp, log_file=log))
        r = c.send("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                  "clientInfo": {"name": "test", "version": "1"}})
        check("initialize returns protocolVersion", r["result"].get("protocolVersion") == "2025-06-18", r)
        check("initialize returns serverInfo name", r["result"]["serverInfo"]["name"] == "rds-inventory-mcp")
        check("initialize advertises tools", "tools" in r["result"]["capabilities"])
        c.send("notifications/initialized", notify=True)
        r = c.send("tools/list")
        names = [t["name"] for t in r["result"]["tools"]]
        check("tools/list returns the 5 tools",
              names == ["backup_status", "patch_status", "inventory_search", "describe_server", "counts_by_account"], names)
        check("every tool is marked read-only", all(t["annotations"]["readOnlyHint"] is True for t in r["result"]["tools"]))
        check("no SQL tool", not any("sql" in n or "query" in n for n in names))
        r = c.send("ping")
        check("ping", r.get("result") == {})
        text, res = c.call("backup_status", {"status": "NON-COMPLIANT"})
        check("tools/call backup_status works", "4 servers match" in text, text)
        r = c.send("tools/call", {"name": "no_such_tool", "arguments": {}})
        check("unknown tool gives JSON-RPC error", "error" in r)
        c.p.stdin.write("this is not json\n")
        c.p.stdin.flush()
        r = json.loads(c.p.stdout.readline())
        check("bad JSON gives parse error, server stays up", r.get("error", {}).get("code") == -32700)
        err = c.close()
        check("nothing unexpected on stderr", err.strip() == "", err)
        with open(log, encoding="utf-8") as fh:
            logtxt = fh.read()
        check("tool calls are logged to log_file", "backup_status" in logtxt, logtxt)

        print("== backup")
        c = Client(write_conf(tmp))
        c.send("initialize", {"protocolVersion": "2024-11-05"})
        text, _ = c.call("backup_status", {"status": "non-compliant"})
        for s in ("billing-aurora-mysql", "legacy-mysql", "reports-pg", "payroll-sqlserver"):
            check("backup non-compliant lists %s" % s, s in text)
        check("backup result names the file", os.path.abspath(BACKUP) in text)
        check("backup result shows generated time IST and UTC",
              "2026-11-26 17:30 IST" in text and "2026-11-26 12:00 UTC" in text)
        text, _ = c.call("backup_status", {"account": "nonprod"})
        check("backup account filter by profile 'nonprod'", "2 servers match" in text and "payroll-sqlserver" in text, text)
        text, _ = c.call("backup_status", {"account": "nonprod-shared"})
        check("backup account filter by account name", "2 servers match" in text, text)
        text, _ = c.call("backup_status", {"account": "222222222222"})
        check("backup account filter by account ID", "2 servers match" in text, text)
        text, _ = c.call("backup_status", {"account": "dev"})
        check("backup account filter by profile 'dev' (account without name)", "3 servers match" in text, text)
        text, _ = c.call("backup_status", {"account": "nope"})
        check("unknown account gives a clear message", "No account matches 'nope'" in text, text)
        text, _ = c.call("backup_status", {"status": "not yet due"})
        check("backup NOT YET DUE filter", "2 servers match" in text and "fresh-pg" in text, text)

        print("== patch")
        text, _ = c.call("patch_status", {})
        check("patch totals from compliance_status: 23 = 14 / 8 / 1",
              "23 servers: 14 compliant, 8 non-compliant, 1 unknown" in text, text)
        check("patch does not report everything as UNKNOWN", "23 unknown" not in text)
        text, _ = c.call("patch_status", {"account": "prod", "status": "NON-COMPLIANT"})
        check("patch account filter by profile 'prod'", "7 servers match" in text, text)
        check("patch prod lists shop-aurora-mysql", "shop-aurora-mysql" in text and "dev-aurora-pg15" not in text)
        text, _ = c.call("patch_status", {"account": "prod-core"})
        check("patch account filter by account name 'prod-core'", "In prod-core (111111111111): 20 servers" in text, text)
        text, _ = c.call("patch_status", {"status": "unknown"})
        check("patch UNKNOWN filter finds old-aurora-pg11", "1 server matches" in text and "old-aurora-pg11" in text, text)
        check("patch result shows generated time", "2026-11-05 21:58 IST" in text and "2026-11-05 16:28 UTC" in text)

        print("== inventory")
        text, _ = c.call("inventory_search", {"deletion_protection": False})
        check("deletion protection off finds qa-mysql only",
              "1 of 9 servers" in text and "qa-mysql" in text and "crm-pg" not in text, text)
        text, _ = c.call("inventory_search", {"tag": "Owner=crm-team"})
        check("tag search Owner=crm-team finds 3 servers",
              "3 of 9 servers" in text and all(s in text for s in ("crm-pg ", "crm-pg-rr1", "crm-pg-replica-aps1")), text)
        text, _ = c.call("inventory_search", {"tag": "deletion"})
        check("tag search does not match raw field names", "0 of 9" in text, text)
        text, _ = c.call("inventory_search", {"engine": "aurora-postgresql"})
        check("engine search shows server names, not ARNs", "pay-aurora-use1" in text and "| arn:" not in text, text)
        text, _ = c.call("inventory_search", {"account": "nonprod"})
        check("inventory account filter by profile", "qa-mysql" in text and "crm-pg" not in text, text)
        text, _ = c.call("inventory_search", {"parameter": "rds.force_ssl"})
        check("parameters not collected is reported", "Parameters were not collected in this file" in text, text)
        check("inventory result shows generated time", "2026-10-17 12:00 IST" in text and "2026-10-17 06:30 UTC" in text)
        text, _ = c.call("counts_by_account", {"group_by": "engine"})
        check("counts by engine", "| aurora-postgresql | 2 | 0 |" in text and "| postgres | 1 | 3 |" in text, text)
        check("global cluster counted", "1 Aurora global cluster: pay-global" in text)
        check("counts by account matches sample", "| prod-payments (111111111111) | 8 | 3 | 3 | 2 | 20 | 12 | 7 | 1 |" in text, text)
        check("counts marks accounts missing from a report", "not in patch report" in text)

        print("== describe")
        text, _ = c.call("describe_server", {"server": "orders-aurora-pg15"})
        check("describe orders-aurora-pg15 combines full backup and patch records",
              "Backup:\norders-aurora-pg15, cluster" in text and "Patch:\norders-aurora-pg15, Aurora cluster" in text
              and "Status: COMPLIANT" in text and "Limit: 2" in text and "Recovery points (19):" in text, text)
        check("describe names all source files and times",
              text.count("(generated ") == 3, text)
        text, _ = c.call("describe_server", {"server": "orders-aurora"})
        check("describe orders-aurora shows inventory metadata",
              "orders-1  writer  tier 0  db.r7g.xlarge  us-east-1a  available" in text
              and "Deletion protection: on" in text and "Owner=orders-team" in text, text)
        for want in ("orders-aurora, Aurora cluster, aurora-mysql 8.0.mysql_aurora.3.08.2",
                     "Account: prod-payments (111111111111), profile prod, region us-east-1",
                     "Status: available. Engine mode: provisioned. Created: 2025-06-04 12:00 IST",
                     "ARN: arn:aws:rds:us-east-1:111111111111:cluster:orders-aurora",
                     "Resource ID: cluster-ORDERSAURORA",
                     "Custom endpoint: orders-reporting (READER, available), orders-reporting.cluster-custom-cxyzabc123.us-east-1.rds.amazonaws.com, static members orders-3",
                     "Writer: orders-1", "Multi-AZ: yes. Availability zones: us-east-1a, us-east-1b, us-east-1c",
                     "Storage type: aurora-iopt1. Encrypted: yes",
                     "Subnet group: db-private. Network: IPV4. Security groups: sg-0db0000000000002",
                     "Cluster parameter group: aurora-mysql-custom",
                     "Master username: admin. Password managed by RDS: no",
                     "Earliest restorable: 2026-10-03 12:00 IST. Latest restorable: 2026-10-17 11:55 IST",
                     "Auto minor upgrade on members: 3 on, 0 off",
                     "Certificate on members: rds-ca-rsa2048-g1, valid till 2035-01-03 12:00 IST",
                     "on member orders-2: system-update: Upgrade to Aurora MySQL 3.08.2 patch (next maintenance, 2026-10-23 12:00 IST)",
                     "Engine lifecycle: open-source-rds-extended-support"):
            check("describe orders-aurora has: %s" % want[:60], want in text, text)
        check("describe lists source files at the top with generated times",
              text.startswith("Inventory data: ") and text.split("\n")[0].endswith("UTC)"), text)
        check("describe orders-aurora does not borrow orders-aurora-pg15 compliance",
              "orders-aurora is not in the backup report" in text and "orders-aurora is not in the patch report" in text, text)
        check("describe says parameters not collected", "Parameters: not collected in this file" in text, text)
        text, _ = c.call("describe_server", {"server": "payroll"})
        check("describe partial name payroll -> payroll-sqlserver",
              "payroll-sqlserver, instance" in text and "monthly 10/12 missing Jun 2026, Sep 2026" in text, text)
        text, _ = c.call("describe_server", {"server": "does-not-exist"})
        check("describe unknown server", "No server named 'does-not-exist'" in text, text)
        text, res = c.call("describe_server", {"server": "qa-mysql"})
        check("raw AWS data not returned", "MasterUsername" not in text and '"raw"' not in text)
        check("describe standalone instance shows master username and instance fields",
              "qa-mysql, standalone instance, mysql 8.0.40, db.t4g.medium" in text
              and "Master username: dbadmin" in text and "Publicly accessible: yes" in text, text)
        text, _ = c.call("describe_server", {"server": "orders-2"})
        check("describe cluster member names its cluster", "Member of cluster: orders-aurora (reader)" in text, text)
        text, _ = c.call("describe_server", {"server": "pay-global"})
        check("describe global cluster lists member clusters",
              "pay-global, Global cluster" in text and "Member clusters (2):" in text and "pay-aurora-aps1  secondary" in text, text)
        text, _ = c.call("describe_server", {"server": "ledger-maz"})
        check("describe ledger-maz includes its full patch record",
              "ledger-maz, Multi-AZ DB cluster, postgres 16.4" in text and "Patch:\nledger-maz" in text
              and "Versions behind: 3" in text, text)
        c.close()

        print("== inventory with parameters")
        c = Client(write_conf(tmp, inventory=INV_PARAMS))
        c.send("initialize", {})
        text, _ = c.call("inventory_search", {"parameter": "rds.force_ssl", "parameter_value": "0"})
        check("parameter lookup on a --with-parameters file", "pay-aurora-use1" in text and "not collected" not in text, text)
        c.close()

        print("== one server: full backup and patch records")
        c = Client(write_conf(tmp))
        c.send("initialize", {})
        text, _ = c.call("backup_status", {"server": "reports-pg"})
        for want in ("reports-pg, instance, postgres 16.3, prod-payments (111111111111), us-east-1",
                     "Status: NON-COMPLIANT",
                     "Gaps: daily: retention 3d < 7d; daily 3/7 missing Fri 20 Nov, Sat 21 Nov, Sun 22 Nov, Mon 23 Nov",
                     "Daily: 3 of 7, FAIL", "Weekly: 4 of 4, OK. Latest weekly 2026-11-21, OK",
                     "Monthly: 12 of 12, OK. Latest monthly 2026-11-01, OK", "Yearly: OFF",
                     "Retention: 3 days. Backup window 04:00-04:30. Copy tags to snapshot: on",
                     "Last automated backup: 2026-11-26 13:30 IST",
                     "Backups held: 1 manual, 3 automated, 21 backup points",
                     "Weekly retention 35d, monthly retention 365d",
                     "Plans: prod-rds-plan / monthly-first-sun, prod-rds-plan / weekly-sat",
                     "Retention mismatch: weekly point has 35d, expected 30d (x8)",
                     "Excess: weekly 8 (expected 4-5)", "Point-in-time recovery: off",
                     "Created: 2024-06-09 00:00 UTC, age 900 days", "Recovery points (21):",
                     "2026-10-24 Sat   weekly   35d   not counted  prod vault"):
            check("backup_status reports-pg has: %s" % want[:60], want in text, text)
        check("backup_status one server is not the summary table", "| Server |" not in text and "servers match" not in text)
        check("backup_status one server names the file and time",
              os.path.abspath(BACKUP) in text and "2026-11-26 17:30 IST" in text)
        text, _ = c.call("backup_status", {"server": "REPORTS-PG"})
        check("backup_status one server, name in capitals", "Recovery points (21):" in text, text)
        text, _ = c.call("backup_status", {"server": "erp-oracle"})
        check("backup_status exact name wins over longer names containing it",
              "erp-oracle, instance" in text and "erp-oracle-rr" not in text, text)
        text, _ = c.call("backup_status", {"server": "orders"})
        check("backup_status several matches keeps the summary table",
              "| Server |" in text and "2 servers match" in text and "Recovery points" not in text, text)
        text, _ = c.call("backup_status", {"server": "nope-nothing"})
        check("backup_status no match keeps the summary lines", "0 servers match" in text and "Recovery points" not in text, text)
        text, _ = c.call("backup_status", {"server": "reports-pg", "account": "nonprod"})
        check("backup_status one server outside the account filter is not shown", "Recovery points" not in text, text)
        text, _ = c.call("backup_status", {})
        check("backup_status without server keeps the summary table", "| Server |" in text and "Recovery points" not in text)

        text, _ = c.call("patch_status", {"server": "ledger-maz"})
        for want in ("ledger-maz, Multi-AZ DB cluster, postgres 16.6", "Status: NON-COMPLIANT",
                     "Versions behind: 3. Limit: 2", "Newer versions: 16.8, 16.9, 16.10",
                     "Standard support ends: 2030-12-14", "Members (3): ledger-maz-1 (writer)",
                     "ARN: arn:aws:rds:us-east-1:111111111111:cluster:ledger-maz"):
            check("patch_status ledger-maz has: %s" % want[:60], want in text, text)
        check("patch_status one server is not the summary table", "| Server |" not in text, text)
        text, _ = c.call("patch_status", {"server": "aurora"})
        check("patch_status several matches keeps the summary table", "| Server |" in text, text)
        text, _ = c.call("patch_status", {"server": "billing-pg"})
        check("patch_status exact name wins over billing-pg-replica",
              "billing-pg, instance" in text and "billing-pg-replica" not in text, text)
        c.close()

        print("== describe with parameters collected")
        c = Client(write_conf(tmp, inventory=INV_PARAMS))
        c.send("initialize", {})
        text, _ = c.call("describe_server", {"server": "orders-aurora"})
        check("describe lists cluster and member parameter groups",
              "Parameters, cluster group aurora-mysql-custom: require_secure_transport=OFF, binlog_format=ROW, general_log=0" in text
              and "Parameters, member group orders-mysql80: slow_query_log=1, long_query_time=2" in text, text)
        text, _ = c.call("describe_server", {"server": "crm-pg"})
        check("describe shows Secrets Manager secret ARN and status, no password",
              "Password managed by RDS: yes. Secrets Manager secret: arn:aws:secretsmanager:" in text
              and "(status active)" in text and "password:" not in text.lower(), text)
        text, _ = c.call("describe_server", {"server": "qa-mysql"})
        check("describe reports a parameter group that could not be read", "could not be read" in text, text)
        c.close()

        print("== folders pick the right file type")
        mix = os.path.join(tmp, "mixed")
        os.makedirs(mix)
        now = time.time()
        def put(src, name, age):
            dst = os.path.join(mix, name)
            shutil.copyfile(src, dst)
            os.utime(dst, (now - age, now - age))
            return dst
        put(INV, os.path.basename(INV), 10)                      # newest file overall
        put(BACKUP, os.path.basename(BACKUP), 100)
        put(PATCH, os.path.basename(PATCH), 200)
        put(BACKUP, "rds_backup_111111111111_20261127.json", 5)   # raw --save-data file, newer
        with open(os.path.join(mix, "other.json"), "w") as fh:
            fh.write("{}")
        os.utime(os.path.join(mix, "other.json"), (now, now))
        c = Client(write_conf(tmp, backup=mix, patch=mix, inventory=mix))
        c.send("initialize", {})
        text, _ = c.call("backup_status", {})
        check("backup folder picks newest rds_backup_compliance_*.json", os.path.basename(BACKUP) in text
              and "Backup compliance: 13 servers" in text, text)
        text, _ = c.call("inventory_search", {})
        check("inventory folder picks the *_data.json file", os.path.basename(INV) in text and "9 servers" in text, text)
        text, _ = c.call("patch_status", {})
        check("patch folder picks the patch report", os.path.basename(PATCH) in text and "23 servers" in text, text)
        c.close()
        empty = os.path.join(tmp, "empty")
        os.makedirs(empty)
        shutil.copyfile(BACKUP, os.path.join(empty, os.path.basename(BACKUP)))
        c = Client(write_conf(tmp, inventory=empty))
        c.send("initialize", {})
        text, res = c.call("inventory_search", {})
        check("folder without that report's files gives a clear message", "No inventory data file" in text, text)
        c.close()
        c = Client(write_conf(tmp, inventory=BACKUP))
        c.send("initialize", {})
        text, _ = c.call("inventory_search", {})
        check("file of the wrong report type is rejected", "is not a inventory data file" in text
              or "not a inventory" in text or "is not a" in text, text)
        c.close()

        print("== missing paths")
        c = Client(write_conf(tmp, patch="", inventory=os.path.join(tmp, "missing.json")))
        c.send("initialize", {})
        text, res = c.call("patch_status", {})
        check("empty path: clear message", "patch_data is empty" in text and res.get("isError") is True, text)
        text, res = c.call("inventory_search", {})
        check("missing file: clear message", "file not found" in text, text)
        text, _ = c.call("backup_status", {})
        check("other sources still work", "13 servers" in text, text)
        text, _ = c.call("describe_server", {"server": "legacy-mysql"})
        check("describe works with missing sources",
              "Backup:\nlegacy-mysql" in text and "Status: NON-COMPLIANT" in text and "is empty" in text, text)
        c.close()

        print("== config errors")
        conf = write_conf(tmp, omit=("max_rows", "log_file"))
        p = subprocess.run([sys.executable, SERVER, "--config", conf], input="", capture_output=True, text=True)
        check("missing keys: exit 1", p.returncode == 1)
        check("missing keys are listed", "max_rows" in p.stderr and "log_file" in p.stderr, p.stderr)
        p = subprocess.run([sys.executable, SERVER, "--config", os.path.join(tmp, "nope.conf")], input="",
                           capture_output=True, text=True)
        check("missing conf file: exit 1 with message", p.returncode == 1 and "Config file not found" in p.stderr, p.stderr)
        conf = write_conf(tmp, max_rows="lots")
        p = subprocess.run([sys.executable, SERVER, "--config", conf], input="", capture_output=True, text=True)
        check("bad max_rows: clear message", p.returncode == 1 and "max_rows" in p.stderr, p.stderr)
        c = Client(write_conf(tmp, max_rows="2"))
        c.send("initialize", {})
        text, _ = c.call("patch_status", {})
        check("max_rows limits rows", "Showing the first 2 of 23 rows" in text, text)
        c.close()

        print("== max_rows default comes from conf only")
        with open(SERVER, encoding="utf-8") as fh:
            src = fh.read()
        check("no hardcoded max_rows default", "max_rows\", 200" not in src and "MAX_ROWS =" not in src)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("\nPassed: %d  Failed: %d" % (PASS, FAIL))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
