"""End-to-end smoke test over HTTP. Works against any running API: the fast runner,
`sam local start-api`, or a deployed stack.

    python smoke_test.py                          # http://127.0.0.1:3000
    python smoke_test.py --base-url https://abc123.execute-api.ap-south-1.amazonaws.com

Uses only the standard library. Exits non-zero on the first failure.
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime
import sys
import urllib.error
import urllib.request


class Api:
    def __init__(self, base: str) -> None:
        self.base = base.rstrip("/")

    def call(self, method: str, path: str, body=None, token: str | None = None):
        headers = {"Content-Type": "application/json", "Origin": "http://localhost:5173"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=30) as res:
                return res.status, json.loads(res.read() or b"null"), dict(res.headers)
        except urllib.error.HTTPError as err:
            return err.code, json.loads(err.read() or b"null"), dict(err.headers)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    # 127.0.0.1, not "localhost": on Windows that tries IPv6 first and adds ~2 s to every request.
    parser.add_argument("--base-url", default="http://127.0.0.1:3000")
    args = parser.parse_args()
    api = Api(args.base_url)
    passed = 0

    def check(label: str, ok: bool, detail="") -> None:
        nonlocal passed
        print(f"  {'ok  ' if ok else 'FAIL'} {label}{f'  ({detail})' if detail and not ok else ''}")
        if not ok:
            sys.exit(1)
        passed += 1

    print(f"Smoke test against {api.base}")
    try:
        status, body, _ = api.call("GET", "/health")
    except urllib.error.URLError as err:
        print(f"  FAIL can't reach {api.base}: {err.reason}")
        return 1
    check("GET /health", status == 200 and body == {"status": "ok"}, body)

    status, body, headers = api.call("POST", "/groups", {"name": "Smoke test party", "partyLabel": "Indiranagar", "partyLat": 12.97, "partyLng": 77.64})
    check("POST /groups creates a party", status == 201 and len(body["group"]["joinCode"]) == 6, body)
    check("  responses carry a CORS header", any(k.lower() == "access-control-allow-origin" for k in headers), headers)
    group = body["group"]
    gid = group["groupId"]

    def join(name: str, code: str):
        return api.call("POST", "/groups/join", {"joinCode": code, "displayName": name, "homeLabel": "Jayanagar", "homeLat": 12.93, "homeLng": 77.58})

    s1, asha, _ = join("Asha", group["joinCode"].lower())
    s2, kabir, _ = join("Kabir", group["joinCode"])
    check("POST /groups/join (two members, code case-insensitive)", s1 == 201 and s2 == 201, (asha, kabir))
    check("  members get different houses", asha["member"]["houseIndex"] != kabir["member"]["houseIndex"])
    status, body, _ = join("Nobody", "ZZZZZZ")
    check("  unknown code is a 404", status == 404, body)

    me = {"memberId": asha["member"]["memberId"]}
    status, body, _ = api.call("POST", f"/groups/{gid}/leave", me)
    check("POST /leave without a token is a 401", status == 401, body)
    status, body, _ = api.call("POST", f"/groups/{gid}/leave", me, kabir["memberToken"])
    check("POST /leave with someone else's token is a 401", status == 401, body)
    status, body, _ = api.call("POST", f"/groups/{gid}/leave", me, asha["memberToken"])
    check("POST /groups/{id}/leave starts a trip", status == 201 and body["trip"]["status"] == "travelling", body)
    eta = body["trip"]["expectedArrivalAt"]
    trip, fog = body["trip"], body.get("fog") or {}
    check(
        "  trip records the fog it left in",
        {"fogFactor", "fogLevel", "visibilityM"} <= set(trip) and fog.get("fogLevel") == trip["fogLevel"]
        and fog.get("source") in {"open-meteo", "override", "fallback"},
        body,
    )
    ride_min = (datetime.fromisoformat(trip["expectedArrivalAt"]) - datetime.fromisoformat(trip["leftAt"])).total_seconds() / 60

    status, body, _ = api.call("POST", f"/groups/{gid}/reply", {**me, "reply": "stopped_ok", "minutes": 15}, asha["memberToken"])
    check("POST /reply stopped_ok pushes the ETA back", status == 200 and body["trip"]["status"] == "stopped" and body["trip"]["expectedArrivalAt"] > eta, body)
    status, body, _ = api.call("POST", f"/groups/{gid}/reply", {**me, "reply": "reached"}, asha["memberToken"])
    check("POST /reply reached marks home", status == 200 and body["trip"]["status"] == "home", body)

    status, body, _ = api.call("GET", f"/groups/{gid}")
    check("GET /groups/{id} returns the board", status == 200 and len(body["members"]) == 2 and body["trips"][0]["status"] == "home", body)
    leaked = {"homeLat", "homeLng", "tokenHash", "contactEmail"} & set(body["members"][0])
    check("  no home coordinates or tokens are exposed", not leaked, leaked)
    board_fog = body.get("fog") or {}
    check(
        "  board has the party's fog",
        board_fog.get("fogLevel") in {"clear", "haze", "mist", "fog", "dense"} and board_fog.get("fogFactor", 0) >= 1,
        board_fog,
    )
    print(f"       fog: {board_fog.get('fogLevel')}, visibility {board_fog.get('visibilityM')} m, "
          f"x{board_fog.get('fogFactor')} ({board_fog.get('source')})")
    if body.get("demo"):
        demo = body.get("demoSettings") or {}
        scale = demo.get("timeScale", 1)
        expected = trip["baseEtaMinutes"] * trip["fogFactor"] / scale
        check(
            f"  demo mode: fog {demo.get('fogOverride')}, time x{scale:g}, ride {ride_min * 60:.0f}s",
            (demo.get("fogOverride") is None or board_fog.get("source") == "override") and abs(ride_min - expected) < 0.05,
            (demo, trip),
        )
    else:
        check("  real time: ride is base x fog", abs(ride_min - trip["baseEtaMinutes"] * trip["fogFactor"]) < 0.05, trip)
    demo_on = body.get("demo")
    status, body, _ = api.call("GET", f"/debug/hood?groupId={gid}")
    if demo_on:
        names = [t["table"] for t in (body.get("tables") or [])] if status == 200 else []
        check("GET /debug/hood answers in demo mode", status == 200 and len(names) == 3 and "fog" in body, body)
    else:
        check("GET /debug/hood is hidden outside demo mode", status == 404, body)
    status, body, _ = api.call("GET", "/groups/does-not-exist")
    check("  unknown party is a 404", status == 404, body)

    print(f"All {passed} checks passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
