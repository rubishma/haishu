"""HTTP acceptance against an isolated local Haishu test database.

python -X utf8 -B qa/http_accept.py http://127.0.0.1:PORT CREDENTIALS.json
Use --self-review after the main test to upload the second, independent statement.
After restarting the service, repeat with --verify-only to check persistence.
The credentials file is a local JSON object mapping synthetic users to passwords.
Only loopback HTTP is allowed. Redirects and environment proxies are never used.
"""
import argparse
import concurrent.futures
import http.client
import http.cookies
import json
import re
import sys
import threading
import uuid
from pathlib import Path
from urllib.parse import quote


class Failure(Exception):
    pass


def check(condition, label):
    if not condition:
        raise Failure(label)


def passed(label):
    print("PASS", label, flush=True)


def multipart(fields, files=None):
    boundary = "HaishuTest" + uuid.uuid4().hex
    content = "".join(
        f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'
        for key, value in fields.items()
    )
    for name, csv_text in (files or {}).items():
        content += (f'--{boundary}\r\nContent-Disposition: form-data; name="files"; filename="{name}"\r\n'
                    f'Content-Type: text/csv\r\n\r\n{csv_text}\r\n')
    return (content + "--" + boundary + "--\r\n").encode(), "multipart/form-data; boundary=" + boundary


class Client:
    def __init__(self, port):
        self.port = port
        self.cookies = {}
        self.csrf = ""

    def request(self, path, body=None, *, allowed=None, key=None, form=False, omit_csrf=False,
                raw=False, gate=None, files=None):
        method = "GET" if body is None else "POST"
        headers = {"Origin": f"http://127.0.0.1:{self.port}"}
        if self.cookies:
            headers["Cookie"] = "; ".join(f"{k}={v}" for k, v in self.cookies.items())
        payload = None
        if method == "POST":
            if self.csrf and not omit_csrf:
                headers["X-CSRF"] = self.csrf
            headers["Idempotency-Key"] = key or str(uuid.uuid4())
            if form:
                payload, headers["Content-Type"] = multipart(body, files)
            else:
                payload = json.dumps(body).encode()
                headers["Content-Type"] = "application/json"
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=25)
        try:
            if gate is not None:
                conn.connect()
                gate.wait(timeout=12)
            conn.request(method, path, body=payload, headers=headers)
            response = conn.getresponse()
            status = response.status
            for name, text in response.getheaders():
                if name.lower() == "set-cookie":
                    cookie = http.cookies.SimpleCookie(text)
                    self.cookies.update({k: v.coded_value for k, v in cookie.items()})
            content = response.read()
        finally:
            conn.close()
        expected = status in allowed if allowed is not None else 200 <= status < 300
        check(expected, f"{method} {path} unexpected HTTP {status}")
        if raw or status >= 400 or not content:
            return status, content
        return status, json.loads(content)

    def get(self, path):
        return self.request(path)[1]

    def post(self, path, body, **kwargs):
        return self.request(path, body, **kwargs)[1]

    def login(self, username, password):
        result = self.post("/api/login", {"name": username, "password": password})
        self.csrf = result["csrf"]
        check(bool(self.csrf and self.cookies), "login did not issue CSRF/session")
        check(self.get("/api/me")["user"]["name"] == username, "session user mismatch")
        return self


def path_id(value):
    return quote(str(value), safe="")


def check_balance(detail, applied, remaining, status):
    ticket = detail["ticket"]
    amounts = (ticket["confirmed_cents"], ticket["applied_cents"], ticket["outstanding_cents"])
    check(all(type(n) is int for n in amounts), "expected integer cents")
    check(amounts == (600, applied, remaining), f"expected approved/applied/open 600/{applied}/{remaining}")
    check(ticket["status"] == status, f"expected {status} state")
    active = [r for r in detail["allocations"] if not r["reversed"]]
    check(sum(r["amount_cents"] for r in active) == applied, "allocation sum disagrees with ticket")
    check(len(active) == len({r["credit"] for r in active}), "duplicate live credit")


