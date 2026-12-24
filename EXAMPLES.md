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
Inventory data: tests/fixtures/rds_inventory_explorer_111111111111_222222222222_20261017_120000_data.json (generated 2026-10-17 12:00 IST / 2026-10-17 06:30 UTC)
Backup report: tests/fixtures/rds_backup_compliance_111111111111_222222222222_333333333333_20261126_120000.json (generated 2026-11-26 17:30 IST / 2026-11-26 12:00 UTC)
Patch report: tests/fixtures/rds_patch_compliance_111111111111_222222222222_20261105_215800.json (generated 2026-11-05 21:58 IST / 2026-11-05 16:28 UTC)

Inventory: orders-aurora-pg15 is not in the inventory data.

Backup:
orders-aurora-pg15, cluster, aurora-postgresql 15.8, prod-payments (111111111111), us-east-1
Status: COMPLIANT
Warnings: retention doesn't match: 2 recovery points (2555d, never expires) not counted
Global cluster: orders-global (primary)
Daily: 7 of 7, OK
Weekly: 4 of 4, OK. Latest weekly 2026-11-21, OK
Monthly: 12 of 12, OK. Latest monthly 2026-11-01, OK
Yearly: OFF
Retention: 7 days. Backup window 03:00-03:30. Copy tags to snapshot: off
Last automated backup: 2026-11-26 12:30 IST
Backups held: 4 manual, 7 automated, 19 backup points
Weekly retention 35d, monthly retention 365d
Plans: prod-rds-plan / monthly-first-sun, prod-rds-plan / weekly-sat
Schedules: cron(0 4 ? * 1#1 *) (Etc/UTC), cron(0 5 ? * SAT *) (Etc/UTC)
Retention mismatch: weekly point has 35d, expected 30d (x4)
Excess: none
Point-in-time recovery: off
Created: 2024-03-01 00:00 UTC, age 1000 days

Recovery points (19):
2026-11-21 Sat   weekly   35d   counted      prod vault
2026-11-16 Mon   mismatch 2555d not counted  Default
2026-11-14 Sat   weekly   35d   counted      prod vault
2026-11-07 Sat   weekly   35d   counted      prod vault
2026-11-01 Sun   monthly  365d  counted      prod vault
2026-10-31 Sat   weekly   35d   counted      prod vault
2026-10-24 Sat   weekly   35d   not counted  prod vault
2026-10-04 Sun   monthly  365d  counted      prod vault
2026-09-06 Sun   monthly  365d  counted      prod vault
2026-08-02 Sun   monthly  365d  counted      prod vault
2026-07-05 Sun   monthly  365d  counted      prod vault
2026-06-07 Sun   monthly  365d  counted      prod vault
2026-05-03 Sun   monthly  365d  counted      prod vault
2026-04-05 Sun   monthly  365d  counted      prod vault
2026-03-01 Sun   monthly  365d  counted      prod vault
2026-02-01 Sun   monthly  365d  counted      prod vault
2026-01-04 Sun   monthly  365d  counted      prod vault
2025-12-07 Sun   monthly  365d  counted      prod vault
2025-11-16 Sun   mismatch never not counted  Default

Patch:
orders-aurora-pg15, Aurora cluster, aurora-postgresql 15.8, prod-core (111111111111), us-east-1, profile prod
Status: COMPLIANT
Current version: 15.8. Latest minor: 15.12. Versions behind: 2. Limit: 2. Major version: 15
Newer versions: 15.10, 15.12
Default auto upgrade target: 15.12. Major upgrade targets: 2. Excluded targets: none
Auto minor upgrade: on
Standard support ends: 2030-02-17. Extended support ends: 2033-02-21. Support days left: 1199
Support flag: ok. Past standard support: no. Nearing end of support: no. Deprecated version: no
Members (3): orders-pg15-1 (writer), orders-pg15-2, orders-pg15-3
Maintenance window: sun:02:30-sun:03:00 IST / sat:21:00-sat:21:30 UTC
Next maintenance: 2026-11-12 (6 days)
Pending actions (2):
  system-update on cluster (auto-apply 2026-11-22, forced 2026-12-22) - Upgrade to Aurora PostgreSQL 15.8.1 patch
  os-upgrade on member orders-pg15-2 (opt-in: next-maintenance) - New Operating System update is available
ARN: arn:aws:rds:us-east-1:111111111111:cluster:orders-aurora-pg15
Tags: Environment=prod, Owner=orders, Application=orders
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
Inventory data: tests/fixtures/rds_inventory_explorer_111111111111_222222222222_20261017_120000_data.json (generated 2026-10-17 12:00 IST / 2026-10-17 06:30 UTC)
Backup report: tests/fixtures/rds_backup_compliance_111111111111_222222222222_333333333333_20261126_120000.json (generated 2026-11-26 17:30 IST / 2026-11-26 12:00 UTC)
Patch report: tests/fixtures/rds_patch_compliance_111111111111_222222222222_20261105_215800.json (generated 2026-11-05 21:58 IST / 2026-11-05 16:28 UTC)

orders-aurora, Aurora cluster, aurora-mysql 8.0.mysql_aurora.3.08.2
Account: prod-payments (111111111111), profile prod, region us-east-1
Status: available. Engine mode: provisioned. Created: 2025-06-04 12:00 IST
ARN: arn:aws:rds:us-east-1:111111111111:cluster:orders-aurora
Resource ID: cluster-ORDERSAURORA

Writer endpoint: orders-aurora.cluster-cxyzabc123.us-east-1.rds.amazonaws.com
Reader endpoint: orders-aurora.cluster-ro-cxyzabc123.us-east-1.rds.amazonaws.com
Custom endpoint: orders-reporting (READER, available), orders-reporting.cluster-custom-cxyzabc123.us-east-1.rds.amazonaws.com, static members orders-3
Port: 3306

Members (3):
orders-1  writer  tier 0  db.r7g.xlarge  us-east-1a  available  parameter group orders-mysql80  auto minor on  Performance Insights on
orders-2  reader  tier 1  db.r7g.xlarge  us-east-1b  available  parameter group orders-mysql80  auto minor on  Performance Insights on
orders-3  reader  tier 2  db.r7g.xlarge  us-east-1c  available  parameter group orders-mysql80  auto minor on  Performance Insights on
Writer: orders-1

Multi-AZ: yes. Availability zones: us-east-1a, us-east-1b, us-east-1c
Storage type: aurora-iopt1. Encrypted: yes
KMS key: arn:aws:kms:us-east-1:111111111111:key/00001111-2222-3333-444444444444
Subnet group: db-private. Network: IPV4. Security groups: sg-0db0000000000002
Cluster parameter group: aurora-mysql-custom
Deletion protection: on. IAM database authentication: on
Master username: admin. Password managed by RDS: no
Database name: none
Backup retention: 14 days. Backup window: 00:30-01:00 IST
Earliest restorable: 2026-10-03 12:00 IST. Latest restorable: 2026-10-17 11:55 IST
Copy tags to snapshot: yes
Maintenance window: sun:02:30-sun:03:00 IST
Auto minor upgrade on members: 3 on, 0 off
Certificate on members: rds-ca-rsa2048-g1, valid till 2035-01-03 12:00 IST
Performance Insights KMS: arn:aws:kms:us-east-1:111111111111:key/9e1f1111-2222-3333-444444444444
Global cluster: none. Read replicas: none. Log exports: none
Engine lifecycle: open-source-rds-extended-support

Pending:
db-upgrade: Upgrade to 8.0.mysql_aurora.3.10.0 (forced apply 2027-01-15 12:00 IST)
on member orders-2: system-update: Upgrade to Aurora MySQL 3.08.2 patch (next maintenance, 2026-10-23 12:00 IST)

Tags: Environment=prod, Owner=orders-team, Application=orders

Parameters: not collected in this file. Run rds-inventory-explorer with --with-parameters and --save-data to include them.

Backup: orders-aurora is not in the backup report.
Patch: orders-aurora is not in the patch report.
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

## Show me the backups for reports-pg.

Tool call: backup_status {"server": "reports-pg"}

When the server filter points at one server, the full backup record is returned, including every recovery point.
If it matches several servers, the summary table is returned instead.

~~~
Backup report: tests/fixtures/rds_backup_compliance_111111111111_222222222222_333333333333_20261126_120000.json (generated 2026-11-26 17:30 IST / 2026-11-26 12:00 UTC)

reports-pg, instance, postgres 16.3, prod-payments (111111111111), us-east-1
Status: NON-COMPLIANT
Gaps: daily: retention 3d < 7d; daily 3/7 missing Fri 20 Nov, Sat 21 Nov, Sun 22 Nov, Mon 23 Nov
Daily: 3 of 7, FAIL
Weekly: 4 of 4, OK. Latest weekly 2026-11-21, OK
Monthly: 12 of 12, OK. Latest monthly 2026-11-01, OK
Yearly: OFF
Retention: 3 days. Backup window 04:00-04:30. Copy tags to snapshot: on
Last automated backup: 2026-11-26 13:30 IST
Backups held: 1 manual, 3 automated, 21 backup points
Weekly retention 35d, monthly retention 365d
Plans: prod-rds-plan / monthly-first-sun, prod-rds-plan / weekly-sat
Schedules: cron(0 4 ? * 1#1 *) (Etc/UTC), cron(0 5 ? * SAT *) (Etc/UTC)
Retention mismatch: weekly point has 35d, expected 30d (x8)
Excess: weekly 8 (expected 4-5)
Point-in-time recovery: off
Created: 2024-06-09 00:00 UTC, age 900 days

Recovery points (21):
2026-11-21 Sat   weekly   35d   counted      prod vault
2026-11-21 Sat   weekly   35d   counted      prod vault
2026-11-14 Sat   weekly   35d   counted      prod vault
2026-11-14 Sat   weekly   35d   counted      prod vault
2026-11-07 Sat   weekly   35d   counted      prod vault
2026-11-07 Sat   weekly   35d   counted      prod vault
2026-11-01 Sun   monthly  365d  counted      prod vault
2026-10-31 Sat   weekly   35d   counted      prod vault
2026-10-31 Sat   weekly   35d   counted      prod vault
2026-10-24 Sat   weekly   35d   not counted  prod vault
2026-10-04 Sun   monthly  365d  counted      prod vault
2026-09-06 Sun   monthly  365d  counted      prod vault
2026-08-02 Sun   monthly  365d  counted      prod vault
2026-07-05 Sun   monthly  365d  counted      prod vault
2026-06-07 Sun   monthly  365d  counted      prod vault
2026-05-03 Sun   monthly  365d  counted      prod vault
2026-04-05 Sun   monthly  365d  counted      prod vault
2026-03-01 Sun   monthly  365d  counted      prod vault
2026-02-01 Sun   monthly  365d  counted      prod vault
2026-01-04 Sun   monthly  365d  counted      prod vault
2025-12-07 Sun   monthly  365d  counted      prod vault
~~~

## Show me the patch status of ledger-maz.

Tool call: patch_status {"server": "ledger-maz"}

~~~
Patch report: tests/fixtures/rds_patch_compliance_111111111111_222222222222_20261105_215800.json (generated 2026-11-05 21:58 IST / 2026-11-05 16:28 UTC)

ledger-maz, Multi-AZ DB cluster, postgres 16.6, prod-core (111111111111), us-east-1, profile prod
Status: NON-COMPLIANT
Current version: 16.6. Latest minor: 16.10. Versions behind: 3. Limit: 2. Major version: 16
Newer versions: 16.8, 16.9, 16.10
Default auto upgrade target: none. Major upgrade targets: 0. Excluded targets: none
Auto minor upgrade: on
Standard support ends: 2030-12-14. Extended support ends: 2033-12-18. Support days left: 1499
Support flag: ok. Past standard support: no. Nearing end of support: no. Deprecated version: no
Members (3): ledger-maz-1 (writer), ledger-maz-2, ledger-maz-3
Maintenance window: sun:02:30-sun:03:00 IST / sat:21:00-sat:21:30 UTC
Next maintenance: none
Pending actions: none
ARN: arn:aws:rds:us-east-1:111111111111:cluster:ledger-maz
Tags: Environment=prod, Owner=finance, Application=ledger
~~~

## Show me the metadata for orders-aurora (inventory file saved with --with-parameters).

Tool call: describe_server {"server": "orders-aurora"}

This uses tests/fixtures/inventory_with_parameters_data.json, so the parameter groups of the server are listed.

~~~
Inventory data: tests/fixtures/inventory_with_parameters_data.json (generated 2026-10-17 12:00 IST / 2026-10-17 06:30 UTC)
Backup report: tests/fixtures/rds_backup_compliance_111111111111_222222222222_333333333333_20261126_120000.json (generated 2026-11-26 17:30 IST / 2026-11-26 12:00 UTC)
Patch report: tests/fixtures/rds_patch_compliance_111111111111_222222222222_20261105_215800.json (generated 2026-11-05 21:58 IST / 2026-11-05 16:28 UTC)

orders-aurora, Aurora cluster, aurora-mysql 8.0.mysql_aurora.3.08.2
Account: 111111111111, profile prod, region us-east-1
Status: available. Engine mode: provisioned. Created: 2025-06-04 12:00 IST
ARN: arn:aws:rds:us-east-1:111111111111:cluster:orders-aurora
Resource ID: cluster-ORDERSAURORA

Writer endpoint: orders-aurora.cluster-cxyzabc123.us-east-1.rds.amazonaws.com
Reader endpoint: orders-aurora.cluster-ro-cxyzabc123.us-east-1.rds.amazonaws.com
Custom endpoint: orders-reporting (READER, available), orders-reporting.cluster-custom-cxyzabc123.us-east-1.rds.amazonaws.com, static members orders-3
Port: 3306

Members (3):
orders-1  writer  tier 0  db.r7g.xlarge  us-east-1a  available  parameter group orders-mysql80  auto minor on  Performance Insights on
orders-2  reader  tier 1  db.r7g.xlarge  us-east-1b  available  parameter group orders-mysql80  auto minor on  Performance Insights on
orders-3  reader  tier 2  db.r7g.xlarge  us-east-1c  available  parameter group orders-mysql80  auto minor on  Performance Insights on
Writer: orders-1

Multi-AZ: yes. Availability zones: us-east-1a, us-east-1b, us-east-1c
Storage type: aurora-iopt1. Encrypted: yes
KMS key: arn:aws:kms:us-east-1:111111111111:key/00001111-2222-3333-444444444444
Subnet group: db-private. Network: IPV4. Security groups: sg-0db0000000000002
Cluster parameter group: aurora-mysql-custom
Deletion protection: on. IAM database authentication: on
Master username: admin. Password managed by RDS: no
Database name: none
Backup retention: 14 days. Backup window: 00:30-01:00 IST
Earliest restorable: 2026-10-03 12:00 IST. Latest restorable: 2026-10-17 11:55 IST
Copy tags to snapshot: yes
Maintenance window: sun:02:30-sun:03:00 IST
Auto minor upgrade on members: 3 on, 0 off
Certificate on members: rds-ca-rsa2048-g1, valid till 2035-01-03 12:00 IST
Performance Insights KMS: arn:aws:kms:us-east-1:111111111111:key/9e1f1111-2222-3333-444444444444
Global cluster: none. Read replicas: none. Log exports: none
Engine lifecycle: open-source-rds-extended-support

Pending:
db-upgrade: Upgrade to 8.0.mysql_aurora.3.10.0 (forced apply 2027-01-15 12:00 IST)
on member orders-2: system-update: Upgrade to Aurora MySQL 3.08.2 patch (next maintenance, 2026-10-23 12:00 IST)

Tags: Environment=prod, Owner=orders-team, Application=orders

Parameters, cluster group aurora-mysql-custom: require_secure_transport=OFF, binlog_format=ROW, general_log=0
Parameters, member group orders-mysql80: slow_query_log=1, long_query_time=2

Backup: orders-aurora is not in the backup report.
Patch: orders-aurora is not in the patch report.
~~~
