#!/usr/bin/env python3
"""rds-compliance-mcp: a local MCP server (stdio) for Claude Desktop.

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

SERVER_NAME = "rds-compliance-mcp"
SERVER_VERSION = "0.1.0"
PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
DEFAULT_PROTOCOL = "2025-03-26"

CONF_NAME = "rds_compliance_mcp.conf"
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
    lines = [header_line(h)]
    mb = (doc.get("meta") or {}).get("max_behind")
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

def _members_text(d):
    ms = d.get("members") or []
    if not ms or not isinstance(ms, list) or not isinstance(ms[0], dict):
        return ""
    parts = []
    for m in ms:
        parts.append("%s (%s, %s)" % (m.get("name"), m.get("role"), m.get("class") or "?"))
    return "%s: %s" % (plural(len(ms), "member"), ", ".join(parts))


def _pending_lines(d):
    out = []
    for p in d.get("pending") or []:
        when = []
        if p.get("auto_applied_after"):
            when.append("auto-applied after %s" % local_of(p["auto_applied_after"]))
        if p.get("forced_apply"):
            when.append("forced apply %s" % local_of(p["forced_apply"]))
        out.append("%s: %s%s" % (p.get("action"), p.get("description") or "", (" (" + ", ".join(when) + ")") if when else ""))
    for mp in d.get("member_pending") or []:
        for p in mp.get("pending") or []:
            out.append("on member %s: %s: %s" % (mp.get("name"), p.get("action"), p.get("description") or ""))
    return out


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
            lines.append("- Inventory: %s is not in the inventory data." % ident)
        for r in inv_hits[:cfg["max_rows"]]:
            found = True
            d = r.get("d") or {}
            lines.append("Inventory: %s is a %s, %s %s, in %s, %s. Status: %s." % (
                r.get("name"), TYPE_LABEL.get(r.get("type"), r.get("type")), r.get("engine"), r.get("version"),
                account_label(idx, r.get("account")), r.get("region") or "(global)", r.get("status")))
            if r.get("type") == "member":
                lines.append("- Member of cluster %s (%s)." % ((d.get("cluster") or {}).get("name"),
                                                               (d.get("cluster") or {}).get("role")))
            mt = _members_text(d)
            if mt:
                lines.append("- " + mt + ".")
            if r.get("type") == "global":
                lines.append("- Primary region: %s. Members: %s." % (d.get("primary_region"), ", ".join(
                    "%s (%s, %s)" % (m.get("name"), m.get("region"), m.get("role")) for m in d.get("members") or [])))
            if "deletion_protection" in d:
                lines.append("- Deletion protection is %s, storage is %s%s." % (
                    yesno(d.get("deletion_protection")),
                    "encrypted" if d.get("storage_encrypted") else "not encrypted",
                    (", IAM database authentication is %s" % yesno(d.get("iam_auth"))) if "iam_auth" in d else ""))
            b = d.get("backup") or {}
            if b:
                lines.append("- Backups are kept for %s days, backup window %s." % (
                    b.get("retention_days"), local_of(b.get("window"))))
            mw = d.get("maintenance_window")
            if mw:
                lines.append("- Maintenance window %s." % local_of(mw))
            for p in _pending_lines(d):
                lines.append("- Pending: %s." % p)
            if tag_list(r):
                lines.append("- Tags: %s." % tag_text(r))
            eps = []
            if d.get("writer_endpoint"):
                eps.append("writer %s" % d["writer_endpoint"])
            if d.get("reader_endpoint"):
                eps.append("reader %s" % d["reader_endpoint"])
            if not eps and r.get("endpoint"):
                eps.append(r["endpoint"])
            for e in eps:
                lines.append("- Endpoint: %s" % e)
            requested = ((doc.get("meta") or {}).get("parameters") or {}).get("requested")
            if args.get("parameter"):
                if not requested:
                    lines.append("- Parameters were not collected in this file.")
                else:
                    v = effective_parameter(doc, r, args["parameter"])
                    lines.append("- Parameter %s: %s" % (args["parameter"], ("%s (%s, group %s)" % v) if v else "no value in this file"))
            elif not requested:
                lines.append("- Parameters were not collected in this file.")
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
            s = "- Backup: %s" % (r.get("status") or "").lower()
            if r.get("gaps"):
                s += ", because %s" % r["gaps"]
            if r.get("status") == "NOT YET DUE" and r.get("not_yet_due"):
                s += ", %s" % r["not_yet_due"]
            lines.append("%s. (%s, %s, %s %s)" % (s, account_label(idx, r.get("account_id"), r.get("account_name")),
                                                 r.get("region"), r.get("engine"), r.get("engine_version")))
            per = []
            for k in ("daily", "weekly", "monthly"):
                o = r.get(k) or {}
                if o.get("have") is None:
                    per.append("%s %s" % (k, o.get("st", "n/a")))
                else:
                    per.append("%s %s/%s %s" % (k, o.get("have"), o.get("need"), o.get("st", "")))
            lines.append("  - %s. Retention %s days. Last automated backup %s." % (
                "; ".join(per), r.get("retention_days"), r.get("last_automated_local") or "none"))
        if not hits:
            lines.append("- Backup: %s is not in the backup report." % ident)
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
            st = (r.get("compliance_status") or "UNKNOWN").lower()
            behind = r.get("versions_behind")
            s = "- Patch: %s. Current %s, latest minor %s" % (st, r.get("current_version") or "?",
                                                             r.get("latest_minor_version") or "?")
            if behind is not None:
                s += ", %s version(s) behind" % behind
            if mb is not None:
                s += ", limit %s" % mb
            if r.get("note"):
                s += ". Note: %s" % r["note"]
            lines.append("%s. (%s, %s, %s)" % (s, account_label(idx, r.get("account_id"), r.get("account_name")),
                                              r.get("region"), r.get("engine")))
        if not hits:
            lines.append("- Patch: %s is not in the patch report." % ident)
    else:
        lines.append("Patch: %s" % pt)

    if not found:
        lines.insert(0, "No server named '%s' was found in the configured files." % ident)
    top = ["Sources:"] + ["- " + header_line(h) for h in headers]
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


# ---------------------------------------------------------------- MCP

READ_ONLY = {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False}

TOOLS = [
    {
        "name": "backup_status",
        "description": "Backup compliance from the saved rds-backup-compliance JSON report. Filter by account "
                       "(12-digit ID, account name or profile), status (COMPLIANT, NON-COMPLIANT, NOT YET DUE) "
                       "and server name (part of the name). Returns the report file and its generated time.",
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
                       "Always shows the totals for all accounts first.",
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
        "description": "Details of one server, combined from the inventory data, the backup report and the patch "
                       "report. Give the server (cluster or instance) identifier.",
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
    env = os.environ.get("RDS_COMPLIANCE_MCP_CONF")
    if env:
        return env
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), CONF_NAME)


def main(argv):
    if "--version" in argv:
        print("%s %s" % (SERVER_NAME, SERVER_VERSION))
        return 0
    if "--help" in argv or "-h" in argv:
        print("Usage: python rds_compliance_mcp.py [--config FILE]\n"
              "MCP server over stdio for Claude Desktop. Default config: %s next to this script,\n"
              "or the file named in RDS_COMPLIANCE_MCP_CONF." % CONF_NAME)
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
