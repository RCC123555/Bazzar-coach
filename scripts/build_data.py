#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build offline priors for the Bazaar pick coach.

Sources (all local, no network):
  - GameData.db inside GameData.db.zip  -> card catalog
  - BazaarPlusPlusV6/builds.json        -> ten-win build corpus -> prior / co-occurrence / archetypes / transition cards
  - BazaarPlusPlusV6/bazaarplusplus.db  -> real battles + snapshots -> early-game combat calibration

Outputs under data/:
  catalog.json
  meta/cards_<hero>.json      per-card prior, early share, archetype memberships
  meta/cooccurrence.json      per hero top pairs with lift
  meta/archetypes.json        per hero clustered archetypes with names + stats
  meta/transition.json        per hero "workhorse" early cards
  meta/early_battles.json     day<=6 win rate + per-card early win rate from real battles
"""
import json
import os
import sqlite3
import sys
import zipfile
from collections import Counter, defaultdict

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GAME = r"D:\steam\steamapps\common\The Bazaar"
GAMEDB_ZIP = os.path.join(GAME, "TheBazaar_Data", "StreamingAssets", "GameData.db.zip")
BUILDS = os.path.join(GAME, "BazaarPlusPlusV6", "builds.json")
BPP_DB = os.path.join(GAME, "BazaarPlusPlusV6", "bazaarplusplus.db")
DATA = os.path.join(ROOT, "data")
META = os.path.join(DATA, "meta")

TIER_NAMES = {0: "Bronze", 1: "Silver", 2: "Gold", 3: "Diamond", 4: "Legendary"}
TIER_BY_NAME = {v.lower(): k for k, v in TIER_NAMES.items()}


def load_catalog():
    z = zipfile.ZipFile(GAMEDB_ZIP)
    member = [n for n in z.namelist() if n.endswith("GameData.db")][0]
    con = sqlite3.connect(":memory:")
    con.deserialize(z.read(member))
    cat = {}
    for cid, blob in con.execute("select Id, Data from cards"):
        try:
            d = json.loads(blob)
        except Exception:
            continue
        loc = (d.get("Localization") or {}).get("Title") or {}
        st = d.get("StartingTier")
        if isinstance(st, str):
            st = TIER_BY_NAME.get(st.lower(), 0)
        cat[cid] = {
            "id": cid,
            "name": loc.get("Text") or d.get("InternalName") or cid[:8],
            "internal": d.get("InternalName"),
            "tier": st if isinstance(st, int) else 0,
            "size": d.get("Size") if isinstance(d.get("Size"), int) else 1,
            "heroes": list(d.get("Heroes") or []),
            "tags": list(d.get("Tags") or []),
            "hidden_tags": list(d.get("HiddenTags") or []),
            "type": (d.get("$type") or "").split(".")[-1],
            "abilities": len(d.get("Abilities") or []),
            "auras": len(d.get("Auras") or []),
            "key": loc.get("Key"),
        }
    return cat


def load_builds():
    with open(BUILDS, encoding="utf-8") as f:
        return json.load(f)


def _ci(hero):
    return dict((int(k), v) for k, v in hero["card_index"])


def hero_refs(hero, build, gcards_pass=None):
    """Map hero-local card refs -> global catalog UUIDs."""
    ci = _ci(hero)
    gcards = gcards_pass if gcards_pass is not None else load_builds()["cards"]
    out = []
    for ref in build[0]:
        gi = ci.get(int(ref))
        if gi:
            out.append(gcards[gi[0]])
    return out


def kmeans_cosine(X, k, iters=30, seed=7):
    rng = np.random.default_rng(seed)
    n = X.shape[0]
    # k-means++ init
    centers = [X[rng.integers(n)]]
    for _ in range(1, k):
        d = 1.0 - np.max(np.dot(X, np.array(centers).T), axis=1)
        d = np.clip(d, 0, None) ** 2
        p = d / d.sum() if d.sum() > 0 else np.full(n, 1.0 / n)
        centers.append(X[rng.choice(n, p=p)])
    C = np.array(centers)
    labels = np.zeros(n, dtype=int)
    for _ in range(iters):
        sims = X @ C.T
        labels = sims.argmax(axis=1)
        for j in range(k):
            m = labels == j
            if m.any():
                C[j] = X[m].mean(axis=0)
        # normalize centers
        norm = np.linalg.norm(C, axis=1, keepdims=True)
        C = C / np.where(norm == 0, 1, norm)
    return labels


def build_hero_meta(hero_name, hero, cat, gcards, early_wr=None):
    early_wr = early_wr or {}
    builds = hero["builds"]
    n = len(builds)
    ci = {int(k): v for k, v in hero["card_index"]}
    local2g = {k: gcards[v[0]] for k, v in ci.items() if v}
    card_counts = Counter()
    card_early = Counter()
    card_ten = Counter()  # weighted ten_win_rate sum
    build_sets = []
    build_stats = []
    for b in builds:
        refs = hero_refs(hero, b, gcards)
        ids = [c for c in refs if c in cat]
        build_sets.append(ids)
        st = b[2]
        ten = st[2] / 10000.0
        build_stats.append({"completed": st[0], "ten": st[1], "rate": ten, "p75day": st[3]})
        for cid in set(ids):
            card_counts[cid] += 1
            card_ten[cid] += ten
        for row in b[1]:
            if int(row[2]) <= 1:  # Bronze/Silver
                cid = local2g.get(int(row[0]))
                if cid in cat:
                    card_early[cid] += 1

    # archetypes over top cards
    top = [c for c, _ in card_counts.most_common(140)]
    idx = {c: i for i, c in enumerate(top)}
    X = np.zeros((n, len(top)), dtype=np.float32)
    for i, ids in enumerate(build_sets):
        for cid in ids:
            if cid in idx:
                X[i, idx[cid]] = 1.0
    norm = np.linalg.norm(X, axis=1, keepdims=True)
    Xn = X / np.where(norm == 0, 1, norm)
    k = 5 if n >= 800 else 4
    labels = kmeans_cosine(Xn, k)

    archetypes = []
    for j in range(k):
        members = [i for i in range(n) if labels[i] == j]
        if not members:
            continue
        cnt = Counter()
        for i in members:
            for cid in set(build_sets[i]):
                cnt[cid] += 1
        base = {c: card_counts[c] / n for c in card_counts}
        lift = {c: (cnt[c] / len(members)) / base[c] for c in cnt if base.get(c, 0) > 0}
        core = sorted(lift, key=lambda c: (-lift[c] * (cnt[c] / len(members)),))[:8]
        core = [c for c in core if cnt[c] / len(members) >= 0.30][:6]
        if not core:
            core = [c for c, _ in cnt.most_common(6)]
        rate = float(np.mean([build_stats[i]["rate"] for i in members]))
        p75 = float(np.mean([build_stats[i]["p75day"] for i in members]))
        archetypes.append({
            "cluster": j,
            "size": len(members),
            "avg_ten_rate": round(rate, 4),
            "avg_p75_final_day": round(p75, 1),
            "core_cards": [{"id": c, "name": cat[c]["name"], "share": round(cnt[c] / len(members), 3),
                            "lift": round(lift.get(c, 0), 2),
                            "tier": cat[c]["tier"], "size": cat[c]["size"]} for c in core],
        })
    archetypes.sort(key=lambda a: (-a["avg_ten_rate"], -a["size"]))

    # card -> archetype membership (top-3 archetypes by rate)
    top_arch = archetypes[:3]
    membership = defaultdict(list)
    for a in archetypes:
        members = [i for i in range(n) if labels[i] == a["cluster"]]
        cnt = Counter()
        for i in members:
            for cid in set(build_sets[i]):
                cnt[cid] += 1
        for cid, c in cnt.items():
            if c / len(members) >= 0.35:
                membership[cid].append(a["cluster"])

    cards_meta = {}
    for cid, c in card_counts.items():
        if cid not in cat:
            continue
        buy = None
        cards_meta[cid] = {
            "name": cat[cid]["name"],
            "tier": cat[cid]["tier"],
            "size": cat[cid]["size"],
            "usage": c,
            "share": round(c / n, 4),
            "avg_ten_rate": round(card_ten[cid] / c, 4),
            "early_share": round(card_early[cid] / n, 4),
            "bridge": len(membership.get(cid, [])),
            "archetypes": sorted(membership.get(cid, [])),
        }

    # co-occurrence lift over top 150 cards
    pairs = Counter()
    for ids in build_sets:
        s = sorted(set(ids))
        for i in range(len(s)):
            if s[i] not in idx:
                continue
            for j in range(i + 1, len(s)):
                if s[j] not in idx:
                    continue
                pairs[(s[i], s[j])] += 1
    co = []
    for (a, b), c in pairs.items():
        pa, pb = card_counts[a] / n, card_counts[b] / n
        lift = (c / n) / (pa * pb) if pa * pb else 0
        if c >= 25:
            co.append({"a": a, "b": b, "count": c, "lift": round(lift, 3)})
    co.sort(key=lambda x: (-x["lift"], -x["count"]))
    co = co[:2500]

    self_max = max((m["share"] for m in cards_meta.values()), default=0.05)
    # transition workhorses: strong early-battle record (real snapshots, day<=6)
    # + cheap to acquire (low starting tier) + small + common in ten-win builds
    work = []
    for cid, m in cards_meta.items():
        ew = early_wr.get(cid) or {}
        wr = ew.get("wr")
        n = ew.get("n", 0)
        if cat[cid]["tier"] > 2:
            continue
        score = (0.45 * m["share"] / max(self_max, 1e-6)
                 + 0.30 * ((wr if wr is not None else 0.5) - 0.45) * 2.0
                 + 0.15 * (1 - m["size"] / 3.0)
                 + 0.10 * min(1.0, n / 10.0))
        work.append({**m, "id": cid, "early_wr": wr, "early_n": n, "work_score": round(score, 3)})
    work.sort(key=lambda x: -x["work_score"])

    return cards_meta, co, archetypes, work[:120]


def load_early_battles(cat):
    if not os.path.exists(BPP_DB):
        return {}
    con = sqlite3.connect(BPP_DB)
    con.row_factory = sqlite3.Row
    cols = [r[1] for r in con.execute("pragma table_info(battles)")]
    day_col = "day" if "day" in cols else None
    res_col = next((c for c in cols if c in ("result", "outcome", "won")), None)
    rows = con.execute(f"select * from battles").fetchall()
    by_day = defaultdict(lambda: [0, 0])
    for r in rows:
        d = r[day_col]
        res = r[res_col]
        if d is None:
            continue
        win = 1 if str(res).lower() in ("won", "win", "true", "1") else 0
        b = by_day[int(d)]
        b[0] += win
        b[1] += 1

    # per-card early win rate from snapshots joined to battles
    item = defaultdict(lambda: [0, 0])  # template_id -> [wins, n]
    snaps = con.execute("select battle_id, player_hand_json from battle_snapshots").fetchall()
    battle_day = {r["battle_id"]: r[day_col] for r in rows}
    battle_res = {r["battle_id"]: r[res_col] for r in rows}
    for s in snaps:
        d = battle_day.get(s["battle_id"])
        if d is None or int(d) > 6:
            continue
        win = 1 if str(battle_res.get(s["battle_id"])).lower() in ("won", "win", "true", "1") else 0
        try:
            hand = json.loads(s["player_hand_json"] or "[]")
        except Exception:
            continue
        if isinstance(hand, dict):
            hand = hand.get("items") or []
        for it in hand:
            if not isinstance(it, dict):
                continue
            tid = it.get("template_id")
            if tid:
                item[tid][0] += win
                item[tid][1] += 1
    item_stats = {}
    for tid, (w, nn) in item.items():
        if nn >= 3:
            item_stats[tid] = {"name": (cat.get(tid) or {}).get("name", tid[:8]),
                               "wins": w, "n": nn, "wr": round(w / nn, 3)}
    return {
        "battles_total": len(rows),
        "by_day": {str(d): {"wins": v[0], "n": v[1], "wr": round(v[0] / v[1], 3) if v[1] else None}
                   for d, v in sorted(by_day.items())},
        "early_items": dict(sorted(item_stats.items(), key=lambda kv: -kv[1]["n"])[:400]),
    }


def build_prices():
    """Median BuyPrice per (template_id, tier) + per-tier fallback, from real battle snapshots."""
    con = sqlite3.connect(BPP_DB)
    by_id = defaultdict(list)
    by_tier = defaultdict(list)
    for (h,) in con.execute("select player_hand_json from battle_snapshots"):
        try:
            d = json.loads(h)
        except Exception:
            continue
        items = d.get("items") if isinstance(d, dict) else d
        for it in items or []:
            tid = it.get("template_id")
            price = (it.get("attributes") or {}).get("BuyPrice")
            if not tid or not isinstance(price, (int, float)) or price <= 0:
                continue
            tier = it.get("tier") or ""
            by_id[(str(tid).lower(), str(tier))].append(float(price))
            by_tier[str(tier)].append(float(price))

    def med(v):
        v = sorted(v)
        return v[len(v) // 2] if v else None

    out = {
        "by_id": {f"{tid}|{tier}": round(med(v), 1) for (tid, tier), v in by_id.items()},
        "by_tier": {t: round(med(v), 1) for t, v in by_tier.items() if v},
        "n_items": sum(len(v) for v in by_id.values()),
    }
    with open(os.path.join(DATA, "prices.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False)
    return out


def main():
    os.makedirs(META, exist_ok=True)
    cat = load_catalog()
    B = load_builds()
    gcards = B["cards"]
    with open(os.path.join(DATA, "catalog.json"), "w", encoding="utf-8") as f:
        json.dump(cat, f, ensure_ascii=False)
    print(f"catalog: {len(cat)} cards")

    prices = build_prices()
    print(f"prices: {len(prices['by_id'])} id|tier entries, tiers={list(prices['by_tier'].items())}")

    early = load_early_battles(cat)
    early_wr = {tid: v for tid, v in (early.get("early_items") or {}).items()}
    all_arch, all_trans, all_co = {}, {}, {}
    for hname, hero in B["heroes"].items():
        cards_meta, co, arch, work = build_hero_meta(hname, hero, cat, gcards, early_wr)
        with open(os.path.join(META, f"cards_{hname}.json"), "w", encoding="utf-8") as f:
            json.dump(cards_meta, f, ensure_ascii=False)
        all_arch[hname] = arch
        all_trans[hname] = work
        all_co[hname] = co
        print(f"{hname}: builds={len(hero['builds'])} cards={len(cards_meta)} "
              f"archs={len(arch)} core0={[c['name'] for c in arch[0]['core_cards'][:3]]}")

    json.dump(all_arch, open(os.path.join(META, "archetypes.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    json.dump(all_trans, open(os.path.join(META, "transition.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    json.dump(all_co, open(os.path.join(META, "cooccurrence.json"), "w", encoding="utf-8"), ensure_ascii=False)

    json.dump(early, open(os.path.join(META, "early_battles.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    if early:
        d = early["by_day"]
        print("early battles day1-6:", {k: v["wr"] for k, v in d.items() if int(k) <= 6})
    print("done ->", DATA)


if __name__ == "__main__":
    main()
