#!/usr/bin/env python3
"""rds-inventory-mcp: a local MCP server (stdio) for Claude Desktop.

Answers questions about RDS metadata from files that rds-backup-compliance,
rds-patch-compliance and rds-inventory-explorer (--save-data) already write.
Read-only. No AWS calls, no database connections, no SQL, no table rows.
Python 3 standard library only.
"""
import datetime
import fnmatch
import json
import os
import re
import sys

SERVER_NAME = "rds-inventory-mcp"
SERVER_VERSION = "0.1.0"
PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
DEFAULT_PROTOCOL = "2025-03-26"

CONF_NAME = "rds_inventory_mcp.conf"
REQUIRED_KEYS = ("backup_data", "patch_data", "inventory_data", "max_rows", "log_file")

SOURCES = {
    "backup": {
        "key": "backup_data",
        "label": "Backup report",
        "pattern": "rds_backup_compliance_*.json",
        "tool": "rds-backup-compliance",
    },
    "patch": {
        "key": "patch_data",
        "label": "Patch report",
        "pattern": "rds_patch_compliance_*.json",
        "tool": "rds-patch-compliance",
    },
    "inventory": {
        "key": "inventory_data",
        "label": "Inventory data",
        "pattern": "rds_inventory_explorer_*_data.json",
        "tool": "rds-inventory-explorer --save-data",
    },
}

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


class ConfigError(Exception):
    pass


class SourceError(Exception):
    """A source file is not configured, missing or not the expected report."""


# ---------------------------------------------------------------- config

def load_config(path):
    if not path or not os.path.isfile(path):
        raise ConfigError("Config file not found: %s" % (path or "(none)"))
    values = {}
    with open(path, "r", encoding="utf-8-sig") as fh:
        for raw in fh:
            line = raw.strip()
            if not line or line.startswith("#") or line.startswith(";"):
                continue
            if "=" not in line:
                continue
            k, v = line.split("=", 1)
            k = k.strip().lower()
            v = v.strip()
            if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
                v = v[1:-1]
            values[k] = v
    missing = [k for k in REQUIRED_KEYS if k not in values]
    if missing:
        raise ConfigError("Config file %s is missing required key(s): %s. "
                          "Add them (a data path may be left empty)." % (path, ", ".join(missing)))
    try:
        max_rows = int(values["max_rows"])
        if max_rows < 1:
            raise ValueError
    except ValueError:
        raise ConfigError("max_rows in %s must be a whole number of 1 or more (got '%s')."
                          % (path, values["max_rows"]))
    base = os.path.dirname(os.path.abspath(path))

    def resolve(p):
        if not p:
            return ""
        p = os.path.expanduser(p)
        if not os.path.isabs(p):
            p = os.path.join(base, p)
        return os.path.normpath(p)

    return {
        "path": os.path.abspath(path),
        "backup": resolve(values["backup_data"]),
        "patch": resolve(values["patch_data"]),
        "inventory": resolve(values["inventory_data"]),
        "max_rows": max_rows,
        "log_file": resolve(values["log_file"]),
    }


# ---------------------------------------------------------------- sources

def _looks_like(kind, doc):
    if not isinstance(doc, dict):
        return False
    if kind == "backup":
        return doc.get("tool") == "rds_backup_compliance_report" and isinstance(doc.get("rows"), list)
    if kind == "patch":
        return isinstance(doc.get("meta"), dict) and isinstance(doc.get("rows"), list) and \
            any("compliance_status" in r for r in doc["rows"] if isinstance(r, dict)) or \
            (isinstance(doc.get("meta"), dict) and "max_behind" in doc.get("meta", {}) and isinstance(doc.get("rows"), list))
    if kind == "inventory":
        return doc.get("schema") == "rds-inventory-explorer/data" and isinstance(doc.get("resources"), list)
    return False


def _read_json(path):
    try:
        with open(path, "r", encoding="utf-8-sig") as fh:
            return json.load(fh)
    except (OSError, ValueError) as exc:
        raise SourceError("Cannot read %s: %s" % (path, exc))


def find_source(cfg, kind):
    """Return (path, doc) for a source, or raise SourceError with a clear message."""
    info = SOURCES[kind]
    p = cfg[kind]
    if not p:
        raise SourceError("%s is not configured: %s is empty in %s." % (info["label"], info["key"], cfg["path"]))
    if os.path.isdir(p):
        names = [n for n in os.listdir(p)
                 if fnmatch.fnmatch(n, info["pattern"]) and os.path.isfile(os.path.join(p, n))]
        good = []
        for n in names:
            full = os.path.join(p, n)
            try:
                doc = _read_json(full)
            except SourceError:
                continue
            if _looks_like(kind, doc):
                good.append((os.path.getmtime(full), n, full, doc))
        if not good:
            raise SourceError("No %s file (%s) found in folder %s." % (info["label"].lower(), info["pattern"], p))
        good.sort(key=lambda t: (t[0], t[1]))
        _, _, full, doc = good[-1]
        return full, doc
    if not os.path.isfile(p):
        raise SourceError("%s file not found: %s (set in %s as %s)." % (info["label"], p, cfg["path"], info["key"]))
    doc = _read_json(p)
    if not _looks_like(kind, doc):
        raise SourceError("%s is not a %s file (expected output of %s)." % (p, info["label"].lower(), info["tool"]))
    return p, doc


def source_header(kind, path, doc):
    if kind == "patch":
        meta = doc.get("meta") or {}
        utc, local = meta.get("generated_utc", ""), meta.get("generated_local", "")
    else:
        utc, local = doc.get("generated_utc", ""), doc.get("generated_local", "")
    return {
        "report": SOURCES[kind]["label"],
        "file": os.path.abspath(path),
        "generated_utc": utc,
        "generated_local": local,
    }


def header_line(h):
    return "%s: %s (generated %s / %s)" % (h["report"], h["file"], h["generated_local"] or "?", h["generated_utc"] or "?")


# ---------------------------------------------------------------- accounts

def account_index(kind, doc):
    """account id -> {names: set, profile: str, label: str}"""
    idx = {}
    if kind == "patch":
        accounts = (doc.get("meta") or {}).get("accounts") or []
    else:
        accounts = doc.get("accounts") or []
    for a in accounts:
        aid = str(a.get("account", ""))
        name = a.get("name") or a.get("alias") or ""
        idx[aid] = {"name": name, "profile": a.get("profile") or ""}
    return idx


def account_label(idx, aid, row_name=""):
    name = (idx.get(aid) or {}).get("name") or row_name or ""
    return "%s (%s)" % (name, aid) if name else aid


def account_matches(idx, aid, row_name, wanted):
    if not wanted:
        return True
    w = wanted.strip().lower()
    info = idx.get(str(aid)) or {}
    candidates = {str(aid).lower(), (row_name or "").lower(), (info.get("name") or "").lower(),
                  (info.get("profile") or "").lower()}
    candidates.discard("")
    return w in candidates


def known_accounts(idx):
    return ", ".join(sorted(account_label(idx, a) + (" [profile %s]" % i["profile"] if i["profile"] else "")
                            for a, i in idx.items()))


# ---------------------------------------------------------------- formatting

def md_table(headers, rows):
    def cell(v):
        s = "" if v is None else str(v)
        return s.replace("|", "\\|").replace("\n", " ")
    out = ["| " + " | ".join(headers) + " |", "|" + "|".join(["---"] * len(headers)) + "|"]
    for r in rows:
        out.append("| " + " | ".join(cell(v) for v in r) + " |")
    return "\n".join(out)


def yesno(v):
    if v is True:
        return "on"
    if v is False:
        return "off"
    return "unknown"


def local_of(v):
    if isinstance(v, dict):
        return v.get("local") or v.get("utc") or ""
    return v or ""


def plural(n, word):
    return "%d %s%s" % (n, word, "" if n == 1 else "s")


def norm_status(s, kind):
    if not s:
        return ""
    t = re.sub(r"[\s_]+", "-", s.strip().upper())
    aliases = {"NONCOMPLIANT": "NON-COMPLIANT", "NOT-COMPLIANT": "NON-COMPLIANT", "FAIL": "NON-COMPLIANT",
               "NOTYETDUE": "NOT YET DUE", "NOT-YET-DUE": "NOT YET DUE", "OK": "COMPLIANT"}
    t = aliases.get(t, t)
    if t == "NOT-YET-DUE":
        t = "NOT YET DUE"
    return t


def limit_rows(rows, max_rows):
    if len(rows) > max_rows:
        return rows[:max_rows], "\n\nShowing the first %d of %d rows (max_rows = %d)." % (max_rows, len(rows), max_rows)
    return rows, ""


def contains(hay, needle):
    return (needle or "").lower() in (hay or "").lower()


# ---------------------------------------------------------------- backup

def backup_counts(rows):
    c = {"COMPLIANT": 0, "NON-COMPLIANT": 0, "NOT YET DUE": 0}
    for r in rows:
        s = r.get("status", "")
        c[s] = c.get(s, 0) + 1
    return c


