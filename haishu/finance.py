"""Read-only projection of acknowledged disputes, credits and reversals in USD.

The caller supplies the eligible charge lines and the shared fee-group limits.
All money is in integer cents. CSV input is never modified.
"""
import re
from collections import defaultdict
from datetime import date
from itertools import groupby

from .ingest import invalid_text


def _day(value):
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise ValueError("日期须为 YYYY-MM-DD")
    return date.fromisoformat(value).isoformat()


def financial_cents(value, negative=False):
    pattern = r"([0-9]{1,16})(?:\.([0-9]{1,2}))?"
    match = re.fullmatch(("-" if negative else "") + pattern, value)
    if not match:
        raise ValueError("金额须为正向认可额或负向贷项，最多两位小数")
    cents = int(match[1]) * 100 + int((match[2] or "").ljust(2, "0"))
    if cents == 0:
        raise ValueError("金额不能为零")
    return cents


def _issue(issues, row, code, detail, block=False):
    item = dict(file=row["_file"], row=row["_row"], code=code, detail=detail)
    if block:
        item["severity"] = "BLOCK"
    issues.append(item)


def _documents(tables, table, identity, as_of, issues):
    """Filter by knowledge date before deduplicating so future edits do not leak."""
    by_id = defaultdict(dict)
    for n, original in enumerate(tables.get(table, []), 2):
        row = {k: (v or "").strip() for k, v in original.items() if not k.startswith("_")}
        row.update(_file=table + ".csv", _row=original.get("_row", n))
        try:
            day = _day(row.get("on_date" if table == "receipts" else "recorded", ""))
            if day > as_of:
                continue
            if any(invalid_text(v) for k,v in row.items() if not k.startswith("_")):
                raise ValueError("财务单据含不可见控制符或缺少可见文本")
            if not row.get(identity):
                raise ValueError("缺少单据编号 " + identity)
            if table != "receipts" and _day(row.get("effective", "")) > day:
                raise ValueError("核实日期早于业务生效日期")
            if table != "reversals":
                if row.get("currency") != "USD":
                    _issue(issues, row, "CURRENCY", "财务单据只支持 USD", True)
                    continue
                credit = table == "credits"
                row["_cents"] = financial_cents(row.get("signed_amount" if credit else "accepted", ""), credit)
        except ValueError as exc:
            _issue(issues, row, "INVALID_FINANCE", str(exc), True)
            continue
        # Only deduplicate formatting variants of the same attestation.
        # Keep every source row intact. In particular, line, dates and proof
        # must still match even when the documents have equal amounts.
        amount_key = {"credits":"signed_amount", "receipts":"accepted"}.get(table)
        fingerprint = tuple(sorted((k, row["_cents"] if k == amount_key else v)
                                   for k,v in row.items() if not k.startswith("_")))
        by_id[row[identity]].setdefault(fingerprint, row)

    # One settlement cannot substantiate several credits in a statement.
    # Inspect all known revisions before picking candidates. A new proof on a
    # disputed credit must not make its old proof available to a second one.
    shared = set()
    if table == "credits":
        by_proof = defaultdict(set)
        for key, versions in by_id.items():
            for row in versions.values():
                if row.get("settlement"):
                    by_proof[row["settlement"]].add(key)
        for ids in by_proof.values():
            if len(ids) > 1:
                shared.update(ids)

    for key in sorted(by_id):
        versions = by_id[key]
        if key in shared:
            for row in versions.values():
                _issue(issues, row, "SHARED_PROOF", "结算依据对应多张贷项，须补充逐笔分配证据")
        elif len(versions) == 1:
            yield next(iter(versions.values()))
        else:
            for row in versions.values():
                _issue(issues, row, "REVISION_PENDING", f"{key} 存在多个版本，暂停自动处理")


def _acknowledgements(tables, as_of, limits, issues):
    invoice = {(r.get("account"), r.get("invoice"), r.get("line")): r
               for r in tables.get("invoice", [])}
    groups = defaultdict(list)
    for row in _documents(tables, "receipts", "receipt", as_of, issues):
        key = tuple(row.get(k, "") for k in ("account", "invoice", "line"))
        if not all(key) or key not in limits or limits[key][1] <= 0:
            _issue(issues, row, "UNMATCHED_RECEIPT", "回执未关联到可确认的正差收费行")
            continue
        if not row.get("basis"):
            _issue(issues, row, "MISSING_BASIS", "缺少仓库或其他认可依据")
            continue
        source = invoice.get(key, {})
        if source.get("bill_date", "") > row["on_date"]:
            _issue(issues, row, "EARLY_RECEIPT", "回执早于出账日")
            continue
        if source.get("amount"):
            try:
                if row["_cents"] > financial_cents(source["amount"]):
                    _issue(issues, row, "OVER_ACCEPTED", "认可金额超过该行原额")
                    continue
            except ValueError:
                _issue(issues, row, "UNMATCHED_RECEIPT", "原收费行金额无效或为零")
                continue
        group, cap = limits[key]
        groups[group].append((key, cap, row))

    result = {}
    for entries in groups.values():
        # No "first row wins": quarantine conflicting claims for the same fee.
        ambiguous = len({e[0] for e in entries}) != len(entries)
        excess = sum(e[2]["_cents"] for e in entries) > min(e[1] for e in entries)
        for key, _, row in entries:
            if ambiguous:
                _issue(issues, row, "AMBIGUOUS", "同原行有多笔认可，须核实对应关系")
            elif excess:
                _issue(issues, row, "OVER_ACCEPTED", "组内认可总额超过同一包裹费项的正差")
            else:
                result[key] = row
    return result


