#!/usr/bin/env python3
"""Scope every query in Synology_Dashboard.json to one NAS.

Adds a `host` template variable and, to every metric selector, the job the
metric comes from (so metrics from other machines scraped by the same
Prometheus cannot leak in) plus `host=~"$host"`. Also applies the panel and
dashboard fixes listed in fix_dashboard(). Idempotent: running it twice
changes nothing. Edits only the lines it has to, so the JSON diff stays small.

Usage: python3 tools/scope_dashboard.py [Synology_Dashboard.json]
"""
import copy
import json
import re
import sys

PATH = sys.argv[1] if len(sys.argv) > 1 else "Synology_Dashboard.json"
HOST = 'host=~"$host"'

KEYWORDS = {
    "by", "without", "on", "ignoring", "group_left", "group_right", "bool",
    "and", "or", "unless", "offset", "inf", "nan",
    # aggregation operators, which may be followed by "by (...)" instead of "("
    "sum", "avg", "min", "max", "count", "group", "stddev", "stdvar", "topk",
    "bottomk", "quantile", "count_values", "limitk", "limit_ratio",
}
GROUPING = {"by", "without", "on", "ignoring", "group_left", "group_right"}


def job_for(metric):
    if metric.startswith("node_"):
        return "nodeexporter"
    if metric.startswith("container_"):
        return "cadvisor"
    if metric.startswith("speedtest_"):
        return "speedtest"
    if metric == "up":
        return None  # handled separately
    return "snmp"  # everything else on this dashboard is a Synology SNMP metric


def scope_matchers(metric, body):
    """Return the new matcher-list text for metric{body}."""
    parts = [p.strip() for p in split_matchers(body)]
    names = [re.match(r"\s*([A-Za-z_][A-Za-z0-9_]*)", p).group(1) for p in parts]
    job = job_for(metric)
    if metric == "up":
        if "job" not in names:
            parts.append('job=~"prometheus|nodeexporter|snmp|cadvisor|speedtest"')
    elif "job" not in names:
        parts.insert(0, f'job="{job}"')
    if "host" not in names:
        parts.append(HOST)
    return ", ".join(parts)


def split_matchers(body):
    out, cur, q = [], "", None
    for ch in body:
        if q:
            cur += ch
            if ch == q and not cur.endswith("\\" + q):
                q = None
        elif ch in "\"'`":
            q = ch
            cur += ch
        elif ch == ",":
            out.append(cur)
            cur = ""
        else:
            cur += ch
    if cur.strip():
        out.append(cur)
    return [p for p in out if p.strip()]


def rewrite(expr):
    out, i, n = [], 0, len(expr)
    while i < n:
        ch = expr[i]
        if ch in "\"'`":  # string literal
            j = i + 1
            while j < n and expr[j] != ch:
                j += 2 if expr[j] == "\\" else 1
            out.append(expr[i:j + 1])
            i = j + 1
        elif ch == "[":  # range / subquery duration
            j = expr.index("]", i)
            out.append(expr[i:j + 1])
            i = j + 1
        elif ch.isalpha() or ch == "_":
            m = re.match(r"[A-Za-z_][A-Za-z0-9_:]*", expr[i:])
            word = m.group(0)
            j = i + len(word)
            k = j
            while k < n and expr[k] in " \t\n":
                k += 1
            nxt = expr[k] if k < n else ""
            if word in GROUPING and nxt == "(":
                end = expr.index(")", k)
                out.append(expr[i:end + 1])
                i = end + 1
            elif word.lower() in KEYWORDS or nxt == "(":
                out.append(word)  # keyword or function / aggregation name
                i = j
            elif nxt == "{":
                end = expr.index("}", k)
                out.append(word + "{" + scope_matchers(word, expr[k + 1:end]) + "}")
                i = end + 1
            else:
                out.append(word + "{" + scope_matchers(word, "") + "}")
                i = j
        elif ch.isdigit():
            m = re.match(r"[0-9.eE]+", expr[i:])
            out.append(m.group(0))
            i += len(m.group(0))
        else:
            out.append(ch)
            i += 1
    return "".join(out)


# Speedtest stat panels: [1w:5m] subqueries over a gauge scraped hourly are a
# needlessly heavy and slightly wrong way to write [1w].
def fix_subquery(expr):
    return expr.replace("[1w:5m]", "[1w]")


OLD_SPEEDTEST_NOTE = ("Speedtest runs only on the main NAS, so this panel is not "
                      "filtered by the host variable: it shows the same internet "
                      "line whichever NAS is selected.")
SPEEDTEST_NOTE = ("Internet speed measured by the speedtest exporter on the selected "
                  "NAS. Empty if that NAS runs no speedtest exporter (see README). "
                  "With All, every line is shown together: averages are taken "
                  "across all lines, Best/Worst are the best/worst of any line.")