def backup_summary_text(c, total):
    parts = ["%d compliant" % c.get("COMPLIANT", 0), "%d non-compliant" % c.get("NON-COMPLIANT", 0)]
    if c.get("NOT YET DUE"):
        parts.append("%d not yet due" % c["NOT YET DUE"])
    other = total - sum(c.get(k, 0) for k in ("COMPLIANT", "NON-COMPLIANT", "NOT YET DUE"))
    if other:
        parts.append("%d other" % other)
    return "%s: %s" % (plural(total, "server"), ", ".join(parts))


def tool_backup_status(cfg, args):
    path, doc = find_source(cfg, "backup")
    h = source_header("backup", path, doc)
    idx = account_index("backup", doc)
    rows = [r for r in doc.get("rows", []) if isinstance(r, dict)]
    acct, status, server = args.get("account", ""), args.get("status", ""), args.get("server", "")
    notes = []
    if acct and not any(account_matches(idx, r.get("account_id"), r.get("account_name"), acct) for r in rows):
        notes.append("No account matches '%s'. Accounts in this report: %s." % (acct, known_accounts(idx)))
    scope = [r for r in rows if account_matches(idx, r.get("account_id"), r.get("account_name"), acct)]
    st = norm_status(status, "backup")
    sel = [r for r in scope if (not st or r.get("status", "") == st)
           and (not server or contains(r.get("identifier"), server))]
    one = None if notes else single_server_hit(sel, server)
    if one is not None:
        return "\n".join([header_line(h), ""] + backup_full_lines(one, idx, cfg["max_rows"])), {"sources": [h]}
    lines = [header_line(h)]
    scope_txt = " in %s" % acct if acct else ""
    lines.append("Backup compliance%s: %s." % (scope_txt, backup_summary_text(backup_counts(scope), len(scope))))
    if notes:
        lines.extend(notes)
    else:
        what = []
        if st:
            what.append("status %s" % st)
        if server:
            what.append("server name contains '%s'" % server)
        lines.append("%s match%s%s." % (plural(len(sel), "server"), "" if len(sel) != 1 else "es",
                                        (" (" + ", ".join(what) + ")") if what else ""))
        if sel:
            shown, more = limit_rows(sel, cfg["max_rows"])
            table = []
            for r in shown:
                detail = r.get("gaps") or ""
                if r.get("status") == "NOT YET DUE" and r.get("not_yet_due"):
                    detail = "not yet due: " + r["not_yet_due"]
                table.append([account_label(idx, r.get("account_id"), r.get("account_name")), r.get("region"),
                              r.get("identifier"), "%s %s" % (r.get("engine", ""), r.get("engine_version", "")),
                              r.get("status"), detail, r.get("retention_days"), r.get("last_automated_local") or ""])
            lines.append("")
            lines.append(md_table(["Account", "Region", "Server", "Engine", "Status", "Gaps", "Retention (days)",
                                   "Last automated backup"], table) + more)
    return "\n".join(lines), {"sources": [h]}


# ---------------------------------------------------------------- patch

def patch_counts(rows):
    c = {"COMPLIANT": 0, "NON-COMPLIANT": 0, "UNKNOWN": 0}
    for r in rows:
        s = r.get("compliance_status", "") or "UNKNOWN"
        c[s] = c.get(s, 0) + 1
    return c


def patch_summary_text(c, total):
    parts = ["%d compliant" % c.get("COMPLIANT", 0), "%d non-compliant" % c.get("NON-COMPLIANT", 0),
             "%d unknown" % c.get("UNKNOWN", 0)]
    return "%s: %s" % (plural(total, "server"), ", ".join(parts))


def tool_patch_status(cfg, args):
    path, doc = find_source(cfg, "patch")
    h = source_header("patch", path, doc)
    idx = account_index("patch", doc)
    rows = [r for r in doc.get("rows", []) if isinstance(r, dict)]
    acct, status, server = args.get("account", ""), args.get("status", ""), args.get("server", "")
    mb = (doc.get("meta") or {}).get("max_behind")
    lines = [header_line(h)]
    limit_txt = " A server is compliant when it is at most %s version(s) behind the latest minor." % mb if mb is not None else ""
    lines.append("Patch compliance, all accounts: %s.%s" % (patch_summary_text(patch_counts(rows), len(rows)), limit_txt))
    scope = [r for r in rows if account_matches(idx, r.get("account_id"), r.get("account_name"), acct)]
    if acct:
        if not scope:
            lines.append("No account matches '%s'. Accounts in this report: %s." % (acct, known_accounts(idx)))
            return "\n".join(lines), {"sources": [h]}
        labels = sorted({account_label(idx, r.get("account_id"), r.get("account_name")) for r in scope})
        lines.append("In %s: %s." % (", ".join(labels), patch_summary_text(patch_counts(scope), len(scope))))
    st = norm_status(status, "patch")
    sel = [r for r in scope if (not st or (r.get("compliance_status") or "UNKNOWN") == st)
           and (not server or contains(r.get("identifier"), server))]
    one = single_server_hit(sel, server)
    if one is not None:
        return "\n".join([header_line(h), ""] + patch_full_lines(one, idx, mb)), {"sources": [h]}
    what = []
    if st:
        what.append("status %s" % st)
    if server:
        what.append("server name contains '%s'" % server)
    lines.append("%s match%s%s." % (plural(len(sel), "server"), "" if len(sel) != 1 else "es",
                                    (" (" + ", ".join(what) + ")") if what else ""))
    if sel:
        order = {"NON-COMPLIANT": 0, "UNKNOWN": 1, "COMPLIANT": 2}
        sel = sorted(sel, key=lambda r: (order.get(r.get("compliance_status"), 3), str(r.get("account_id")),
                                         r.get("identifier", "")))
        shown, more = limit_rows(sel, cfg["max_rows"])
        table = [[account_label(idx, r.get("account_id"), r.get("account_name")), r.get("region"), r.get("identifier"),
                  r.get("engine"), r.get("current_version") or "", r.get("latest_minor_version") or "",
                  "" if r.get("versions_behind") is None else r.get("versions_behind"),
                  r.get("compliance_status") or "UNKNOWN", r.get("note") or ""] for r in shown]
        lines.append("")
        lines.append(md_table(["Account", "Region", "Server", "Engine", "Current", "Latest minor", "Versions behind",
                               "Status", "Note"], table) + more)
    return "\n".join(lines), {"sources": [h]}


# ---------------------------------------------------------------- inventory

TYPE_LABEL = {"global": "global cluster", "cluster": "cluster", "instance": "standalone instance",
              "member": "cluster member"}


def inv_units(doc):
    """Servers as the approved samples count them: clusters and standalone instances."""
    return [r for r in doc.get("resources", []) if isinstance(r, dict) and r.get("type") in ("cluster", "instance")]


def tag_list(r):
    t = r.get("tags") or []
    if isinstance(t, dict):
        return [(k, v) for k, v in t.items()]
    return [(x.get("k", ""), x.get("v", "")) for x in t if isinstance(x, dict)]


def tag_text(r):
    return ", ".join("%s=%s" % kv for kv in tag_list(r))


def parse_bool(v):
    if isinstance(v, bool):
        return v
    t = str(v).strip().lower()
    if t in ("true", "on", "yes", "1", "enabled"):
        return True
    if t in ("false", "off", "no", "0", "disabled"):
        return False
    raise ValueError("deletion_protection must be on/off (true/false), got '%s'" % v)