def _events(tables, as_of, acks, issues):
    credits = {}
    for row in _documents(tables, "credits", "credit", as_of, issues):
        key = tuple(row.get(k, "") for k in ("account", "ref_invoice", "ref_line"))
        if key not in acks or not row.get("settlement"):
            _issue(issues, row, "UNASSIGNED_CREDIT", f"{row['credit']} 缺关联或结算凭证，转待认领")
        elif row["recorded"] < acks[key]["on_date"]:
            _issue(issues, row, "UNASSIGNED_CREDIT", "核实日早于认可，须重新确认分配")
        else:
            row["_key"] = key
            credits[row["credit"]] = row

    undos = defaultdict(list)
    for row in _documents(tables, "reversals", "reversal", as_of, issues):
        original = credits.get(row.get("credit"))
        if not original or not row.get("proof"):
            _issue(issues, row, "INVALID_REVERSAL", "缺原贷项或冲回凭据")
        elif row["effective"] < original["effective"] or row["recorded"] < original["recorded"]:
            _issue(issues, row, "INVALID_REVERSAL", "冲回生效或核实日期早于原贷项")
        else:
            row["_key"] = original["_key"]
            undos[row["credit"]].append(row)

    # A reversal referencing an already applied credit releases its limit first.
    events = list(credits.values())
    for rows in undos.values():
        rows.sort(key=lambda r: (r["recorded"], r["reversal"]))
        events.append(rows[0])
        for extra in rows[1:]:
            _issue(issues, extra, "DUPLICATE_REVERSAL", "同一贷项只可全额冲回一次")
    return sorted(events, key=lambda r: (r["recorded"], r["_key"], r["credit"]))


def settle(tables, as_of, limits):
    """Return (balances, issues, totals) for a point-in-time view, with no I/O."""
    _day(as_of)
    issues = []
    acks = _acknowledgements(tables, as_of, limits, issues)
    events = _events(tables, as_of, acks, issues)
    applied = defaultdict(int)
    active = {}
    history = defaultdict(list)
    reopened = set()

    def reverse(row):
        key = row["_key"]
        original = active.pop(row["credit"], None)
        if not original:
            _issue(issues, row, "INVALID_REVERSAL", "贷项尚未分配，无法冲回")
            return
        if applied[key] == acks[key]["_cents"]:
            reopened.add(key)
        applied[key] -= original["_cents"]
        history[key].append("撤销:" + row["credit"] + "/" + row["reversal"])

    for (_, key), rows in groupby(events, key=lambda r: (r["recorded"], r["_key"])):
        incoming, same_day = [], []
        for row in rows:
            if row["_file"] == "credits.csv":
                incoming.append(row)
            elif row["credit"] in active:
                reverse(row)
            else:
                same_day.append(row)
        # A day has no reliable intra-day ordering. Do not select arbitrary winners.
        over = applied[key] + sum(r["_cents"] for r in incoming) > acks[key]["_cents"]
        for row in incoming:
            if over:
                _issue(issues, row, "OVER_CREDIT", "同日分配合计超过剩余额度，整组待复核")
                continue
            applied[key] += row["_cents"]
            active[row["credit"]] = row
            history[key].append(row["credit"])
        for row in same_day:
            reverse(row)

    balances = []
    for key, row in sorted(acks.items()):
        confirmed = row["_cents"]
        left = confirmed - applied[key]
        if not left:
            state = "结清"
        elif key in reopened:
            state = "重开"
        elif applied[key]:
            state = "部分抵扣"
        else:
            state = "待抵扣"
        if issues and state == "结清":
            state = "待复核"
        balances.append(dict(account=key[0], invoice=key[1], line=key[2],
                             receipt=row["receipt"], confirmed_cents=confirmed,
                             applied_cents=applied[key], outstanding_cents=left,
                             status=state, credits="|".join(history[key]), as_of=as_of))
    accepted = sum(r["confirmed_cents"] for r in balances)
    total = sum(r["applied_cents"] for r in balances)
    totals = dict(confirmed_cents=accepted if balances else None, applied_cents=total,
                  outstanding_cents=accepted - total if balances else None,
                  reversed=any(k in reopened and applied[k] < acks[k]["_cents"] for k in acks))
    return balances, issues, totals
