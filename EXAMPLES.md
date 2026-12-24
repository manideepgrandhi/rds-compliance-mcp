# Examples

Questions asked in Claude Desktop, with the tool output the server returns. All data is mock data from
tests/fixtures; names and account numbers are fake. In these examples the data paths in the conf point to
the tests/fixtures folder files. Claude Desktop words the final chat reply itself from this output.

## Which servers are non-compliant for backup?

Tool call: backup_status {"status": "NON-COMPLIANT"}

~~~
Backup report: tests/fixtures/rds_backup_compliance_111111111111_222222222222_333333333333_20261126_120000.json (generated 2026-11-26 17:30 IST / 2026-11-26 12:00 UTC)
Backup compliance: 13 servers: 7 compliant, 4 non-compliant, 2 not yet due.
4 servers match (status NON-COMPLIANT).

| Account | Region | Server | Engine | Status | Gaps | Retention (days) | Last automated backup |
|---|---|---|---|---|---|---|---|
| prod-payments (111111111111) | us-east-1 | billing-aurora-mysql | aurora-mysql 8.0.mysql_aurora.3.08.0 | NON-COMPLIANT | weekly 3/4 missing Sat 14 Nov | 7 | 2026-11-26 12:30 IST |
| prod-payments (111111111111) | us-east-1 | legacy-mysql | mysql 8.0.39 | NON-COMPLIANT | daily: last automated 74h ago; daily 5/7 missing Tue 24 Nov, Wed 25 Nov | 7 | 2026-11-23 15:30 IST |
| prod-payments (111111111111) | us-east-1 | reports-pg | postgres 16.3 | NON-COMPLIANT | daily: retention 3d < 7d; daily 3/7 missing Fri 20 Nov, Sat 21 Nov, Sun 22 Nov, Mon 23 Nov | 3 | 2026-11-26 13:30 IST |
| nonprod-shared (222222222222) | ap-south-1 | payroll-sqlserver | sqlserver-se 15.00.4415.2.v1 | NON-COMPLIANT | monthly 10/12 missing Jun 2026, Sep 2026 | 7 | 2026-11-26 09:30 IST |
~~~

## How is patch compliance in prod?

Tool call: patch_status {"account": "prod", "status": "NON-COMPLIANT"}

~~~
Patch report: tests/fixtures/rds_patch_compliance_111111111111_222222222222_20261105_215800.json (generated 2026-11-05 21:58 IST / 2026-11-05 16:28 UTC)
Patch compliance, all accounts: 23 servers: 14 compliant, 8 non-compliant, 1 unknown. A server is compliant when it is at most 2 version(s) behind the latest minor.
In prod-core (111111111111): 20 servers: 12 compliant, 7 non-compliant, 1 unknown.
7 servers match (status NON-COMPLIANT).

| Account | Region | Server | Engine | Current | Latest minor | Versions behind | Status | Note |
|---|---|---|---|---|---|---|---|---|
| prod-core (111111111111) | us-east-1 | analytics-pg | postgres | 13.18 | 13.22 | 3 | NON-COMPLIANT |  |
| prod-core (111111111111) | us-east-1 | hr-sql | sqlserver-se | 15.00.4410.1.v1 | 15.00.4430.1.v1 | 3 | NON-COMPLIANT |  |
| prod-core (111111111111) | us-east-1 | inv-mysql | mysql | 8.0.36 | 8.0.43 | 6 | NON-COMPLIANT | auto minor upgrade is off |
| prod-core (111111111111) | us-east-1 | ledger-maz | postgres | 16.6 | 16.10 | 3 | NON-COMPLIANT |  |
| prod-core (111111111111) | us-east-1 | legacy-aurora-pg12 | aurora-postgresql | 12.15 | 12.22 | 6 | NON-COMPLIANT |  |
| prod-core (111111111111) | us-east-1 | reports-aurora-pg14 | aurora-postgresql | 14.12 | 14.17 | 3 | NON-COMPLIANT | auto minor upgrade is off |
| prod-core (111111111111) | us-east-1 | shop-aurora-mysql | aurora-mysql | 8.0.mysql_aurora.3.05.2 | 8.0.mysql_aurora.3.10.0 | 5 | NON-COMPLIANT | auto minor upgrade is off on some members |
~~~

## Tell me about orders-aurora-pg15.

Tool call: describe_server {"server": "orders-aurora-pg15"}

