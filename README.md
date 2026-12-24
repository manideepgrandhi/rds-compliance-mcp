# rds-inventory-mcp

A local MCP server for Claude Desktop. Ask plain-language questions about your RDS estate, and Claude answers
from the files your existing reports already write:

- the JSON report from **rds-backup-compliance** (`-F json`)
- the JSON report from **rds-patch-compliance** (`-F json`)
- the data file from **rds-inventory-explorer --save-data**

It only reads those files. It makes no AWS calls, opens no database connections, has no SQL tool and returns no
table rows. Answers are only as fresh as the last report run, and every answer names the file it read and when
that report was generated (IST and UTC).

Needs Python 3.8 or newer. Standard library only, so nothing to install with pip.

## Setup

1. Clone this repo and edit `rds_inventory_mcp.conf`. Each data path can be a report file, or a folder. In a
   folder, the newest file with that report's own name is used:

   | Setting | File picked in a folder |
   |---|---|
   | `backup_data` | `rds_backup_compliance_<accounts>_<date>_<time>.json` |
   | `patch_data` | `rds_patch_compliance_<accounts>_<date>_<time>.json` |
   | `inventory_data` | `rds_inventory_explorer_<accounts>_<date>_<time>_data.json` |

   Leave a path empty if you don't have that report. Its tools then say it is not configured.

2. Add the server to Claude Desktop's config file:
   - Windows: `%APPDATA%\Claude\claude_desktop_config.json`
   - macOS: `~/Library/Application Support/Claude/claude_desktop_config.json`

   ~~~json
   {
     "mcpServers": {
       "rds-inventory": {
         "command": "python",
         "args": [
           "C:/tools/rds-inventory-mcp/rds_inventory_mcp.py",
           "--config",
           "C:/tools/rds-inventory-mcp/rds_inventory_mcp.conf"
         ]
       }
     }
   }
   ~~~

   Use full paths. On Windows, if `python` is not found, use `py` as the command.

3. Restart Claude Desktop. The tools show up under the tools icon in the chat box.

## Settings

All settings are in `rds_inventory_mcp.conf` (`key = value`):

| Key | Meaning |
|---|---|
| `backup_data` | Backup compliance JSON report, or its folder |
| `patch_data` | Patch compliance JSON report, or its folder |
| `inventory_data` | Inventory explorer `--save-data` JSON file, or its folder |
| `max_rows` | Most rows one answer lists |
| `log_file` | Log of tool calls, one line each. Empty = no log |

If a key is missing, the server stops and lists the missing keys. Relative paths are relative to the conf file.

## Tools

| Tool | What it answers |
|---|---|
| `backup_status` | Backup compliance. Filter by account, status (COMPLIANT, NON-COMPLIANT, NOT YET DUE) and server. When the server filter points at one server, its full backup record is returned, including recovery points |
| `patch_status` | Patch (minor version) compliance. Filter by account, status (COMPLIANT, NON-COMPLIANT, UNKNOWN) and server. When the server filter points at one server, its full patch record is returned |
| `inventory_search` | List or search servers by name, engine, version, tag (`Key=Value`), deletion protection, account, region or type. With `parameter`, look up parameter values |
| `describe_server` | One server: all its inventory metadata (including parameter groups when parameters were collected), plus its full backup and patch records |
| `counts_by_account` | Counts per account across the three sources. `group_by: engine` adds inventory counts by engine |

Account filters match the 12-digit account ID, the account name or alias in that report, or the profile name
(for example `prod`).

Inventory lists count clusters and standalone instances as servers. Cluster members are shown under their cluster
by `describe_server`.

Parameter questions need an inventory file saved with `--with-parameters`. Otherwise the answer says parameters
were not collected in this file.

## Example questions

- Which servers are non-compliant for backup?
- How is patch compliance in prod?
- Tell me about orders-aurora-pg15.
- Show me the backups for reports-pg.
- Give me compliance counts by account.
- Which servers have deletion protection off?
- Show me the metadata for orders-aurora.
- How many databases do I have by engine?
- Which servers are tagged Owner=crm-team?

See [EXAMPLES.md](EXAMPLES.md) for the tool output of each.

## Tests

~~~
python tests/run_tests.py
~~~

## What's new

| Version | Date | Features |
|---|---|---|
| 0.1.0 | 2026-12-24 | First version: MCP server for Claude Desktop reading backup compliance, patch compliance and inventory explorer files |