def tool_inventory_search(cfg, args):
    path, doc = find_source(cfg, "inventory")
    h = source_header("inventory", path, doc)
    idx = account_index("inventory", doc)
    lines = [header_line(h)]

    parameter = (args.get("parameter") or "").strip()
    if parameter:
        text, extra = inventory_parameter(doc, idx, parameter, args, cfg)
        return "\n".join(lines + text), {"sources": [h]}

    include_members = bool(args.get("include_members"))
    pool = [r for r in doc.get("resources", []) if isinstance(r, dict)]
    if not include_members:
        pool = [r for r in pool if r.get("type") in ("cluster", "instance")]
    units_total = len(inv_units(doc))
    name, engine, version = args.get("name", ""), args.get("engine", ""), args.get("version", "")
    tag, acct, region = args.get("tag", ""), args.get("account", ""), args.get("region", "")
    rtype = (args.get("type") or "").strip().lower()
    dp = args.get("deletion_protection", None)

    sel = pool
    what = []
    if acct:
        matched = [r for r in sel if account_matches(idx, r.get("account"), "", acct)]
        if not matched:
            lines.append("No account matches '%s'. Accounts in this file: %s." % (acct, known_accounts(idx)))
            return "\n".join(lines), {"sources": [h]}
        sel = matched
        what.append("account %s" % acct)
    if name:
        sel = [r for r in sel if contains(r.get("name"), name)]
        what.append("name contains '%s'" % name)
    if engine:
        sel = [r for r in sel if contains(r.get("engine"), engine)]
        what.append("engine contains '%s'" % engine)
    if version:
        sel = [r for r in sel if contains(r.get("version"), version)]
        what.append("version contains '%s'" % version)
    if region:
        sel = [r for r in sel if (r.get("region") or "").lower() == region.strip().lower()]
        what.append("region %s" % region)
    if rtype:
        sel = [r for r in sel if r.get("type") == rtype or TYPE_LABEL.get(r.get("type")) == rtype]
        what.append("type %s" % rtype)
    if tag:
        if "=" in tag:
            k, v = tag.split("=", 1)
            k, v = k.strip().lower(), v.strip().lower()
            sel = [r for r in sel if any((tk or "").lower() == k and (tv or "").lower() == v for tk, tv in tag_list(r))]
        else:
            k = tag.strip().lower()
            sel = [r for r in sel if any((tk or "").lower() == k for tk, tv in tag_list(r))]
        what.append("tag %s" % tag)
    if dp is not None and dp != "":
        want = parse_bool(dp)
        sel = [r for r in sel if (r.get("d") or {}).get("deletion_protection") is want]
        what.append("deletion protection %s" % ("on" if want else "off"))

    base = "clusters and standalone instances" if not include_members else "clusters, standalone instances, cluster members and global clusters"
    if dp is not None and dp != "" and not parse_bool(dp) and not (name or engine or version or region or tag or acct or rtype):
        lines.append("%d of %d servers (%s) %s deletion protection off." % (len(sel), units_total, base, "has" if len(sel) == 1 else "have"))
    else:
        lines.append("%d of %d servers (%s) match%s%s." % (len(sel), len(pool), base, "" if len(sel) != 1 else "es",
                                                          (" (" + ", ".join(what) + ")") if what else ""))
    if not include_members:
        lines.append("Cluster members are not listed separately; use describe_server on a cluster to see its members, "
                     "or include_members=true.")
    if sel:
        shown, more = limit_rows(sel, cfg["max_rows"])
        table = [[account_label(idx, r.get("account")), r.get("region"), r.get("name"),
                  TYPE_LABEL.get(r.get("type"), r.get("type")), "%s %s" % (r.get("engine", ""), r.get("version", "")),
                  r.get("status"), yesno((r.get("d") or {}).get("deletion_protection")), tag_text(r)] for r in shown]
        lines.append("")
        lines.append(md_table(["Account", "Region", "Server", "Type", "Engine", "Status", "Deletion protection", "Tags"],
                              table) + more)
    return "\n".join(lines), {"sources": [h]}


def inventory_parameter(doc, idx, parameter, args, cfg):
    requested = ((doc.get("meta") or {}).get("parameters") or {}).get("requested")
    regions = ((doc.get("source") or {}).get("regions")) or []
    have_params = any(isinstance(x, dict) and x.get("params") for x in regions)
    if not requested or not have_params:
        return ["Parameters were not collected in this file. Run rds-inventory-explorer with --with-parameters "
                "and --save-data to answer questions about parameter values such as %s." % parameter], {}
    want_value = args.get("parameter_value")
    server = args.get("name") or args.get("server") or ""
    acct = args.get("account", "")
    rows = []
    for r in doc.get("resources", []):
        if not isinstance(r, dict) or r.get("type") == "global":
            continue
        if server and not contains(r.get("name"), server):
            continue
        if acct and not account_matches(idx, r.get("account"), "", acct):
            continue
        if args.get("engine") and not contains(r.get("engine"), args.get("engine")):
            continue
        val = effective_parameter(doc, r, parameter)
        if val is None:
            continue
        if want_value not in (None, "") and str(val[0]).lower() != str(want_value).lower():
            continue
        rows.append((r, val))
    out = ["Parameter %s: %s." % (parameter, plural(len(rows), "resource") + " with a value"
                                  + (" equal to %s" % want_value if want_value not in (None, "") else ""))]
    out.append("Values are the effective value: set on the group (user or system), otherwise the engine default. "
               "For Aurora PostgreSQL and Multi-AZ DB clusters the cluster parameter group decides.")
    if rows:
        shown, more = limit_rows(rows, cfg["max_rows"])
        table = [[account_label(idx, r.get("account")), r.get("region"), r.get("name"),
                  TYPE_LABEL.get(r.get("type"), r.get("type")), r.get("engine"), v[0], v[1], v[2]] for r, v in shown]
        out.append("")
        out.append(md_table(["Account", "Region", "Resource", "Type", "Engine", parameter, "Set by", "Group"], table) + more)
    return out, {}


def _region_params(doc, account, region):
    for x in ((doc.get("source") or {}).get("regions")) or []:
        if isinstance(x, dict) and str(x.get("account")) == str(account) and x.get("region") == region:
            return x.get("params")
    return None


def _group(params, kind, name):
    for g in (params or {}).get("groups") or []:
        if g.get("kind") == kind and g.get("name") == name:
            return g
    return None


def _in_group(g, pname):
    """Return (value, source) if the group sets the parameter as user or system."""
    if not g:
        return None
    for src in ("user", "system"):
        for p in g.get(src) or []:
            if (p.get("Name") or "").lower() == pname.lower():
                return p.get("ParameterValue"), src
    return None


def _default(params, kind, family, pname):
    for d in (params or {}).get("defaults") or []:
        if d.get("kind") == kind and d.get("family") == family:
            for p in d.get("parameters") or []:
                if (p.get("Name") or "").lower() == pname.lower():
                    return p.get("ParameterValue")
    return None


def _group_family(params, kind, name):
    g = _group(params, kind, name)
    return g.get("family") if g else None


def effective_parameter(doc, r, pname):
    """(value, set_by, group) or None when the engine has no such parameter data."""
    d = r.get("d") or {}
    params = _region_params(doc, r.get("account"), r.get("region"))
    if not params:
        return None
    engine = r.get("engine") or ""
    if r.get("type") == "cluster":
        kind, gname = "cluster", d.get("param_group")
        g = _group(params, kind, gname)
        hit = _in_group(g, pname)
        if hit:
            return hit[0], hit[1], gname
        dv = _default(params, kind, g.get("family") if g else None, pname)
        return (dv, "engine default", gname) if dv is not None else None
    pgs = d.get("param_groups") or []
    iname = pgs[0].get("name") if pgs and isinstance(pgs[0], dict) else None
    ig = _group(params, "instance", iname)
    cluster_decides = engine.startswith("aurora-postgresql") or engine == "postgres" and r.get("type") == "member" \
        and ((d.get("cluster") or {}).get("name") is not None) and not engine.startswith("aurora")
    if r.get("type") == "member":
        cname = (d.get("cluster") or {}).get("name")
        cluster = next((c for c in doc.get("resources", []) if c.get("type") == "cluster" and c.get("name") == cname
                        and c.get("account") == r.get("account") and c.get("region") == r.get("region")), None)
        cgname = ((cluster or {}).get("d") or {}).get("param_group")
        cg = _group(params, "cluster", cgname)
        if engine.startswith("aurora-postgresql") or (cluster is not None and not engine.startswith("aurora")
                                                      and engine == "postgres"):
            hit = _in_group(cg, pname)
            if hit:
                return hit[0], hit[1], cgname
            dv = _default(params, "cluster", cg.get("family") if cg else None, pname)
            return (dv, "engine default", cgname) if dv is not None else None
        hit = _in_group(ig, pname)
        if hit:
            return hit[0], hit[1], iname
        hit = _in_group(cg, pname)
        if hit:
            return hit[0], "cluster group " + hit[1], cgname
        dv = _default(params, "instance", ig.get("family") if ig else None, pname)
        if dv is None:
            dv = _default(params, "cluster", cg.get("family") if cg else None, pname)
        return (dv, "engine default", iname) if dv is not None else None
    hit = _in_group(ig, pname)
    if hit:
        return hit[0], hit[1], iname
    dv = _default(params, "instance", ig.get("family") if ig else None, pname)
    return (dv, "engine default", iname) if dv is not None else None


def inventory_counts_by_engine(doc):
    res = [r for r in doc.get("resources", []) if isinstance(r, dict)]
    engines = {}
    for r in res:
        if r.get("type") in ("cluster", "instance"):
            e = engines.setdefault(r.get("engine"), {"cluster": 0, "instance": 0})
            e[r.get("type")] += 1
    return engines, [r for r in res if r.get("type") == "global"]


# ---------------------------------------------------------------- describe

