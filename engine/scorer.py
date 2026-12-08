#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Scoring engine for the Bazaar pick coach (offline, deterministic).

Loads the priors built by scripts/build_data.py and turns one game state
(hero / day / gold / board / shop offers) into a ranked pick list with
numeric reasons, plus a transition-vs-locked phase verdict.
"""
import json
import math
import os

TIER_INT = {"bronze": 0, "silver": 1, "gold": 2, "diamond": 3, "legendary": 4, "": 0}
TIER_NAME = ["Bronze", "Silver", "Gold", "Diamond", "Legendary"]


def _load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


class CoachEngine:
    def __init__(self, data_dir):
        self.data_dir = data_dir
        self.meta = os.path.join(data_dir, "meta")
        self.catalog = _load(os.path.join(data_dir, "catalog.json"))
        self.archetypes = _load(os.path.join(self.meta, "archetypes.json"))
        self.transition = _load(os.path.join(self.meta, "transition.json"))
        self.cooccurrence = _load(os.path.join(self.meta, "cooccurrence.json"))
        self.early = self._maybe(_load(os.path.join(self.meta, "early_battles.json")))
        self.prices = {}
        _pp = os.path.join(data_dir, "prices.json")
        if os.path.exists(_pp):
            self.prices = _load(_pp)
        self.cards = {}
        self.pairs = {}
        for hero in self.archetypes:
            fp = os.path.join(self.meta, f"cards_{hero}.json")
            if os.path.exists(fp):
                self.cards[hero] = _load(fp)
            idx = {}
            for p in self.cooccurrence.get(hero, []):
                idx[(p["a"], p["b"])] = p["lift"]
                idx[(p["b"], p["a"])] = p["lift"]
            self.pairs[hero] = idx
        self._cal = {}
        for hero in self.cards:
            vals = sorted(c["share"] for c in self.cards[hero].values()
                          if c["usage"] >= 30) or [0.05]
            self._cal[hero] = vals[int(len(vals) * 0.9)] or 0.05

    @staticmethod
    def _maybe(v):
        return v

    # ---------- helpers ----------
    def card_meta(self, hero, cid):
        return self.cards.get(hero, {}).get(cid)

    def resolve_by_name(self, name):
        if not name:
            return None
        key = name.strip().lower()
        if not hasattr(self, "_by_name"):
            self._by_name = {}
            for cid, c in self.catalog.items():
                self._by_name.setdefault(c["name"].strip().lower(), cid)
        return self._by_name.get(key)

    def norm_share(self, hero, cid):
        c = self.card_meta(hero, cid)
        if not c:
            return 0.0
        return min(1.0, c["share"] / max(self._cal.get(hero, 0.05), 1e-6))

    def owned_ids(self, state):
        out = []
        for it in state.get("board") or []:
            tid = it.get("template_id") or it.get("id")
            if tid:
                out.append(tid)
        return out

    def archetype_completion(self, hero, owned):
        owned = set(owned)
        rows = []
        for i, a in enumerate(self.archetypes.get(hero, [])):
            core = [c["id"] for c in a["core_cards"]]
            if not core:
                continue
            got = sum(1 for c in core if c in owned)
            rows.append({
                "cluster": a["cluster"], "size": a["size"],
                "avg_ten_rate": a["avg_ten_rate"],
                "core": core,
                "completion": got / len(core), "got": got, "need": len(core),
                "core_cards": a["core_cards"],
            })
        rows.sort(key=lambda r: (-r["completion"], -r["avg_ten_rate"]))
        return rows

    def synergy(self, hero, cid, owned):
        idx = self.pairs.get(hero, {})
        total, hits = 0.0, 0
        for o in owned:
            if o == cid:
                continue
            lift = idx.get((cid, o))
            if lift and lift > 1.05:
                total += min(lift, 4.0)
                hits += 1
        return min(1.0, total / 6.0), hits

    def _pct(self, composite):
        return round(100.0 / (1.0 + math.exp(-(composite - 0.45) * 6.0)), 0)

    def _tier(self, x):
        if isinstance(x, str):
            return TIER_INT.get(x.lower(), 0)
        return int(x or 0)

    def _size(self, x):
        if isinstance(x, str):
            return {"small": 1, "medium": 2, "large": 3}.get(x.lower(), 1)
        return int(x or 1)

    # ---------- main ----------
    def _advise_legacy(self, state):
        hero = state.get("hero") or "Mak"
        day = int(state.get("day") or 1)
        gold = int(state.get("gold") if state.get("gold") is not None else 10)
        prestige = int(state.get("prestige") if state.get("prestige") is not None else 15)
        owned = self.owned_ids(state)
        arch_rows = self.archetype_completion(hero, owned)
        top_arch = arch_rows[0] if arch_rows else None

        phase = state.get("phase")
        locked_cluster = state.get("locked_archetype")
        if phase is None:
            if day <= 6 and locked_cluster is None:
                phase = "transition"
            elif locked_cluster is not None:
                phase = "locked"
            else:
                phase = "transition" if day <= 6 else "locked"

        target = None
        if locked_cluster is not None:
            target = next((r for r in arch_rows if r["cluster"] == locked_cluster), top_arch)
        elif phase == "locked":
            target = top_arch

        slot_used = sum(self._size(it.get("size", 1)) for it in (state.get("board") or []))
        offers = []
        for pos, it in enumerate((state.get("shop") or [])[:3]):
            cid = it.get("template_id") or it.get("id")
            name = it.get("name") or (self.catalog.get(cid, {}) or {}).get("name") or cid
            tier = self._tier(it.get("tier", 0))
            size = self._size(it.get("size", 1))
            price = it.get("price")
            price = float(price) if price is not None else None
            if cid is None or not self.card_meta(hero, cid):
                cid2 = self.resolve_by_name(name)
                if cid2 and self.card_meta(hero, cid2):
                    cid = cid2
            cm = self.card_meta(hero, cid)
            if not cm:
                offers.append({"pos": pos, "template_id": cid, "name": name, "score": 0.0,
                               "pct": 5, "reasons": ["未知卡牌：不在十胜阵容样本里，不推荐"]})
                continue
            syn, syn_hits = self.synergy(hero, cid, owned)
            prior_n = self.norm_share(hero, cid)
            early = cm.get("early_share", 0.0)
            bridge = cm.get("bridge", 0)
            arch_bonus = 0.0
            arch_note = None
            if target:
                core_ids = [c["id"] for c in target["core_cards"]]
                if cid in core_ids:
                    arch_bonus = target["completion"] * 0.5 + 0.35
                    arch_note = f"目标原型核心（已 {target['got']}/{target['need']}）"
                else:
                    arch_bonus = target["completion"] * 0.15
            if phase == "transition":
                prior_t = min(1.0, early / 0.25)
                bridge_t = min(1.0, bridge / 2.0)
                tier_pen = tier / 4.0
                size_pen = (size - 1) / 2.0
                composite = (0.30 * prior_t + 0.20 * bridge_t + 0.25 * syn
                             + 0.15 * arch_bonus * 2.0 + 0.10 * (1 - tier_pen)
                             - 0.08 * size_pen)
                if prestige <= 4:
                    composite += 0.06 * prior_t
                phase_note = "过渡期：优先打工件/稳血线"
            else:
                target_n = target["completion"] if target else 0.0
                tempo = 1.0 - min(1.0, max(0, day - 7) / 8.0)
                composite = (0.32 * target_n + 0.25 * syn + 0.22 * prior_n
                             + 0.12 * arch_bonus + 0.09 * tempo)
                phase_note = f"锁定：{self._arch_name(hero, target)} {target['got']}/{target['need']}" if target else "锁定"
            # econ
            econ_note = None
            if price is not None and price > gold:
                composite *= 0.35
                econ_note = f"买不起（{price:.0f}金 > {gold}金）"
            elif price is not None:
                econ_note = f"{price:.0f}金"
            if slot_used + size > 10:
                composite -= 0.10
                econ_note = (econ_note or "") + "；摆位紧张"
            pct = self._pct(max(0.0, min(1.0, composite)))
            reasons = [phase_note]
            reasons.append(f"十胜阵容出现率 {cm['share'] * 100:.1f}%")
            if early >= 0.05:
                reasons.append(f"Bronze/Silver 打工率 {early * 100:.0f}%")
            if bridge >= 2:
                reasons.append(f"横跨 {bridge} 个原型（后期不用卖）")
            if syn_hits:
                reasons.append(f"与你场上 {syn_hits} 件共现加成")
            if arch_note:
                reasons.append(arch_note)
            if econ_note:
                reasons.append(econ_note)
            offers.append({
                "pos": pos, "template_id": cid, "name": name,
                "tier": TIER_NAME[tier] if 0 <= tier < 5 else str(tier),
                "size": size, "price": price,
                "score": round(composite, 3), "pct": int(pct), "reasons": reasons,
            })
        offers.sort(key=lambda o: -o["score"])
        for i, o in enumerate(offers):
            o["rank"] = i + 1
        top = offers[0] if offers else None
        second = offers[1] if len(offers) > 1 else None
        gap = (top["score"] - second["score"]) if (top and second) else 1.0
        confidence = "high" if gap >= 0.10 else ("medium" if gap >= 0.04 else "low")

        verdict = None
        if phase == "transition" and day >= 5 and top_arch and top_arch["completion"] >= 0.34:
            verdict = (f"换线闸门：{self._arch_name(hero, top_arch)} 已 {top_arch['got']}/{top_arch['need']}"
                       f"（{top_arch['completion'] * 100:.0f}%），可考虑提前定线")
        elif phase == "transition" and day >= 7:
            verdict = "已过 D7 仍处过渡：评估直接锁定完成度最高原型"
        if top and confidence == "low" and (top["pct"] or 0) < 45:
            verdict = (verdict + "；" if verdict else "") + "本店无强件：建议存钱等关键件"

        return {
            "hero": hero, "day": day, "hour": state.get("hour"),
            "gold": gold, "prestige": prestige, "phase": phase,
            "phase_label": ("过渡 D%d" % day) if phase == "transition" else "锁定 " + (
                self._arch_name(hero, target) if target else "?"),
            "locked_archetype": locked_cluster,
            "archetype": ({"cluster": target["cluster"], "name": self._arch_name(hero, target),
                           "got": target["got"], "need": target["need"],
                           "completion": round(target["completion"], 3)} if target else None),
            "top": top, "offers": offers, "confidence": confidence, "verdict": verdict,
            "slot_used": slot_used,
        }

    def _arch_name(self, hero, row):
        if not row:
            return "?"
        return "/".join(c["name"] for c in row["core_cards"][:2]) or f"archetype {row['cluster']}"

    def plan(self, state):
        hero = state.get("hero") or "Mak"
        day = int(state.get("day") or 1)
        owned = self.owned_ids(state)
        rows = self.archetype_completion(hero, owned)
        out = []
        for r in rows[:5]:
            out.append({
                "cluster": r["cluster"], "name": self._arch_name(hero, r),
                "completion": round(r["completion"], 3), "got": r["got"], "need": r["need"],
                "avg_ten_rate": r["avg_ten_rate"], "size": r["size"],
                "missing_core": [c["name"] for c in r["core_cards"] if c["id"] not in set(owned)][:4],
            })
        gate = None
        if rows:
            best = rows[0]
            if day >= 5 or best["completion"] >= 0.5:
                gate = f"建议锁定：{self._arch_name(hero, best)}（{best['got']}/{best['need']}）"
            else:
                gate = "继续过渡：等商店给出原型核心件"
        return {"hero": hero, "day": day, "archetypes": out, "gate": gate}

    def advise(self, state, learn=None):
        """v0.3 decision layer: explicit options + normalized 100-point shares."""
        import decision
        return decision.advise(self, state, learn=learn)


def load_state_file(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


if __name__ == "__main__":
    import sys
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    import argparse
    here = os.path.dirname(os.path.abspath(__file__))
    ap = argparse.ArgumentParser()
    ap.add_argument("--state")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--shop", help="manual mode: comma separated card names")
    ap.add_argument("--hero", default="Mak")
    ap.add_argument("--day", type=int, default=1)
    ap.add_argument("--gold", type=int, default=10)
    ap.add_argument("--prestige", type=int, default=15)
    ap.add_argument("--data", default=os.path.join(os.path.dirname(here), "data"))
    a = ap.parse_args()
    eng = CoachEngine(a.data)
    if a.selftest:
        st = {"hero": "Mak", "day": 3, "gold": 12, "prestige": 15,
              "board": [], "shop": [
                  {"template_id": "004cb876-1ed2-4a4b-88d4-475cea76a03d", "tier": "Bronze", "size": "Small", "price": 4},
                  {"template_id": "0bf49a3b-e610-4f2b-8420-1a8a7d48e70a", "tier": "Bronze", "size": "Small", "price": 5},
                  {"template_id": "027ef534-d047-4e18-8496-d9fd4773e15d", "tier": "Gold", "size": "Small", "price": 9},
              ]}
        print(json.dumps(eng.advise(st), ensure_ascii=False, indent=1))
    elif a.shop:
        by_name = {}
        for cid, c in eng.catalog.items():
            by_name.setdefault(c["name"].lower(), cid)
        shop = []
        for nm in [x.strip() for x in a.shop.split(",") if x.strip()]:
            cid = by_name.get(nm.lower())
            if not cid:
                cand = [k for k in by_name if nm.lower() in k]
                cid = by_name[cand[0]] if cand else None
            shop.append({"template_id": cid, "name": nm})
        st = {"hero": a.hero, "day": a.day, "gold": a.gold, "prestige": a.prestige,
              "board": [], "shop": shop}
        print(json.dumps(eng.advise(st), ensure_ascii=False, indent=1))
    elif a.state:
        print(json.dumps(eng.advise(load_state_file(a.state)), ensure_ascii=False, indent=1))