VOLUME_VAR = {
    "current": {"selected": False, "text": "Volume 1", "value": "Volume 1"},
    "datasource": {"type": "prometheus", "uid": "${datasource}"},
    "definition": 'label_values(raidTotalSize{job="snmp", host=~"$host"}, raidName)',
    "description": "Volume shown in the storage pie chart (storage pools are left out).",
    "hide": 0,
    "includeAll": False,
    "label": "Volume:",
    "multi": False,
    "name": "volume",
    "options": [],
    "query": {"qryType": 1, "query": 'label_values(raidTotalSize{job="snmp", host=~"$host"}, raidName)',
              "refId": "PrometheusVariableQueryEditor-VariableQuery"},
    "refresh": 1,
    "regex": "",
    "skipUrlSync": False,
    "sort": 1,
    "type": "query",
}

MONITORING_LINK = {
    "asDropdown": True,
    "icon": "external link",
    "includeVars": False,
    "keepTime": True,
    "tags": ["monitoring"],
    "targetBlank": False,
    "title": "Monitoring",
    "tooltip": "",
    "type": "dashboards",
    "url": "",
}


def fix_dashboard(dash):
    """Dashboard-level fixes and panel fixes that are not query scoping."""
    if "monitoring" not in dash["tags"]:
        dash["tags"].append("monitoring")
    # The old link pointed at a contributor's "Worker" dashboards.
    dash["links"] = [MONITORING_LINK]
    # Scrapes are every 15s, so refreshing faster than that only re-reads the same data.
    dash["refresh"] = "30s"
    dash["uid"] = "nas"  # readable URL: /d/nas
    dash["timepicker"]["refresh_intervals"] = ["15s", "30s", "1m", "5m", "15m", "30m", "1h"]
    names = [v["name"] for v in dash["templating"]["list"]]
    if "volume" not in names:
        dash["templating"]["list"].insert(names.index("host") + 1, VOLUME_VAR)
    for v in dash["templating"]["list"]:
        if v["name"] == "volume":  # offer volumes only, not "Storage Pool N"
            v["regex"] = "/^Volume/"
            v["description"] = VOLUME_VAR["description"]


# The speedtest target is scraped once an hour, but a plain selector only looks
# back 5 minutes, so "latest result" queries were empty for ~55 min of every hour.
# They now read the newest test within this window (survives two missed tests).
SPEEDTEST_WINDOW = "3h"


def newest_test(sel):
    """PromQL for the newest test's sample of `sel`, per host.

    Every test is a new series (new test_uuid label) with a single sample, so
    last_over_time() alone returns one series per test in the window. The
    subquery gives each series its sample timestamp; keep the series whose
    timestamp is the newest of its host.
    """
    ts = f"max_over_time(timestamp({sel})[{SPEEDTEST_WINDOW}:1m])"
    return (f"last_over_time({sel}[{SPEEDTEST_WINDOW}]) and on(host, test_uuid) "
            f"({ts} == on(host) group_left max by (host) ({ts}))")


def fix_speedtest_latest(p):
    """Rewrite the speedtest "latest result" queries (all but the [1w] stats)."""
    for t in p.get("targets", []):
        e = t.get("expr") or ""
        if "speedtest_" not in e or "[1w]" in e or "last_over_time" in e:
            continue
        m = re.fullmatch(r"(avg\()?(speedtest_\w+\{[^}]*\})(\))?", e)
        assert m and bool(m.group(1)) == bool(m.group(3)), e
        inner = newest_test(m.group(2))
        t["expr"] = f"avg({inner})" if m.group(1) else inner
        if p.get("type") == "table":
            t["instant"], t["range"] = True, False
    if p.get("type") == "timeseries":
        # Each point is now "the latest result at that moment": draw it as steps.
        p["fieldConfig"]["defaults"]["custom"]["lineInterpolation"] = "stepAfter"


# SYNOLOGY-DISK-MIB diskHealthStatus values.
DISK_HEALTH = {"1": ("Normal", "green"), "2": ("Warning", "dark-yellow"),
               "3": ("Critical", "dark-red"), "4": ("Failing", "dark-red")}