def target(desk):
    found = [r for r in desk["tickets"] if r["parcel"] == "P02" and r["fee"] == "BASE"
             and r["invoice"] == "INV11" and r["code"] == "EXCESS"]
    check(len(found) == 1, "expected exactly one INV11 P02 BASE excess ticket")
    check(found[0]["cap_cents"] == 600, "expected 600 cent group limit")
    return "/api/tickets/" + path_id(found[0]["id"])


def verify_open(detail):
    check_balance(detail, 400, 200, "partial")
    check(len(detail["allocations"]) == 2, "expected two allocations including the reversed one")
    reversed_rows = [r for r in detail["allocations"] if r["reversed"]]
    check(len(reversed_rows) == 1 and reversed_rows[0]["credit"] == "DEC-08",
          "expected one preserved reversal of DEC-08")
    actors = {r["actor"] for r in detail["events"]}
    check({"clerk", "manager"} <= actors and actors.intersection(("finance1", "finance2")),
          "missing operator, reviewer or finance audit trail")


def self_review(supervisor):
    """Separate synthetic statement, never reused for the primary concurrency test."""
    files = {
        "orders.csv": "shop,order_id,item,sku,qty,cancelled,due_at\n"
                      "S1,QA-SELF,QA-L,QA-SKU,1,0,2026-11-18T18:00:00-08:00\n",
        "parcels.csv": "warehouse,parcel,carrier,track,shipped_at,remote,proof,service\n"
                       "W1,QA-P,C1,QA-T,2026-11-18T12:00:00-08:00,0,QN,STD\n",
        "items.csv": "shop,order_id,item,warehouse,parcel,units,kind\n"
                     "S1,QA-SELF,QA-L,W1,QA-P,1,SALE\n",
        "rates.csv": "carrier,service,version,start,stop,currency,base,remote,clause\n"
                     "C1,STD,QV,2026-11-01,2026-12-01,USD,6.00,2.00,QC\n",
        "invoice.csv": "account,invoice,line,parcel,track,fee,amount,currency,bill_date\n"
                       "AC1,QA12,Q1,QA-P,QA-T,BASE,8.00,USD,2026-11-25\n",
        "controls.csv": "account,invoice,rows,sum,currency,coverage,issued\n"
                        "AC1,QA12,1,8.00,USD,COMPLETE,2026-11-25\n",
        "credits.csv": "credit,account,ref_invoice,ref_line,signed_amount,currency,effective,recorded,settlement\n"
                       "QA-C,AC1,QA12,Q1,-2.00,USD,2026-12-05,2026-12-06,QA-SET\n",
        "receipts.csv": "receipt,account,invoice,line,currency,accepted,on_date,basis\n"
                        "QA-R,AC1,QA12,Q1,USD,2.00,2026-11-28,QA-PROOF\n",
    }
    batch = supervisor.post("/api/preview", {"as_of": "2026-12-18", "sample": "false"},
                            files=files, form=True)
    check(not batch["blocked"] and batch["invoice"] == "QA12" and
          batch["summary"]["delta_cents"] == 200, "QA12 upload incorrect")
    supervisor.post("/api/batches/"+path_id(batch["id"])+"/publish", {})
    found = [t for t in supervisor.get("/api/desk")["tickets"] if t["invoice"] == "QA12"]
    check(len(found) == 1 and found[0]["cap_cents"] == 200, "QA12 ticket absent")
    route = "/api/tickets/"+path_id(found[0]["id"])
    supervisor.post(route+"/claim", {"version": found[0]["version"]})
    supervisor.post(route+"/submit", {"version": supervisor.get(route)["ticket"]["version"],
                                     "note": "QA: self-review control"})
    pending = supervisor.get(route)
    check(pending["ticket"]["status"] == "submitted", "expected submitted QA12 ticket")
    check(any(r["receipt"] == "QA-R" for r in pending["receipts"]), "QA12 no valid receipt")
    supervisor.request(route+"/approve", {"receipt": "QA-R", "version": pending["ticket"]["version"]},
                       allowed=(403, 409))
    after = supervisor.get(route)
    check(after["ticket"]["status"] == "submitted" and
          after["ticket"]["version"] == pending["ticket"]["version"], "self approval modified QA12")
    passed("eight synthetic multipart CSV files; USD 2.00 excess; supervisor own submission not approved")