def tool_describe_server(cfg, args):
    ident = (args.get("server") or args.get("identifier") or "").strip()
    if not ident:
        return "Give the server name in 'server'.", {"sources": []}
    lines, headers, found = [], [], False
    loaded = {}
    for kind in ("inventory", "backup", "patch"):
        try:
            loaded[kind] = find_source(cfg, kind)
        except SourceError as exc:
            loaded[kind] = exc

    # inventory
    inv = loaded["inventory"]
    # Exact name matches win. Only if no source has the exact name, fall back to "name contains".
    low = ident.lower()
    exact_any = False
    pools = {}
    for kind in ("inventory", "backup", "patch"):
        v = loaded[kind]
        if not isinstance(v, tuple):
            continue
        doc = v[1]
        key = "name" if kind == "inventory" else "identifier"
        lst = doc.get("resources" if kind == "inventory" else "rows", [])
        pools[kind] = [r for r in lst if isinstance(r, dict)]
        if any((r.get(key) or "").lower() == low for r in pools[kind]):
            exact_any = True

    def pick(kind, key):
        rows = pools.get(kind, [])
        hits = [r for r in rows if (r.get(key) or "").lower() == low]
        if not hits and not exact_any:
            hits = [r for r in rows if contains(r.get(key), ident)]
        return hits

    inv_hits = []
    if isinstance(inv, tuple):
        path, doc = inv
        h = source_header("inventory", path, doc)
        headers.append(h)
        idx = account_index("inventory", doc)
        inv_hits = pick("inventory", "name")
        if not inv_hits:
            lines.append("Inventory: %s is not in the inventory data." % ident)
        for n, r in enumerate(inv_hits[:cfg["max_rows"]]):
            found = True
            if n or lines:
                lines.append("")
            lines.extend(inventory_full_lines(doc, r, idx))
            lines.append("")
            lines.extend(inventory_parameter_lines(doc, r, (args.get("parameter") or "").strip()))
        if len(inv_hits) > cfg["max_rows"]:
            lines.append(limit_rows(inv_hits, cfg["max_rows"])[1].strip())
    else:
        lines.append("Inventory: %s" % inv)

    # backup
    bk = loaded["backup"]
    if isinstance(bk, tuple):
        path, doc = bk
        headers.append(source_header("backup", path, doc))
        idx = account_index("backup", doc)
        rows = [r for r in doc.get("rows", []) if isinstance(r, dict)]
        hits = pick("backup", "identifier")
        for r in hits[:cfg["max_rows"]]:
            found = True
            lines.append("")
            lines.append("Backup:")
            lines.extend(backup_full_lines(r, idx, cfg["max_rows"]))
        if not hits:
            lines.append("")
            lines.append("Backup: %s is not in the backup report." % ident)
    else:
        lines.append("Backup: %s" % bk)

    # patch
    pt = loaded["patch"]
    if isinstance(pt, tuple):
        path, doc = pt
        headers.append(source_header("patch", path, doc))
        idx = account_index("patch", doc)
        rows = [r for r in doc.get("rows", []) if isinstance(r, dict)]
        hits = pick("patch", "identifier")
        mb = (doc.get("meta") or {}).get("max_behind")
        for r in hits[:cfg["max_rows"]]:
            found = True
            lines.append("")
            lines.append("Patch:")
            lines.extend(patch_full_lines(r, idx, mb))
        if not hits:
            lines.append("Patch: %s is not in the patch report." % ident)
    else:
        lines.append("Patch: %s" % pt)

    if not found:
        lines.insert(0, "No server named '%s' was found in the configured files." % ident)
    top = [header_line(h) for h in headers]
    return "\n".join(top + [""] + lines), {"sources": headers}


# ---------------------------------------------------------------- counts

def tool_counts_by_account(cfg, args):
    acct = args.get("account", "")
    headers, lines = [], []
    data = {}
    for kind in ("backup", "patch", "inventory"):
        try:
            data[kind] = find_source(cfg, kind)
        except SourceError as exc:
            data[kind] = exc
    accounts = {}  # id -> label
    per = {"backup": {}, "patch": {}, "inventory": {}}
    indexes = {}
    for kind in ("backup", "patch", "inventory"):
        v = data[kind]
        if not isinstance(v, tuple):
            lines.append("%s: %s" % (SOURCES[kind]["label"], v))
            continue
        path, doc = v
        headers.append(source_header(kind, path, doc))
        idx = account_index(kind, doc)
        indexes[kind] = idx
        if kind == "inventory":
            rows = inv_units(doc)
            for r in rows:
                aid = str(r.get("account"))
                if not account_matches(idx, aid, "", acct):
                    continue
                c = per[kind].setdefault(aid, {"clusters": 0, "instances": 0})
                c["clusters" if r.get("type") == "cluster" else "instances"] += 1
                accounts.setdefault(aid, account_label(idx, aid))
        else:
            rows = [r for r in doc.get("rows", []) if isinstance(r, dict)]
            for r in rows:
                aid = str(r.get("account_id"))
                if not account_matches(idx, aid, r.get("account_name"), acct):
                    continue
                c = per[kind].setdefault(aid, {})
                s = r.get("status") if kind == "backup" else (r.get("compliance_status") or "UNKNOWN")
                c[s] = c.get(s, 0) + 1
                c["total"] = c.get("total", 0) + 1
                accounts.setdefault(aid, account_label(idx, aid, r.get("account_name")))
    if acct and not accounts:
        lines.append("No account matches '%s'." % acct)
    table = []
    for aid in sorted(accounts):
        b, p, i = per["backup"].get(aid), per["patch"].get(aid), per["inventory"].get(aid)
        row = [accounts[aid]]
        if isinstance(data["backup"], tuple):
            row += [b["total"], b.get("COMPLIANT", 0), b.get("NON-COMPLIANT", 0), b.get("NOT YET DUE", 0)] if b \
                else ["not in backup report", "", "", ""]
        if isinstance(data["patch"], tuple):
            row += [p["total"], p.get("COMPLIANT", 0), p.get("NON-COMPLIANT", 0), p.get("UNKNOWN", 0)] if p \
                else ["not in patch report", "", "", ""]
        if isinstance(data["inventory"], tuple):
            row += [i["clusters"] + i["instances"], i["clusters"], i["instances"]] if i else ["not in inventory data", "", ""]
        table.append(row)
    cols = ["Account"]
    if isinstance(data["backup"], tuple):
        cols += ["Backup: servers", "Backup compliant", "Backup non-compliant", "Backup not yet due"]
    if isinstance(data["patch"], tuple):
        cols += ["Patch: servers", "Patch compliant", "Patch non-compliant", "Patch unknown"]
    if isinstance(data["inventory"], tuple):
        cols += ["Inventory: servers", "Clusters", "Standalone instances"]
    top = ["Sources:"] + ["- " + header_line(h) for h in headers]
    body = list(lines)
    if table:
        body.append("")
        body.append(md_table(cols, table))
    if isinstance(data["inventory"], tuple) and args.get("group_by", "account") == "engine":
        doc = data["inventory"][1]
        engines, globals_ = inventory_counts_by_engine(doc)
        idx = account_index("inventory", doc)
        et = []
        for e in sorted(engines):
            et.append([e, engines[e]["cluster"], engines[e]["instance"]])
        if acct:
            et = []
            engines = {}
            for r in inv_units(doc):
                if account_matches(idx, r.get("account"), "", acct):
                    engines.setdefault(r.get("engine"), {"cluster": 0, "instance": 0})[r.get("type")] += 1
            for e in sorted(engines):
                et.append([e, engines[e]["cluster"], engines[e]["instance"]])
        body.append("")
        body.append("Inventory by engine:")
        body.append(md_table(["Engine", "Clusters", "Standalone instances"], et))
        gl = [g for g in globals_ if account_matches(idx, g.get("account"), "", acct)]
        body.append("")
        body.append("%s%s." % (plural(len(gl), "Aurora global cluster"),
                               (": " + ", ".join(g.get("name") for g in gl)) if gl else ""))
    return "\n".join(top + body), {"sources": headers}


# ---------------------------------------------------------------- full records (one server)

def _yn(v):
    if v is True:
        return "yes"
    if v is False:
        return "no"
    return "unknown"


def _or_none(v):
    if v is None or v == "" or v == []:
        return "none"
    if isinstance(v, list):
        return ", ".join(str(x) for x in v)
    return str(v)


def _when(v):
    """Local time of a {utc, local} value, else none."""
    s = local_of(v) if v else ""
    return s or "none"


def _val(v):
    """Plain text for any stored value."""
    if v is None or v == "" or v == [] or v == {}:
        return "none"
    if isinstance(v, bool):
        return _yn(v)
    if isinstance(v, dict):
        if "local" in v or "utc" in v:
            return _when(v)
        return ", ".join("%s %s" % (k.replace("_", " "), _val(x)) for k, x in v.items())
    if isinstance(v, list):
        return ", ".join(_val(x) for x in v)
    return str(v)


def _label(k):
    return k.replace("_", " ").capitalize()


def _is_secret_key(k):
    k = k.lower()
    return "password" in k and "managed" not in k


class _Seen:
    """Tracks which stored keys a formatter printed, so any other key is still shown."""

    def __init__(self, obj):
        self.obj = obj if isinstance(obj, dict) else {}
        self.keys = set()

    def get(self, k, default=None):
        self.keys.add(k)
        return self.obj.get(k, default)

    def has(self, k):
        self.keys.add(k)
        return k in self.obj

    def rest(self, skip=()):
        out = []
        for k, v in self.obj.items():
            if k in self.keys or k in skip or _is_secret_key(k):
                continue
            out.append("%s: %s" % (_label(k), _val(v)))
        return out


def _join(parts):
    return ". ".join(p for p in parts if p)


def _ca_text(ca):
    if not ca:
        return "none"
    if isinstance(ca, list):
        return "; ".join(_ca_text(c) for c in ca) if ca else "none"
    return "%s, valid till %s" % (ca.get("id"), _when(ca.get("valid_till")))