~~~
Sources:
- Inventory data: tests/fixtures/rds_inventory_explorer_111111111111_222222222222_20261017_120000_data.json (generated 2026-10-17 12:00 IST / 2026-10-17 06:30 UTC)
- Backup report: tests/fixtures/rds_backup_compliance_111111111111_222222222222_333333333333_20261126_120000.json (generated 2026-11-26 17:30 IST / 2026-11-26 12:00 UTC)
- Patch report: tests/fixtures/rds_patch_compliance_111111111111_222222222222_20261105_215800.json (generated 2026-11-05 21:58 IST / 2026-11-05 16:28 UTC)

- Inventory: orders-aurora-pg15 is not in the inventory data.
- Backup: compliant. (prod-payments (111111111111), us-east-1, aurora-postgresql 15.8)
  - daily 7/7 OK; weekly 4/4 OK; monthly 12/12 OK. Retention 7 days. Last automated backup 2026-11-26 12:30 IST.
- Patch: compliant. Current 15.8, latest minor 15.12, 2 version(s) behind, limit 2. (prod-core (111111111111), us-east-1, aurora-postgresql)
~~~

## Give me compliance counts by account.

Tool call: counts_by_account {}

~~~
Sources:
- Backup report: tests/fixtures/rds_backup_compliance_111111111111_222222222222_333333333333_20261126_120000.json (generated 2026-11-26 17:30 IST / 2026-11-26 12:00 UTC)
- Patch report: tests/fixtures/rds_patch_compliance_111111111111_222222222222_20261105_215800.json (generated 2026-11-05 21:58 IST / 2026-11-05 16:28 UTC)
- Inventory data: tests/fixtures/rds_inventory_explorer_111111111111_222222222222_20261017_120000_data.json (generated 2026-10-17 12:00 IST / 2026-10-17 06:30 UTC)

| Account | Backup: servers | Backup compliant | Backup non-compliant | Backup not yet due | Patch: servers | Patch compliant | Patch non-compliant | Patch unknown | Inventory: servers | Clusters | Standalone instances |
|---|---|---|---|---|---|---|---|---|---|---|---|
| prod-payments (111111111111) | 8 | 3 | 3 | 2 | 20 | 12 | 7 | 1 | 8 | 4 | 4 |
| nonprod-shared (222222222222) | 2 | 1 | 1 | 0 | 3 | 2 | 1 | 0 | 1 | 0 | 1 |
| 333333333333 | 3 | 3 | 0 | 0 | not in patch report |  |  |  | not in inventory data |  |  |
~~~

## Which servers have deletion protection off?

Tool call: inventory_search {"deletion_protection": false}

~~~
Inventory data: tests/fixtures/rds_inventory_explorer_111111111111_222222222222_20261017_120000_data.json (generated 2026-10-17 12:00 IST / 2026-10-17 06:30 UTC)
1 of 9 servers (clusters and standalone instances) has deletion protection off.
Cluster members are not listed separately; use describe_server on a cluster to see its members, or include_members=true.

| Account | Region | Server | Type | Engine | Status | Deletion protection | Tags |
|---|---|---|---|---|---|---|---|
| nonprod-shared (222222222222) | ap-south-1 | qa-mysql | standalone instance | mysql 8.0.40 | available | off | Environment=qa, Owner=qa-team, Application=orders</script><b>x, cost-center==HYPERLINK("http://x") |
~~~

## Show me the metadata for orders-aurora.

Tool call: describe_server {"server": "orders-aurora"}

~~~
Sources:
- Inventory data: tests/fixtures/rds_inventory_explorer_111111111111_222222222222_20261017_120000_data.json (generated 2026-10-17 12:00 IST / 2026-10-17 06:30 UTC)
- Backup report: tests/fixtures/rds_backup_compliance_111111111111_222222222222_333333333333_20261126_120000.json (generated 2026-11-26 17:30 IST / 2026-11-26 12:00 UTC)
- Patch report: tests/fixtures/rds_patch_compliance_111111111111_222222222222_20261105_215800.json (generated 2026-11-05 21:58 IST / 2026-11-05 16:28 UTC)

