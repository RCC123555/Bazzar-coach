"""Player-choice learning for BazaarCoach v0.3.

The coach should slowly adopt the player's *way of playing* instead of only
following the meta.  We cannot read the player's mind, but we can observe what
actually leaves the shop and lands on the board.

  * every advice response records which cards were offered (per template id);
  * when a card moves from the shelf to the board (or gold drops by its price)
    that option is recorded as "chosen";
  * preference p = (chosen - base_rate * offered) / (offered + 5), clipped;
  * u' = u + beta * p with beta 0.50 for the first 5 completed runs, then
    0.40 / 0.30 / 0.20 and 0 after 20 runs, so the coach keeps its own judgment
    and only leans toward your habits early on.

Everything is local JSON under data/choices.jsonl and weights/state.json.
"""
import json
import os
import sqlite3
import time

BETA_STEPS = ((0, 0.50), (5, 0.40), (10, 0.30), (15, 0.20), (20, 0.0))
BASE_RATE = 1.0 / 3.0


def beta_for(runs):
    b = 0.0
    for threshold, value in BETA_STEPS:
        if runs >= threshold:
            b = value
    return b


def _load(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def _save(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def _completed_runs(bpp_db):
    try:
        con = sqlite3.connect(bpp_db)
        row = con.execute("select count(*) from runs where status='completed'").fetchone()
        con.close()
        return int(row[0] or 0)
    except Exception:
        return 0


class Learning:
    def __init__(self, data_dir, bpp_db=None):
        self.dir = data_dir
        self.choices_path = os.path.join(data_dir, "choices.jsonl")
        self.state_path = os.path.join(os.path.dirname(data_dir), "weights", "state.json")
        self.state = _load(self.state_path, {})
        self.state.setdefault("counts", {"offered": {}, "chosen": {}})
        self.state.setdefault("events", 0)
        completed = _completed_runs(bpp_db) if bpp_db else int(self.state.get("runs", 0))
        if "baseline_runs" not in self.state:
            # only runs finished after the coach started count toward beta
            self.state["baseline_runs"] = completed
        self.runs = max(0, completed - int(self.state.get("baseline_runs", 0)))
        self.state["runs"] = self.runs
        self.beta = beta_for(self.runs)
        self.pref = self._compute_pref()

    # ---------------- preference
    def _compute_pref(self):
        cnt = self.state.get("counts", {})
        offered, chosen = cnt.get("offered", {}), cnt.get("chosen", {})
        pref = {}
        for tid, n in offered.items():
            if n < 2:
                continue
            p = (chosen.get(tid, 0) - BASE_RATE * n) / (n + 5.0)
            pref[tid] = max(-0.5, min(0.5, p))
        return pref

    def snapshot(self, limit=400):
        items = sorted(self.pref.items(), key=lambda kv: -abs(kv[1]))[:limit]
        return {"beta": round(self.beta, 3), "runs": self.runs, "pref": dict(items)}

    # ---------------- observation
    def record_offered(self, decision):
        cnt = self.state["counts"]["offered"]
        for o in decision.get("options", []):
            key = o.get("template_id") or o.get("kind")
            if key:
                cnt[key] = cnt.get(key, 0) + 1
        self._recount_pref(save=False)

    def observe(self, prev, cur, decision):
        """Return the template ids the player actually took, or []."""
        if not prev or not cur or not decision:
            return []
        prev_ids = {str(i.get("template_id")).lower() for i in (prev.get("board") or [])
                    if i.get("template_id")}
        cur_ids = {str(i.get("template_id")).lower() for i in (cur.get("board") or [])
                   if i.get("template_id")}
        gained = [t for t in cur_ids if t not in prev_ids]
        opts = [o for o in decision.get("options", []) if o.get("kind") == "buy"]
        by_id = {str(o.get("template_id")).lower(): o for o in opts if o.get("template_id")}
        picked = [t for t in gained if t in by_id]
        if not picked:
            drop = (prev.get("gold") or 0) - (cur.get("gold") or 0)
            cur_shop = {str(i.get("template_id")).lower() for i in (cur.get("shop") or [])}
            for tid, o in by_id.items():
                price = o.get("price")
                if price and drop >= float(price) - 1 and tid not in cur_shop:
                    picked.append(tid)
                    break
        if not picked:
            return []
        chosen = self.state["counts"]["chosen"]
        for tid in picked:
            chosen[tid] = chosen.get(tid, 0) + 1
            try:
                with open(self.choices_path, "a", encoding="utf-8") as f:
                    f.write(json.dumps({
                        "ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "chosen": tid,
                        "name": (by_id.get(tid) or {}).get("name"),
                        "hero": cur.get("hero"), "day": cur.get("day"),
                        "gold_after": cur.get("gold"),
                    }, ensure_ascii=False) + "\n")
            except Exception:
                pass
        self.state["events"] = int(self.state.get("events", 0)) + 1
        self._recount_pref(save=True)
        return picked

    def _recount_pref(self, save):
        self.pref = self._compute_pref()
        if save:
            _save(self.state_path, self.state)