def _pending_text(p):
    when = []
    if p.get("opt_in"):
        when.append(str(p["opt_in"]).replace("-", " "))
    if p.get("auto_applied_after"):
        when.append(("" if p.get("opt_in") else "auto-applied after ") + _when(p["auto_applied_after"]))
    if p.get("forced_apply"):
        when.append("forced apply %s" % _when(p["forced_apply"]))
    return "%s: %s%s" % (p.get("action"), p.get("description") or "", (" (" + ", ".join(when) + ")") if when else "")


def _master_parts(m):
    if not isinstance(m, dict):
        return []
    parts = ["Master username: %s" % _or_none(m.get("username")),
             "Password managed by RDS: %s" % _yn(m.get("managed"))]
    if m.get("secret_arn") or m.get("secret_status") or m.get("secret_kms"):
        parts.append("Secrets Manager secret: %s (status %s)" % (_or_none(m.get("secret_arn")),
                                                                 _or_none(m.get("secret_status"))))
        if m.get("secret_kms"):
            parts.append("Secret KMS key: %s" % m["secret_kms"])
    return parts


def _member_line(m):
    parts = [m.get("name") or "?", m.get("role") or "?"]
    if m.get("promotion_tier") is not None:
        parts.append("tier %s" % m["promotion_tier"])
    parts += [m.get("class") or "?", m.get("az") or "?", m.get("status") or "?"]
    if m.get("param_group"):
        parts.append("parameter group %s" % m["param_group"])
    if "auto_minor" in m:
        parts.append("auto minor %s" % yesno(m.get("auto_minor")))
    if "pi" in m:
        parts.append("Performance Insights %s" % yesno(m.get("pi")))
    return "  ".join(str(p) for p in parts)


def inventory_full_lines(doc, r, idx):
    """All inventory metadata stored for one resource, with plain labels."""
    top = _Seen(r)
    d = _Seen(r.get("d") or {})
    t = r.get("type")
    out = []
    name = top.get("name")
    tl = top.get("type_label") or TYPE_LABEL.get(t, t)
    if t == "instance":
        tl = "standalone instance"
    head = "%s, %s, %s %s" % (name, tl, top.get("engine"), top.get("version"))
    if top.get("class") and t != "cluster" or (t == "cluster" and r.get("class")):
        head += ", %s" % r.get("class")
    out.append(head)
    acct = "Account: %s" % account_label(idx, top.get("account"))
    if top.get("profile"):
        acct += ", profile %s" % r.get("profile")
    acct += ", region %s" % (top.get("region") or "global")
    regions = top.get("regions")
    if isinstance(regions, list) and len(regions) > 1:
        acct += " (regions %s)" % ", ".join(regions)
    out.append(acct)
    st = ["Status: %s" % _or_none(top.get("status"))]
    if d.has("engine_mode"):
        st.append("Engine mode: %s" % _or_none(d.get("engine_mode")))
    if d.has("created"):
        st.append("Created: %s" % _when(d.get("created")))
    out.append(_join(st))
    out.append("ARN: %s" % _or_none(top.get("id")))
    if d.has("resource_id"):
        out.append("Resource ID: %s" % _or_none(d.get("resource_id")))
    out.append("")

    if t == "cluster":
        out.append("Writer endpoint: %s" % _or_none(d.get("writer_endpoint") or top.get("endpoint")))
        out.append("Reader endpoint: %s" % _or_none(d.get("reader_endpoint")))
        for e in d.get("custom_endpoints") or []:
            s = "Custom endpoint: %s (%s, %s), %s" % (e.get("name"), e.get("type"), e.get("status"), e.get("endpoint"))
            if e.get("static"):
                s += ", static members %s" % ", ".join(e["static"])
            if e.get("excluded"):
                s += ", excluded members %s" % ", ".join(e["excluded"])
            out.append(s)
        d.get("custom_endpoints")
        out.append("Port: %s" % _or_none(d.get("port")))
        out.append("")
        ms = d.get("members") or []
        out.append("Members (%d):" % len(ms))
        for m in ms:
            out.append(_member_line(m))
        out.append("Writer: %s" % _or_none(d.get("writer")))
        out.append("")
        out.append(_join(["Multi-AZ: %s" % _yn(d.get("multi_az")),
                          "Availability zones: %s" % _or_none(d.get("azs"))]))
        stor = ["Storage type: %s" % _or_none(d.get("storage_type"))]
        if d.get("allocated_gb") is not None:
            stor.append("Allocated: %s GB" % d.get("allocated_gb"))
        if d.get("iops") is not None:
            stor.append("IOPS: %s" % d.get("iops"))
        if d.get("storage_throughput") is not None:
            stor.append("Throughput: %s" % d.get("storage_throughput"))
        stor.append("Encrypted: %s" % _yn(d.get("storage_encrypted")))
        for k in ("allocated_gb", "iops", "storage_throughput"):
            d.get(k)
        out.append(_join(stor))
        out.append("KMS key: %s" % _or_none(d.get("kms_key")))
        out.append(_join(["Subnet group: %s" % _or_none(d.get("subnet_group")),
                          "Network: %s" % _or_none(d.get("network_type")),
                          "Security groups: %s" % _or_none(d.get("security_groups"))]))
        out.append("Cluster parameter group: %s" % _or_none(d.get("param_group")))
        out.append(_join(["Deletion protection: %s" % yesno(d.get("deletion_protection")),
                          "IAM database authentication: %s" % yesno(d.get("iam_auth"))]))
        out.append(_join(_master_parts(d.get("master"))))
        out.append("Database name: %s" % _or_none(d.get("database_name")))
        b = d.get("backup") or {}
        out.append(_join(["Backup retention: %s %s" % (_or_none(b.get("retention_days")), "day" if b.get("retention_days") == 1 else "days"),
                          "Backup window: %s" % _when(b.get("window"))]))
        out.append(_join(["Earliest restorable: %s" % _when(b.get("earliest_restorable")),
                          "Latest restorable: %s" % _when(b.get("latest_restorable"))]))
        ct = ["Copy tags to snapshot: %s" % _yn(b.get("copy_tags_to_snapshot"))]
        if b.get("backtrack_window") is not None:
            ct.append("Backtrack window: %s hours" % b["backtrack_window"])
        out.append(_join(ct))
        out.append("Maintenance window: %s" % _when(d.get("maintenance_window")))
        am = []
        if d.get("auto_minor_cluster") is not None:
            am.append("Auto minor upgrade on cluster: %s" % yesno(d.get("auto_minor_cluster")))
        amm = d.get("auto_minor_members")
        if isinstance(amm, dict):
            am.append("Auto minor upgrade on members: %s on, %s off" % (amm.get("on", 0), amm.get("off", 0)))
        d.get("auto_minor_cluster")
        d.get("auto_minor_members")
        if am:
            out.append(_join(am))
        if d.get("ca"):
            out.append("Certificate: %s" % _ca_text(d.get("ca")))
        else:
            d.get("ca")
        if d.has("member_cas"):
            out.append("Certificate on members: %s" % _ca_text(d.get("member_cas")))
        pi = []
        if d.get("pi_enabled") is not None:
            pi.append("Performance Insights: %s" % yesno(d.get("pi_enabled")))
        d.get("pi_enabled")
        pi.append("Performance Insights KMS: %s" % _or_none(d.get("pi_kms")))
        out.append(_join(pi))
        g = d.get("global")
        gs = "Global cluster: %s" % (g.get("name") if isinstance(g, dict) else "none")
        gl = [gs]
        if d.get("global_write_forwarding") is not None:
            gl.append("Global write forwarding: %s" % d.get("global_write_forwarding"))
        if d.get("local_write_forwarding") is not None:
            gl.append("Local write forwarding: %s" % _val(d.get("local_write_forwarding")))
        d.get("global_write_forwarding")
        d.get("local_write_forwarding")
        rr = d.get("read_replicas") or []
        gl.append("Read replicas: %s" % (", ".join(x.get("name", str(x)) if isinstance(x, dict) else str(x)
                                                  for x in rr) if rr else "none"))
        gl.append("Log exports: %s" % _or_none(d.get("logs_exports")))
        out.append(_join(gl))
        if d.get("replication_source"):
            out.append("Replication source: %s" % _val(d.get("replication_source")))
        else:
            d.get("replication_source")
        out.append("Engine lifecycle: %s" % _or_none(d.get("engine_lifecycle")))
    elif t in ("instance", "member"):
        if t == "member":
            c = d.get("cluster") or {}
            out.append("Member of cluster: %s (%s)" % (_or_none(c.get("name")), _or_none(c.get("role"))))
        out.append("Endpoint: %s" % _or_none(d.get("endpoint") or top.get("endpoint")))
        out.append("Port: %s" % _or_none(d.get("port")))
        out.append("")
        az = ["Availability zone: %s" % _or_none(d.get("az"))]
        if d.get("secondary_az"):
            az.append("Secondary zone: %s" % d.get("secondary_az"))
        d.get("secondary_az")
        az.append("Multi-AZ: %s" % _yn(d.get("multi_az")))
        if "public" in d.obj:
            az.append("Publicly accessible: %s" % _yn(d.get("public")))
        out.append(_join(az))
        s = d.get("storage") or {}
        stor = ["Storage type: %s" % _or_none(s.get("type")), "Allocated: %s GB" % _or_none(s.get("allocated_gb"))]
        if s.get("max_allocated_gb") is not None:
            stor.append("Max allocated (autoscaling): %s GB" % s["max_allocated_gb"])
        if s.get("iops") is not None:
            stor.append("IOPS: %s" % s["iops"])
        if s.get("throughput") is not None:
            stor.append("Throughput: %s" % s["throughput"])
        stor.append("Encrypted: %s" % _yn(d.get("storage_encrypted")))
        out.append(_join(stor))
        out.append("KMS key: %s" % _or_none(d.get("kms_key")))
        out.append(_join(["Subnet group: %s" % _or_none(d.get("subnet_group")), "VPC: %s" % _or_none(d.get("vpc")),
                          "Network: %s" % _or_none(d.get("network_type")),
                          "Security groups: %s" % _or_none(d.get("security_groups"))]))
        pgs = d.get("param_groups") or []
        out.append("Parameter group: %s" % (", ".join("%s (%s)" % (g.get("name"), g.get("status")) if isinstance(g, dict)
                                                     else str(g) for g in pgs) if pgs else "none"))
        out.append("Option groups: %s" % _or_none(d.get("option_groups")))
        out.append(_join(["Deletion protection: %s" % yesno(d.get("deletion_protection")),
                          "IAM database authentication: %s" % yesno(d.get("iam_auth"))]))
        out.append(_join(_master_parts(d.get("master"))))
        out.append("Database name: %s" % _or_none(d.get("database_name")))
        b = d.get("backup") or {}
        bl = ["Backup retention: %s %s" % (_or_none(b.get("retention_days")), "day" if b.get("retention_days") == 1 else "days"),
              "Backup window: %s" % _when(b.get("window"))]
        if b.get("latest_restorable"):
            bl.append("Latest restorable: %s" % _when(b.get("latest_restorable")))
        bl.append("Copy tags to snapshot: %s" % _yn(b.get("copy_tags_to_snapshot")))
        out.append(_join(bl))
        out.append("Maintenance window: %s" % _when(d.get("maintenance_window")))
        out.append("Auto minor upgrade: %s" % yesno(d.get("auto_minor")))
        out.append("Certificate: %s" % _ca_text(d.get("ca")))
        pi = d.get("pi") or {}
        pl = ["Performance Insights: %s" % yesno(pi.get("enabled"))]
        if pi.get("retention_days") is not None:
            pl.append("retention %s days" % pi["retention_days"])
        if pi.get("kms"):
            pl.append("KMS key %s" % pi["kms"])
        out.append(_join(pl))
        mi = d.get("monitoring_interval")
        out.append("Enhanced monitoring: %s" % ("off" if not mi else "every %s seconds" % mi))
        reps = d.get("replicas") or []
        rl = []
        if t == "instance" or d.get("source"):
            src = d.get("source")
            rl.append("Replication source: %s" % (("%s (%s)" % (src.get("name"), src.get("region")))
                                                  if isinstance(src, dict) else "none"))
        d.get("source")
        rl.append("Read replicas: %s" % (", ".join("%s (%s)" % (x.get("name"), x.get("region")) if isinstance(x, dict)
                                                   else str(x) for x in reps) if reps else "none"))
        g = d.get("global")
        rl.append("Global cluster: %s" % (g.get("name") if isinstance(g, dict) else "none"))
        if d.get("promotion_tier") is not None:
            rl.append("Promotion tier: %s" % d.get("promotion_tier"))
        d.get("promotion_tier")
        out.append(_join(rl))
        out.append(_join(["Log exports: %s" % _or_none(d.get("logs_exports")),
                          "License: %s" % _or_none(d.get("license"))]))
        out.append("Engine lifecycle: %s" % _or_none(d.get("engine_lifecycle")))
        if t == "instance":
            d.get("cluster")
    elif t == "global":
        out.append("Endpoint: %s" % _or_none(d.get("endpoint") or top.get("endpoint")))
        out.append(_join(["Primary region: %s" % _or_none(d.get("primary_region")),
                          "Secondary regions: %s" % _or_none(d.get("secondary_regions"))]))
        ms = d.get("members") or []
        out.append("Member clusters (%d):" % len(ms))
        for m in ms:
            parts = [m.get("name") or "?", m.get("role") or "?", m.get("region") or "?"]
            if m.get("account"):
                parts.append("account %s" % m["account"])
            parts.append("write forwarding %s" % _or_none(m.get("write_forwarding")))
            if m.get("sync"):
                parts.append("sync %s" % m["sync"])
            if m.get("readers"):
                parts.append("readers %s" % ", ".join(m["readers"]))
            out.append("  ".join(str(p) for p in parts))
        out.append(_join(["Write forwarding enabled on: %s" % _or_none(d.get("write_forwarding")),
                          "Failover: %s" % _val(d.get("failover"))]))
        out.append(_join(["Deletion protection: %s" % yesno(d.get("deletion_protection")),
                          "Storage encrypted: %s" % _yn(d.get("storage_encrypted"))]))
        out.append("Database name: %s" % _or_none(d.get("database_name")))
        out.append("Engine lifecycle: %s" % _or_none(d.get("engine_lifecycle")))

    pend = []
    for p in d.get("pending") or []:
        pend.append(_pending_text(p))
    for mp in d.get("member_pending") or []:
        for p in mp.get("pending") or []:
            pend.append("on member %s: %s" % (mp.get("name"), _pending_text(p)))
    d.get("pending")
    d.get("member_pending")
    if t != "global" or pend:
        out.append("")
        if pend:
            out.append("Pending:")
            out.extend(pend)
        else:
            out.append("Pending: none")
    out.append("")
    out.append("Tags: %s" % (tag_text(r) or "none"))
    top.get("tags")

    # anything stored that the lines above did not print
    extra = []
    for src, skip in ((d, ("members",)), (top, ("d", "raw", "csv", "search", "ins", "type", "endpoint",
                                                 "pending_count", "pending_total"))):
        for k, v in src.obj.items():
            if k in src.keys or k in skip or _is_secret_key(k):
                continue
            if _val(v) == "none":
                continue
            extra.append("%s: %s" % (_label(k), _val(v)))
    if extra:
        out.append("")
        out.append("Other stored details:")
        out.extend(extra)
    return out