Inventory: orders-aurora is a cluster, aurora-mysql 8.0.mysql_aurora.3.08.2, in prod-payments (111111111111), us-east-1. Status: available.
- 3 members: orders-1 (writer, db.r7g.xlarge), orders-2 (reader, db.r7g.xlarge), orders-3 (reader, db.r7g.xlarge).
- Deletion protection is on, storage is encrypted, IAM database authentication is on.
- Backups are kept for 14 days, backup window 00:30-01:00 IST.
- Maintenance window sun:02:30-sun:03:00 IST.
- Pending: db-upgrade: Upgrade to 8.0.mysql_aurora.3.10.0 (forced apply 2027-01-15 12:00 IST).
- Pending: on member orders-2: system-update: Upgrade to Aurora MySQL 3.08.2 patch.
- Tags: Environment=prod, Owner=orders-team, Application=orders.
- Endpoint: writer orders-aurora.cluster-cxyzabc123.us-east-1.rds.amazonaws.com
- Endpoint: reader orders-aurora.cluster-ro-cxyzabc123.us-east-1.rds.amazonaws.com
- Parameters were not collected in this file.
- Backup: orders-aurora is not in the backup report.
- Patch: orders-aurora is not in the patch report.
~~~

## How many databases do I have by engine?

Tool call: counts_by_account {"group_by": "engine"}

~~~
Sources:
- Backup report: tests/fixtures/rds_backup_compliance_111111111111_222222222222_333333333333_20261126_120000.json (generated 2026-11-26 17:30 IST / 2026-11-26 12:00 UTC)
- Patch report: tests/fixtures/rds_patch_compliance_111111111111_222222222222_20261105_215800.json (generated 2026-11-05 21:58 IST / 2026-11-05 16:28 UTC)
- Inventory data: tests/fixtures/rds_inventory_explorer_111111111111_222222222222_20261017_120000_data.json (generated 2026-10-17 12:00 IST / 2026-10-17 06:30 UTC)

| Account | Backup: servers | Backup compliant | Backup non-compliant | Backup not yet due | Patch: servers | Patch compliant | Patch non-compliant | Patch unknown | Inventory: servers | Clusters | Standalone instances |
|---|---|---|---|---|---|---|---|---|---|---|---|
| prod-payments (111111111111) | 8 | 3 | 3 | 2 | 20 | 12 | 7 | 1 | 8 | 4 | 4 |
| nonprod-shared (222222222222) | 2 | 1 | 1 | 0 | 3 | 2 | 1 | 0 | 1 | 0 | 1 |
| 333333333333 | 3 | 3 | 0 | 0 | not in patch report |  |  |  | not in inventory data |  |  |

Inventory by engine:
| Engine | Clusters | Standalone instances |
|---|---|---|
| aurora-mysql | 1 | 0 |
| aurora-postgresql | 2 | 0 |
| mysql | 0 | 1 |
| postgres | 1 | 3 |
| sqlserver-se | 0 | 1 |

1 Aurora global cluster: pay-global.
~~~

## Which servers are tagged Owner=crm-team?

Tool call: inventory_search {"tag": "Owner=crm-team"}

~~~
Inventory data: tests/fixtures/rds_inventory_explorer_111111111111_222222222222_20261017_120000_data.json (generated 2026-10-17 12:00 IST / 2026-10-17 06:30 UTC)
3 of 9 servers (clusters and standalone instances) match (tag Owner=crm-team).
Cluster members are not listed separately; use describe_server on a cluster to see its members, or include_members=true.

| Account | Region | Server | Type | Engine | Status | Deletion protection | Tags |
|---|---|---|---|---|---|---|---|
| prod-payments (111111111111) | us-east-1 | crm-pg | standalone instance | postgres 16.8 | available | on | Environment=prod, Owner=crm-team, Application=crm |
| prod-payments (111111111111) | ap-south-1 | crm-pg-replica-aps1 | standalone instance | postgres 16.8 | available | on | Environment=dr, Owner=crm-team, Application=crm |
| prod-payments (111111111111) | us-east-1 | crm-pg-rr1 | standalone instance | postgres 16.8 | available | on | Environment=prod, Owner=crm-team, Application=crm |
~~~

## Which servers have rds.force_ssl off? (parameters not collected)

Tool call: inventory_search {"parameter": "rds.force_ssl"}

~~~
Inventory data: tests/fixtures/rds_inventory_explorer_111111111111_222222222222_20261017_120000_data.json (generated 2026-10-17 12:00 IST / 2026-10-17 06:30 UTC)
Parameters were not collected in this file. Run rds-inventory-explorer with --with-parameters and --save-data to answer questions about parameter values such as rds.force_ssl.
~~~

The last question uses the inventory file saved without --with-parameters, so the server says parameters
were not collected. With a file saved with --with-parameters, the same call lists each resource's value.
