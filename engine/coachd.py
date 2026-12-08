#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Local advice daemon for the Bazaar pick coach (v0.3).

Runs on 127.0.0.1:8765, loopback only, no network access.
  POST /advice   {hero, day, gold, prestige, board[], shop[], context?, ...} -> decision with normalized shares
  POST /plan     same state -> archetype completion + lock gate
  GET  /catalog  -> [{id, key, en}] so the game plugin can translate keys to Chinese
  POST /names    {"map": {"<id|key>": "<中文>"}} -> merge into data/zh_map.json
  GET  /health   -> readiness (+ runs / beta)
Every advice is appended to data/decisions.jsonl; player picks to data/choices.jsonl.
"""
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from scorer import CoachEngine  # noqa: E402
from learning import Learning  # noqa: E402

DATA = os.path.join(ROOT, "data")
LOG = os.path.join(DATA, "decisions.jsonl")
ZH_PATH = os.path.join(DATA, "zh_map.json")
BPP_DB = os.environ.get("BPP_DB", r"D:\steam\steamapps\common\The Bazaar\BazaarPlusPlusV6\bazaarplusplus.db")

ENGINE = CoachEngine(DATA)
LEARN = Learning(DATA, BPP_DB)
LOCK = threading.Lock()
LAST = {"digest": None, "state": None, "decision": None}

# template_id -> english name / translation key, from the local catalog
_ID2NAME, _ID2KEY = {}, {}
_ZH = {}
try:
    with open(os.path.join(DATA, "catalog.json"), encoding="utf-8") as _f:
        _cat = json.load(_f)
    _vals = _cat.values() if isinstance(_cat, dict) else _cat
    for _c in _vals:
        if not isinstance(_c, dict) or not _c.get("id"):
            continue
        _id = str(_c["id"]).lower()
        _ID2NAME[_id] = _c.get("name") or _c.get("id")
        if _c.get("key"):
            _ID2KEY[_id] = _c["key"]
except Exception as _e:
    print("catalog load failed", _e, file=sys.stderr)

try:
    with open(ZH_PATH, encoding="utf-8") as _f:
        _ZH = json.load(_f)
except Exception:
    _ZH = {}


def zh_of(tid):
    if not tid:
        return None
    tid = str(tid).lower()
    return _ZH.get(tid) or _ZH.get(_ID2KEY.get(tid))


def resolve_names(state):
    """Fill missing names (EN + ZH) from template ids so scoring and HUD work."""
    for bucket in ("shop", "board", "event_options", "levelup_options"):
        for it in state.get(bucket) or []:
            tid = it.get("template_id") or it.get("cid")
            if tid:
                tid = str(tid).lower()
                if not it.get("name"):
                    it["name"] = _ID2NAME.get(tid)
                it.setdefault("cid", tid)
                zh = zh_of(tid)
                if zh:
                    it["name_zh"] = zh
    return state


def attach_zh(result):
    for o in result.get("options") or []:
        zh = zh_of(o.get("template_id"))
        if zh:
            o["name_zh"] = zh
    return result


def _digest(state):
    shop = tuple((i.get("template_id"), i.get("price")) for i in (state.get("shop") or []))
    board = tuple(i.get("template_id") for i in (state.get("board") or []))
    return (state.get("hero"), state.get("day"), state.get("gold"),
            state.get("prestige"), shop, board)


def log_decision(kind, state, result):
    try:
        rec = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "kind": kind,
               "hero": state.get("hero"), "day": state.get("day"),
               "gold": state.get("gold"), "prestige": state.get("prestige"),
               "context": result.get("context"),
               "options": [{"kind": o.get("kind"), "name": o.get("name"),
                            "pct": o.get("pct"), "template_id": o.get("template_id")}
                           for o in result.get("options", [])],
               "top": (result.get("top") or {}).get("name"),
               "phase": result.get("phase"), "verdict": result.get("verdict")}
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception as e:  # logging must never break advice
        print("log error", e, file=sys.stderr)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def _send(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.startswith("/health"):
            self._send({"ok": True, "heroes": list(ENGINE.archetypes.keys()),
                        "cards": len(ENGINE.catalog), "port": 8765,
                        "runs": LEARN.runs, "beta": LEARN.beta,
                        "zh": len(_ZH), "prices": len(ENGINE.prices.get("by_id", {}))})
        elif self.path.startswith("/catalog"):
            out = [{"id": tid, "key": _ID2KEY.get(tid), "en": nm} for tid, nm in _ID2NAME.items()]
            self._send({"cards": out, "zh_keys": len(_ZH)})
        else:
            self._send({"error": "not found"}, 404)

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n) if n else b"{}"
        try:
            payload = json.loads(raw.decode("utf-8") or "{}")
        except Exception:
            self._send({"error": "bad json"}, 400)
            return
        try:
            if self.path.startswith("/advice"):
                state = resolve_names(payload)
                digest = _digest(state)
                with LOCK:
                    if LAST["state"] is not None and digest != LAST["digest"]:
                        LEARN.observe(LAST["state"], state, LAST["decision"])
                    res = ENGINE.advise(state, LEARN.snapshot())
                    attach_zh(res)
                    LEARN.record_offered(res)
                    LAST.update(digest=digest, state=state, decision=res)
                log_decision("advice", state, res)
                self._send(res)
            elif self.path.startswith("/plan"):
                res = ENGINE.plan(payload)
                log_decision("plan", payload, {"options": [], **res})
                self._send(res)
            elif self.path.startswith("/names"):
                mp = payload.get("map") or {}
                added = 0
                for k, v in mp.items():
                    if not k or not v:
                        continue
                    _ZH[str(k).lower()] = v
                    added += 1
                with open(ZH_PATH, "w", encoding="utf-8") as f:
                    json.dump(_ZH, f, ensure_ascii=False, indent=1)
                self._send({"ok": True, "added": added, "total": len(_ZH)})
            else:
                self._send({"error": "not found"}, 404)
        except Exception as e:
            import traceback
            traceback.print_exc()
            self._send({"error": str(e)}, 500)

    def log_message(self, fmt, *args):
        pass


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    os.makedirs(DATA, exist_ok=True)
    srv = ThreadingHTTPServer(("127.0.0.1", 8765), Handler)
    print(f"coachd listening on http://127.0.0.1:8765  (heroes={len(ENGINE.archetypes)}, "
          f"runs={LEARN.runs}, beta={LEARN.beta}, zh={len(_ZH)})")
    srv.serve_forever()


if __name__ == "__main__":
    main()