def _group_params_text(g):
    if g is None:
        return "group not found in this file"
    if g.get("error"):
        return "could not be read: %s" % g["error"]
    items = ["%s=%s" % (p.get("Name"), p.get("ParameterValue")) for p in g.get("user") or []]
    items += ["%s=%s (system)" % (p.get("Name"), p.get("ParameterValue")) for p in g.get("system") or []]
    return ", ".join(items) if items else "no parameters set on the group (engine defaults)"


def inventory_parameter_lines(doc, r, wanted=""):
    requested = ((doc.get("meta") or {}).get("parameters") or {}).get("requested")
    regions = ((doc.get("source") or {}).get("regions")) or []
    if not requested or not any(isinstance(x, dict) and x.get("params") for x in regions):
        return ["Parameters: not collected in this file. Run rds-inventory-explorer with --with-parameters "
                "and --save-data to include them."]
    if r.get("type") == "global":
        return ["Parameters: not applicable to a global cluster; describe its member clusters."]
    params = _region_params(doc, r.get("account"), r.get("region"))
    d = r.get("d") or {}
    groups = []  # (label, kind, name)
    if r.get("type") == "cluster":
        if d.get("param_group"):
            groups.append(("cluster group", "cluster", d["param_group"]))
        seen = set()
        for m in d.get("members") or []:
            pg = m.get("param_group")
            if pg and pg not in seen:
                seen.add(pg)
                groups.append(("member group", "instance", pg))
    else:
        for g in d.get("param_groups") or []:
            groups.append(("instance group", "instance", g.get("name") if isinstance(g, dict) else g))
        if r.get("type") == "member":
            cname = (d.get("cluster") or {}).get("name")
            cluster = next((c for c in doc.get("resources", []) if isinstance(c, dict) and c.get("type") == "cluster"
                            and c.get("name") == cname and c.get("account") == r.get("account")
                            and c.get("region") == r.get("region")), None)
            cg = ((cluster or {}).get("d") or {}).get("param_group")
            if cg:
                groups.append(("cluster group", "cluster", cg))
    out = []
    for label, kind, gname in groups:
        out.append("Parameters, %s %s: %s" % (label, gname, _group_params_text(_group(params, kind, gname))))
    if not groups:
        out.append("Parameters: no parameter group recorded for this server.")
    if wanted:
        v = effective_parameter(doc, r, wanted)
        out.append("Parameter %s: %s" % (wanted, ("%s (%s, group %s)" % v) if v else "no value in this file"))
    return out


def _period_text(label, o, latest=None, latest_label=""):
    o = o or {}
    st = o.get("st") or "n/a"
    if o.get("have") is None and "have" in o or st in ("OFF", "N/A") and o.get("have") is None:
        s = "%s: %s" % (label, st)
    elif o.get("have") is None:
        s = "%s: %s" % (label, st)
    else:
        s = "%s: %s of %s, %s" % (label, o.get("have"), o.get("need"), st)
    if o.get("full_on"):
        s += ", full on %s" % o["full_on"]
    if latest:
        if latest.get("iso"):
            s += ". Latest %s %s, %s" % (latest_label, latest["iso"], latest.get("text") or latest.get("st"))
        elif latest.get("st"):
            s += ". Latest %s: %s" % (latest_label, latest.get("text") or latest.get("st"))
    return s