def add_disk_wear(p):
    """Drives table: Health (diskHealthStatus) and Life (diskRemainLife) columns."""
    refs = {t["refId"] for t in p["targets"]}
    template = p["targets"][0]
    for ref, metric in (("E", "diskHealthStatus"), ("F", "diskRemainLife")):
        if ref not in refs:
            t = copy.deepcopy(template)
            t["refId"], t["expr"] = ref, metric + '{job="snmp", host=~"$host"}'
            p["targets"].append(t)
    tr = {t["id"]: t for t in p["transformations"]}
    names = tr["filterFieldsByName"]["options"]["include"]["names"]
    for n in ("Value #E", "Value #F"):
        if n not in names:
            names.append(n)
    org = tr["organize"]["options"]
    org["indexByName"].update({"Value #E": 5, "Value #F": 6})
    org["renameByName"].update({"Value #E": "Health", "Value #F": "Life"})
    overrides = p["fieldConfig"]["overrides"]
    overrides[:] = [o for o in overrides if o["matcher"]["options"] not in ("Health", "Life")]
    overrides.append({"matcher": {"id": "byName", "options": "Health"}, "properties": [
        {"id": "mappings", "value": [{"type": "value", "options": {
            k: {"text": text, "color": color, "index": i}
            for i, (k, (text, color)) in enumerate(DISK_HEALTH.items())}}]},
        {"id": "custom.cellOptions", "value": {"type": "color-text"}},
        {"id": "custom.align", "value": "left"},
        {"id": "custom.width", "value": 80},
    ]})
    overrides.append({"matcher": {"id": "byName", "options": "Life"}, "properties": [
        # Estimated remaining life in percent; disks that do not report it (most HDDs) send -1.
        {"id": "unit", "value": "percent"},
        {"id": "mappings", "value": [{"type": "range", "options": {
            "from": None, "to": -0.5, "result": {"text": "n/a", "color": "text", "index": 0}}}]},
        {"id": "thresholds", "value": {"mode": "absolute", "steps": [
            {"color": "dark-red", "value": None}, {"color": "dark-yellow", "value": 10},
            {"color": "green", "value": 30}]}},
        {"id": "custom.cellOptions", "value": {"type": "color-text"}},
        {"id": "custom.align", "value": "left"},
        {"id": "custom.width", "value": 60},
    ]})
    p["description"] = ("Health: the disk health status DSM reports. Life: DSM's estimate of "
                        "the remaining life in percent (n/a when the disk does not report it, "
                        "which is usual for hard drives).")


def fix_panel(p):
    if p.get("title") == "Drives" and p.get("type") == "table":
        add_disk_wear(p)
    if p.get("type") == "piechart" and p.get("title") in ("Volume 1 Storage", "$volume Storage"):
        p["title"] = "$volume Storage"
        p["description"] = "Current free and used space on the volume picked in the Volume drop-down."
        for t in p.get("targets", []):
            t["expr"] = t["expr"].replace('raidName="Volume 1"', 'raidName="$volume"')
    if p.get("title") == "Exporter Status":
        # Drop a contributor's filter (.*Work|.*Lyxon|.*prom) that also hid the prometheus job.
        p["transformations"] = [t for t in p.get("transformations", []) if t["id"] != "filterByValue"]
    if p.get("title") == "Test Results":
        # Gauge cells scale to the data (no fixed max), so they suit any line speed.
        for o in p["fieldConfig"]["overrides"]:
            o["properties"] = [x for x in o["properties"] if not (x["id"] == "max" and
                               o["matcher"]["options"] in ("Download", "Upload", "Latency"))]

HOST_VAR = {
    "allValue": ".*",
    "current": {"selected": False, "text": "primary", "value": "primary"},
    "datasource": {"type": "prometheus", "uid": "${datasource}"},
    "definition": 'label_values(up{job="snmp"}, host)',
    "description": "Which NAS to show. Set by the host label on your Prometheus targets. "
                   "If your targets have no host label, only All is offered and it matches everything.",
    "hide": 0,
    "includeAll": True,
    "label": "NAS:",
    "multi": False,
    "name": "host",
    "options": [],
    "query": {"qryType": 1, "query": 'label_values(up{job="snmp"}, host)', "refId": "PrometheusVariableQueryEditor-VariableQuery"},
    "refresh": 1,
    "regex": "",
    "skipUrlSync": False,
    "sort": 1,
    "type": "query",
}


def main():
    text = open(PATH, encoding="utf-8").read()
    dash = json.loads(text)
    changes = []  # (old_json_line_value, new_json_line_value)

    def walk(panels):
        for p in panels:
            speed = any("speedtest_" in (t.get("expr") or "") for t in p.get("targets", []))
            for t in p.get("targets", []):
                old = t.get("expr")
                if not old:
                    continue
                new = rewrite(fix_subquery(old))
                if new != old:
                    changes.append((old, new))
                    t["expr"] = new
                if speed and "[1w]" in new and p.get("type") == "stat":
                    t["instant"], t["range"] = True, False
            if speed:
                fix_speedtest_latest(p)
                desc = (p.get("description") or "").replace(OLD_SPEEDTEST_NOTE, "").strip()
                if SPEEDTEST_NOTE not in desc:
                    desc = (desc + " " + SPEEDTEST_NOTE).strip()
                p["description"] = desc
            fix_panel(p)
            if p.get("title") == "Test Results":
                for o in p["fieldConfig"]["overrides"]:
                    for prop in o["properties"]:
                        if prop["id"] == "unit" and prop["value"] == "lengthmi":
                            prop["value"] = "lengthkm"  # speedtest distance is in km
            walk(p.get("panels", []))

    walk(dash["panels"])
    names = [v["name"] for v in dash["templating"]["list"]]
    if "host" not in names:
        dash["templating"]["list"].insert(names.index("datasource") + 1, HOST_VAR)
    fix_dashboard(dash)

    out = json.dumps(dash, indent=2, ensure_ascii=False)
    open(PATH, "w", encoding="utf-8").write(out)
    for old, new in changes:
        print(f"- {old!r}\n+ {new!r}")
    print(f"{len(changes)} expressions changed", file=sys.stderr)


if __name__ == "__main__":
    main()