def run(port, passwords, verify_only, review):
    def login(name):
        return Client(port).login(name, passwords[name])

    if review:
        self_review(login("manager"))
        return
    anonymous = Client(port)
    anonymous.request("/api/desk", allowed=(401, 403))
    clerk = login("clerk")
    desk = clerk.get("/api/desk")
    if verify_only:
        verify_open(clerk.get(target(desk)))
        passed("restart: original invoice, 2 retained allocations, 1 reversal, 200 cents open, audit actors")
        return
    check(not desk["batches"] and not desk["tickets"], "fresh isolated acceptance database required")
    supervisor, f1, f2, reader, other = map(login, ("manager", "finance1", "finance2", "auditor", "other"))
    check(f1.cookies != f2.cookies, "finance sessions not independent")
    passed("anonymous denied; six isolated demo logins")
    sample = {"sample": "true", "as_of": "2026-12-18"}
    preview = clerk.post("/api/preview", sample, form=True)
    batch = "/api/batches/" + path_id(preview["id"])
    check(not preview["blocked"] and preview["summary"]["raw_cents"] == 2000
          and preview["summary"]["due_cents"] == 1400, "incorrect sample preview")
    clerk.post(batch+"/publish", {})
    route = target(clerk.get("/api/desk"))
    state = clerk.get(route)
    check(state["ticket"]["status"] == "open" and state["ticket"]["applied_cents"] == 0,
          "publication auto-applied imported credits")
    source = batch + "/files/invoice.csv"
    content = clerk.request(source, raw=True)[1]
    check(b"NOV-04" in content and b"NOV-02" in content, "missing original source lines")
    passed("sample USD 20.00 vs 14.00; raw CSV retrieved; no implicit application")

    version = state["ticket"]["version"]
    claim = {"version": version}
    reader.request(route+"/claim", claim, allowed=(401, 403))
    clerk.request(route+"/claim", claim, omit_csrf=True, allowed=(400, 401, 403, 422))
    for resource in (route, batch, source):
        other.request(resource, allowed=(403, 404))
    other.request(route+"/claim", claim, allowed=(403, 404))
    check(not other.get("/api/desk")["tickets"], "cross-tenant desk exposed a ticket")
    check(clerk.get(route)["ticket"]["version"] == version, "rejected action changed version")
    passed("read-only, missing CSRF and other tenant denied incl. original CSV")

    claim_key = str(uuid.uuid4())
    clerk.post(route+"/claim", claim, key=claim_key)
    initial = clerk.get(route)
    check(initial["ticket"]["status"] == "claimed" and initial["ticket"]["owner"] == "clerk",
          "claim not recorded")
    clerk.post(route+"/claim", claim, key=claim_key)
    clerk.request(route+"/claim", {"version": version+1}, key=claim_key, allowed=(400, 409, 422))
    after = clerk.get(route)
    check(initial["ticket"]["version"] == after["ticket"]["version"] and
          len(initial["events"]) == len(after["events"]), "claim replay caused extra event")
    passed("identical request replay caused no version/event change; changed payload rejected")

    def action(actor, op, **fields):
        current = actor.get(route)["ticket"]
        actor.post(route+"/"+op, {"version": current["version"], **fields})
        return actor.get(route)

    note = "QA: match invoice lines to package P02"
    noted = action(clerk, "note", note=note)
    check(any(note in event["detail"] for event in noted["events"]), "follow-up note absent")
    submitted = action(clerk, "submit", note="QA: submit NOV-04 for review")
    check(submitted["ticket"]["status"] == "submitted", "submit failed")
    clerk.request(route+"/approve", {"version": submitted["ticket"]["version"], "receipt": "ACK6"},
                  allowed=(403, 409))
    approved = action(supervisor, "approve", receipt="ACK6")
    check_balance(approved, 0, 600, "approved")
    check({"DEC-07","DEC-08"} <= {r["credit"] for r in f1.get(route)["credits"]},
          "both eligible credits expected")
    passed("claim, note, submit, forbidden clerk approval, supervisor approval (600 cents)")
    partial = action(f1, "apply", credit="DEC-07")
    check_balance(partial, 400, 200, "partial")
    check(len(partial["allocations"]) == 1, "first credit applied more than once")
    request = {"version": partial["ticket"]["version"], "credit": "DEC-08"}
    gate = threading.Barrier(2)
    keys = [str(uuid.uuid4()), str(uuid.uuid4())]
    actors = [f1, f2]

    def compete(i):
        return actors[i].request(route+"/apply", request, allowed=(200, 201, 204, 409),
                                 key=keys[i], gate=gate)[0]

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(compete, (0, 1)))
    check(statuses.count(409) == 1 and sum(n//100 == 2 for n in statuses) == 1,
          f"expected one success and one conflict, got {statuses}")
    winner = 1-statuses.index(409)
    closed = f1.get(route)
    check_balance(closed, 600, 0, "closed")
    check(len(closed["allocations"]) == 2, "unexpected concurrent allocation count")
    actors[winner].post(route+"/apply", request, key=keys[winner])
    repeated = f2.get(route)
    check_balance(repeated, 600, 0, "closed")
    check(len(repeated["allocations"]) == 2 and len(repeated["events"]) == len(closed["events"])
          and repeated["ticket"]["version"] == closed["ticket"]["version"],
          "financial retry mutated the ledger")
    passed(f"A08 two HTTP connections, same version, distinct keys, HTTP {sorted(statuses)}, "
           "applied 600, open 0, 2 entries, replay unchanged")

    last = next(r for r in closed["allocations"] if r["credit"] == "DEC-08")
    reverse_note = "QA: cancel SET2 after settlement correction"
    reopened = action(f2, "reverse", allocation_id=last["id"], note=reverse_note)
    verify_open(reopened)
    check(len(reopened["events"]) > len(closed["events"]), "reversal event missing")
    f1.request(route+"/reverse", {"allocation_id": last["id"], "version": reopened["ticket"]["version"],
                                  "note": "QA: duplicate reversal"}, allowed=(400, 409, 422))
    verify_open(f1.get(route))
    passed("A09 closed to partial; applied 400, open 200, reversed allocation preserved, double reversal blocked")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("url")
    parser.add_argument("password_json", type=Path)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--verify-only", action="store_true")
    modes.add_argument("--self-review", action="store_true", help="add synthetic QA12 after main test")
    args = parser.parse_args()
    match = re.fullmatch(r"http://127\.0\.0\.1:([0-9]{1,5})/?", args.url)
    check(match and 1 <= int(match[1]) <= 65535, "loopback HTTP endpoint required")
    passwords = json.loads(args.password_json.read_text(encoding="utf-8-sig"))
    run(int(match[1]), passwords, args.verify_only, args.self_review)


if __name__ == "__main__":
    try:
        main()
    except Failure as exc:
        print("FAIL", str(exc), file=sys.stderr)
        sys.exit(1)
    except Exception as exc:
        # Do not print HTTP payloads, cookies, passwords, headers, or local paths.
        tb = exc.__traceback__
        while tb.tb_next and tb.tb_next.tb_frame.f_code.co_filename == __file__:
            tb = tb.tb_next
        print(f"FAIL {type(exc).__name__} at http_accept.py:{tb.tb_lineno}", file=sys.stderr)
        sys.exit(1)