def backup_full_lines(r, idx, max_rows):
    top = _Seen(r)
    out = []
    out.append("%s, %s, %s %s, %s, %s" % (top.get("identifier"), top.get("type"), top.get("engine"),
                                         top.get("engine_version"),
                                         account_label(idx, top.get("account_id"), top.get("account_name")),
                                         top.get("region")))
    out.append("Status: %s" % _or_none(top.get("status")))
    if top.get("gaps"):
        out.append("Gaps: %s" % r["gaps"])
    if r.get("not_yet_due"):
        out.append("Not yet due: %s" % top.get("not_yet_due"))
    else:
        top.get("not_yet_due")
    if r.get("warnings"):
        out.append("Warnings: %s" % top.get("warnings"))
    else:
        top.get("warnings")
    if r.get("global_cluster"):
        out.append("Global cluster: %s (%s)" % (top.get("global_cluster"), top.get("global_role")))
    else:
        top.get("global_cluster")
        top.get("global_role")
    out.append(_period_text("Daily", top.get("daily")))
    out.append(_period_text("Weekly", top.get("weekly"), r.get("latest_weekly"), "weekly"))
    out.append(_period_text("Monthly", top.get("monthly"), r.get("latest_monthly"), "monthly"))
    top.get("latest_weekly")
    top.get("latest_monthly")
    out.append("Yearly: %s" % ((r.get("yearly") or {}).get("st") or "n/a"))
    top.get("yearly")
    s = _Seen(r.get("settings") or {})
    out.append(_join(["Retention: %s days" % _or_none(top.get("retention_days")),
                      "Backup window %s" % _or_none(s.get("backup_window")),
                      "Copy tags to snapshot: %s" % yesno(s.get("copy_tags"))]))
    la = top.get("last_automated_local") or r.get("last_automated_utc")
    top.get("last_automated_utc")
    out.append("Last automated backup: %s" % (la or "none"))
    out.append("Backups held: %s manual, %s automated, %s backup points" % (
        _or_none(top.get("manual")), _or_none(top.get("automated")), _or_none(top.get("backup_points"))))
    ret = []
    for k, lab in (("weekly_retention", "Weekly retention"), ("monthly_retention", "Monthly retention"),
                   ("yearly_retention", "Yearly retention")):
        if s.get(k):
            ret.append("%s %s" % (lab if not ret else lab[0].lower() + lab[1:], s.get(k)))
    if ret:
        out.append(", ".join(ret))
    out.append("Plans: %s" % _or_none(s.get("plans")))
    if s.get("schedules"):
        out.append("Schedules: %s" % s.get("schedules"))
    out.append("Retention mismatch: %s" % (top.get("retention_mismatch") or "none"))
    top.get("retention_mismatch_count")
    out.append("Excess: %s" % (top.get("excess") or "none"))
    top.get("excess_counts")
    if r.get("over_retention"):
        out.append("Over retention: %s" % top.get("over_retention"))
    else:
        top.get("over_retention")
    top.get("over_retention_count")
    pitr = r.get("pitr") or {}
    top.get("pitr")
    out.append("Point-in-time recovery: %s%s" % (yesno(pitr.get("on")),
                                                (", since %s" % pitr["since"]) if pitr.get("since") else ""))
    out.append("Created: %s, age %s days" % (_or_none(top.get("created")), _or_none(top.get("age_days"))))
    top.get("created_epoch")
    rps = r.get("recovery_points") or []
    top.get("recovery_points")
    top.get("settings")
    for k in list(s.obj):
        s.get(k)
    extra = top.rest()
    if extra:
        out.append(_join(extra))
    out.append("")
    out.append("Recovery points (%d):" % len(rps))
    shown, more = limit_rows(rps, max_rows)
    for p in shown:
        line = "%-16s %-8s %-5s %-12s %s" % (p.get("date") or "?", p.get("class") or "?",
                                            ("%sd" % p["ret"]) if p.get("ret") is not None else ("never" if "ret" in p else "?"),
                                            "counted" if p.get("counted") else "not counted", p.get("vault") or "")
        if p.get("status") and p.get("status") != "COMPLETED":
            line = line.rstrip() + "  (%s)" % p["status"]
        out.append(line.rstrip())
    if more:
        out.append(more.strip())
    return out


PATCH_TYPE_LABEL = {"aurora-cluster": "Aurora cluster", "multi-az-cluster": "Multi-AZ DB cluster",
                    "instance": "instance", "docdb-cluster": "DocumentDB cluster", "neptune-cluster": "Neptune cluster"}


def patch_full_lines(r, idx, max_behind=None):
    top = _Seen(r)
    out = []
    rt = top.get("resource_type")
    out.append("%s, %s, %s %s, %s, %s" % (top.get("identifier"), PATCH_TYPE_LABEL.get(rt, rt), top.get("engine"),
                                         top.get("current_version") or "",
                                         account_label(idx, top.get("account_id"), top.get("account_name")),
                                         top.get("region")))
    if top.get("profile"):
        out[-1] += ", profile %s" % r.get("profile")
    out.append("Status: %s" % (top.get("compliance_status") or "UNKNOWN"))
    vb = ["Current version: %s" % _or_none(top.get("current_version")),
          "Latest minor: %s" % _or_none(top.get("latest_minor_version")),
          "Versions behind: %s" % _or_none(top.get("versions_behind"))]
    if max_behind is not None:
        vb.append("Limit: %s" % max_behind)
    vb.append("Major version: %s" % _or_none(top.get("major_version")))
    out.append(_join(vb))
    out.append("Newer versions: %s" % _or_none(top.get("newer_versions")))
    out.append(_join(["Default auto upgrade target: %s" % _or_none(top.get("default_auto_upgrade_target")),
                      "Major upgrade targets: %s" % _or_none(top.get("major_upgrade_targets")),
                      "Excluded targets: %s" % _or_none(top.get("excluded_targets"))]))
    if r.get("version_warnings"):
        out.append("Version warnings: %s" % _val(top.get("version_warnings")))
    else:
        top.get("version_warnings")
    amu = top.get("auto_minor_upgrade")
    amu_txt = {"true": "on", "false": "off"}.get(str(amu).lower(), _or_none(amu))
    out.append("Auto minor upgrade: %s" % amu_txt)
    out.append(_join(["Standard support ends: %s" % _or_none(top.get("standard_support_end")),
                      "Extended support ends: %s" % _or_none(top.get("extended_support_end")),
                      "Support days left: %s" % _or_none(top.get("support_days_left"))]))
    out.append(_join(["Support flag: %s" % _or_none(top.get("support_flag")),
                      "Past standard support: %s" % _yn(top.get("past_standard_support")),
                      "Nearing end of support: %s" % _yn(top.get("nearing_end_of_support")),
                      "Deprecated version: %s" % _yn(top.get("deprecated_version"))]))
    if r.get("members") or r.get("member_count"):
        out.append("Members (%s): %s" % (_or_none(top.get("member_count")), _or_none(top.get("members"))))
    else:
        top.get("members")
        top.get("member_count")
    mw = []
    if r.get("maint_window_ist"):
        mw.append(top.get("maint_window_ist") + " IST")
    else:
        top.get("maint_window_ist")
    if r.get("maint_window_utc"):
        mw.append(top.get("maint_window_utc") + " UTC")
    else:
        top.get("maint_window_utc")
    out.append("Maintenance window: %s" % (" / ".join(mw) if mw else "none"))
    nm = top.get("next_maintenance")
    dum = top.get("days_until_maintenance")
    out.append("Next maintenance: %s%s" % (_or_none(nm), (" (%s days)" % dum) if dum is not None else ""))
    pc = top.get("pending_actions_count")
    det = top.get("pending_actions_detail") or []
    top.get("pending_actions")
    if det:
        out.append("Pending actions (%s):" % _or_none(pc if pc is not None else len(det)))
        for p in det:
            out.append("  " + (p.get("text") or _val(p)) if isinstance(p, dict) else "  " + str(p))
    else:
        out.append("Pending actions: %s" % (pc if pc else "none"))
    if r.get("global_pending_raw"):
        out.append("Global pending: %s" % _val(top.get("global_pending_raw")))
    else:
        top.get("global_pending_raw")
    if r.get("note"):
        out.append("Note: %s" % top.get("note"))
    else:
        top.get("note")
    if r.get("global_cluster"):
        out.append(_join(["Global cluster: %s" % top.get("global_cluster"), "Role: %s" % _or_none(top.get("global_role")),
                          "Global ARN: %s" % _or_none(top.get("global_arn"))]))
    else:
        top.get("global_cluster")
        top.get("global_role")
        top.get("global_arn")
    out.append("ARN: %s" % _or_none(top.get("arn")))
    tags = r.get("tags")
    top.get("tags")
    if isinstance(tags, dict):
        out.append("Tags: %s" % (", ".join("%s=%s" % kv for kv in tags.items()) or "none"))
    else:
        out.append("Tags: %s" % (tag_text(r) or "none"))
    extra = top.rest()
    if extra:
        out.append(_join(extra))
    return out


def single_server_hit(sel, server, key="identifier"):
    """The one row a server filter points at: an exact name match, or the only match. Else None."""
    if not server or not sel:
        return None
    low = server.strip().lower()
    exact = [r for r in sel if (r.get(key) or "").lower() == low]
    if len(exact) == 1:
        return exact[0]
    if not exact and len(sel) == 1:
        return sel[0]
    return None


# ---------------------------------------------------------------- MCP

READ_ONLY = {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False}

TOOLS = [
    {
        "name": "backup_status",
        "description": "Backup compliance from the saved rds-backup-compliance JSON report. Filter by account "
                       "(12-digit ID, account name or profile), status (COMPLIANT, NON-COMPLIANT, NOT YET DUE) "
                       "and server name (part of the name). When the server filter points at one server, its full "
                       "backup record is returned, including recovery points. Returns the report file and its generated time.",
        "inputSchema": {"type": "object", "properties": {
            "account": {"type": "string", "description": "Account ID, account name or profile, e.g. prod"},
            "status": {"type": "string", "description": "COMPLIANT, NON-COMPLIANT or NOT YET DUE"},
            "server": {"type": "string", "description": "Server name or part of it"}}},
        "annotations": dict(READ_ONLY, title="Backup compliance status"),
        "handler": tool_backup_status,
    },
    {
        "name": "patch_status",
        "description": "Patch (minor version) compliance from the saved rds-patch-compliance JSON report. Filter by "
                       "account (ID, name or profile), status (COMPLIANT, NON-COMPLIANT, UNKNOWN) and server name. "
                       "Always shows the totals for all accounts first. When the server filter points at one server, "
                       "its full patch record is returned.",
        "inputSchema": {"type": "object", "properties": {
            "account": {"type": "string", "description": "Account ID, account name or profile, e.g. prod"},
            "status": {"type": "string", "description": "COMPLIANT, NON-COMPLIANT or UNKNOWN"},
            "server": {"type": "string", "description": "Server name or part of it"}}},
        "annotations": dict(READ_ONLY, title="Patch compliance status"),
        "handler": tool_patch_status,
    },
    {
        "name": "inventory_search",
        "description": "List or search servers in the saved rds-inventory-explorer --save-data file by name, engine, "
                       "version, tag (Key=Value), deletion protection, account, region or type. Counts clusters and "
                       "standalone instances. Give 'parameter' (e.g. rds.force_ssl) to look up parameter values; "
                       "says so if parameters were not collected.",
        "inputSchema": {"type": "object", "properties": {
            "name": {"type": "string", "description": "Server name or part of it"},
            "engine": {"type": "string", "description": "Engine or part of it, e.g. postgres, aurora-mysql"},
            "version": {"type": "string", "description": "Engine version or part of it, e.g. 16."},
            "tag": {"type": "string", "description": "Tag as Key=Value, e.g. Owner=crm-team, or just a Key"},
            "deletion_protection": {"type": "boolean", "description": "true = on, false = off"},
            "account": {"type": "string", "description": "Account ID, alias or profile"},
            "region": {"type": "string", "description": "Region, e.g. us-east-1"},
            "type": {"type": "string", "description": "cluster, instance (standalone) or global"},
            "include_members": {"type": "boolean", "description": "Also list cluster members and global clusters"},
            "parameter": {"type": "string", "description": "Parameter name to look up, e.g. rds.force_ssl"},
            "parameter_value": {"type": "string", "description": "Only resources whose parameter equals this value"}}},
        "annotations": dict(READ_ONLY, title="Inventory list and search"),
        "handler": tool_inventory_search,
    },
    {
        "name": "describe_server",
        "description": "All metadata of one server: every inventory detail (endpoints, members, storage, encryption, "
                       "network, master username and Secrets Manager secret, pending actions, tags, and parameter "
                       "groups when parameters were collected), plus its full backup record and full patch record. "
                       "Give the server (cluster, instance, cluster member or global cluster) identifier.",
        "inputSchema": {"type": "object", "properties": {
            "server": {"type": "string", "description": "Server identifier, e.g. orders-aurora"},
            "parameter": {"type": "string", "description": "Optional parameter to include, e.g. rds.force_ssl"}},
            "required": ["server"]},
        "annotations": dict(READ_ONLY, title="Describe one server"),
        "handler": tool_describe_server,
    },
    {
        "name": "counts_by_account",
        "description": "Counts per account across the backup report, patch report and inventory data. "
                       "group_by='engine' also gives inventory counts by engine.",
        "inputSchema": {"type": "object", "properties": {
            "account": {"type": "string", "description": "Optional account ID, name/alias or profile"},
            "group_by": {"type": "string", "description": "account (default) or engine"}}},
        "annotations": dict(READ_ONLY, title="Counts by account"),
        "handler": tool_counts_by_account,
    },
]
TOOL_MAP = {t["name"]: t for t in TOOLS}


def log_call(cfg, name, args, ok):
    if not cfg.get("log_file"):
        return
    try:
        stamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with open(cfg["log_file"], "a", encoding="utf-8") as fh:
            fh.write("%s %s %s %s\n" % (stamp, name, json.dumps(args, sort_keys=True), "ok" if ok else "error"))
    except OSError:
        pass


def call_tool(cfg, name, args):
    tool = TOOL_MAP.get(name)
    if tool is None:
        return None
    args = args or {}
    try:
        text, meta = tool["handler"](cfg, args)
        ok = True
    except SourceError as exc:
        text, meta, ok = str(exc), {"sources": []}, False
    except ValueError as exc:
        text, meta, ok = "Bad argument: %s" % exc, {"sources": []}, False
    except Exception as exc:  # keep the server alive
        text, meta, ok = "Tool %s failed: %s: %s" % (name, type(exc).__name__, exc), {"sources": []}, False
    log_call(cfg, name, args, ok)
    result = {"content": [{"type": "text", "text": text}], "isError": not ok}
    if meta.get("sources"):
        result["structuredContent"] = {"sources": meta["sources"], "text": text}
    return result


def handle(cfg, msg):
    method = msg.get("method")
    mid = msg.get("id")
    is_notification = "id" not in msg
    if method == "initialize":
        want = (msg.get("params") or {}).get("protocolVersion")
        version = want if want in PROTOCOL_VERSIONS else DEFAULT_PROTOCOL
        return {"jsonrpc": "2.0", "id": mid, "result": {
            "protocolVersion": version,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
            "instructions": "Read-only RDS metadata from saved backup compliance, patch compliance and inventory "
                            "files. Every answer names the file and when the report was generated. No AWS calls, "
                            "no database access, no SQL."}}
    if is_notification:
        return None
    if method == "ping":
        return {"jsonrpc": "2.0", "id": mid, "result": {}}
    if method == "tools/list":
        tools = [{k: v for k, v in t.items() if k != "handler"} for t in TOOLS]
        return {"jsonrpc": "2.0", "id": mid, "result": {"tools": tools}}
    if method == "tools/call":
        params = msg.get("params") or {}
        res = call_tool(cfg, params.get("name"), params.get("arguments"))
        if res is None:
            return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32602, "message": "Unknown tool: %s" % params.get("name")}}
        return {"jsonrpc": "2.0", "id": mid, "result": res}
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": "Method not found: %s" % method}}


def serve(cfg, stdin=None, stdout=None):
    stdin = stdin or sys.stdin
    stdout = stdout or sys.stdout
    for raw in stdin:
        line = raw.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            stdout.write(json.dumps({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}) + "\n")
            stdout.flush()
            continue
        msgs = msg if isinstance(msg, list) else [msg]
        for m in msgs:
            if not isinstance(m, dict):
                continue
            resp = handle(cfg, m)
            if resp is not None:
                stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
                stdout.flush()


def find_conf(argv):
    if "--config" in argv:
        i = argv.index("--config")
        if i + 1 < len(argv):
            return argv[i + 1]
        return ""
    for a in argv:
        if a.startswith("--config="):
            return a.split("=", 1)[1]
    env = os.environ.get("RDS_INVENTORY_MCP_CONF")
    if env:
        return env
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), CONF_NAME)


def main(argv):
    if "--version" in argv:
        print("%s %s" % (SERVER_NAME, SERVER_VERSION))
        return 0
    if "--help" in argv or "-h" in argv:
        print("Usage: python rds_inventory_mcp.py [--config FILE]\n"
              "MCP server over stdio for Claude Desktop. Default config: %s next to this script,\n"
              "or the file named in RDS_INVENTORY_MCP_CONF." % CONF_NAME)
        return 0
    try:
        sys.stdout.reconfigure(encoding="utf-8", newline="\n")
        sys.stdin.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass
    try:
        cfg = load_config(find_conf(argv))
    except ConfigError as exc:
        sys.stderr.write("%s: %s\n" % (SERVER_NAME, exc))
        return 1
    serve(cfg)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
