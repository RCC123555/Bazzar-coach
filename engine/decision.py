"""Decision layer for BazaarCoach v0.3.

Turns the raw state from the plugin into explicit, mutually-exclusive options
(buy item / skip / reroll / event pick / level-up pick) and distributes a
**normalized 100-point weight** across them.

Key changes vs v0.2:
  * percentages are relative shares of one decision (sum == 100), not an
    absolute "how good is this card" logistic that stuck every card at 5-11%;
  * the choice of skipping / rerolling is an explicit option with its own
    utility, so "conserve gold" is a decision instead of a footnote;
  * every option carries kinds/price/affordable so the HUD can explain it;
  * if no option is clearly better the degenerate rule 60/25/15 is applied.
"""
import math

TIER_NAME = {0: "Bronze", 1: "Silver", 2: "Gold", 3: "Diamond", 4: "Legendary"}
TIER_INT = {"bronze": 0, "silver": 1, "gold": 2, "diamond": 3, "legendary": 4}

CONTEXTS = {
    "shop": 0.18,
    "event": 0.18,
    "levelup": 0.12,
    "combat": 0.10,
}


# ---------------------------------------------------------------- helpers
def _tier(v):
    if isinstance(v, str):
        return TIER_INT.get(v.lower(), 0)
    return int(v or 0)


def _size(v):
    if isinstance(v, str):
        return {"small": 1, "medium": 2, "large": 3}.get(v.lower(), 1)
    return int(v or 1)


def detect_context(state):
    """shop | event | levelup | combat, from what the state actually shows."""
    ctx = (state.get("context") or "").lower()
    if ctx in CONTEXTS:
        return ctx
    if state.get("in_combat") or (state.get("phase") == "combat"):
        return "combat"
    enc = state.get("encounter") or {}
    kind = str(enc.get("kind") or "").lower()
    if "levelup" in kind or "level_up" in kind or enc.get("is_levelup"):
        return "levelup"
    if (state.get("shop") or []) and not enc.get("is_selection"):
        return "shop"
    if state.get("event_options") or enc.get("is_selection") or enc.get("is_choice"):
        return "event"
    return "shop"


def price_of(engine, tid, tier):
    """Estimated shop price: exact (id, tier) -> same id any tier -> tier median."""
    tid = (tid or "").lower()
    prices = getattr(engine, "prices", None) or {}
    by_id, by_tier = prices.get("by_id", {}), prices.get("by_tier", {})
    tname = TIER_NAME.get(tier, "Bronze")
    for t in (tname, "Gold", "Silver", "Bronze", "Diamond", "Legendary"):
        v = by_id.get(f"{tid}|{t}")
        if v:
            return float(v)
    return float(by_tier.get(tname, 5.0) or 5.0)


def softmax_share(options, temperature):
    """Stretch utilities to [0,1] then exp(u/T): keeps the best option dominant
    even when raw utilities are tightly clustered (the old 5-11% bug)."""
    if not options:
        return []
    us = [o.get("util", 0.0) for o in options]
    lo, hi = min(us), max(us)
    if hi - lo < 1e-6:
        return [1.0 / len(options)] * len(options)
    us = [(u - lo) / (hi - lo) for u in us]
    exps = [math.exp(u / max(0.02, temperature)) for u in us]
    tot = sum(exps) or 1.0
    return [e / tot for e in exps]


def largest_remainder(shares):
    """Shares -> integer percentages that sum to exactly 100."""
    raw = [s * 100.0 for s in shares]
    base = [int(math.floor(x)) for x in raw]
    rem = 100 - sum(base)
    order = sorted(range(len(raw)), key=lambda i: raw[i] - base[i], reverse=True)
    for i in order[:max(0, rem)]:
        base[i] += 1
    return base


def degenerate_order(options):
    """Nothing clearly better -> 60/25/15 by utility order (user rule)."""
    order = sorted(range(len(options)), key=lambda i: -options[i]["util"])
    shares = [0.0] * len(options)
    for rank, idx in enumerate(order[:3]):
        shares[idx] = (0.60, 0.25, 0.15)[rank]
    return shares


# ---------------------------------------------------------------- scoring
def score_buy(engine, state, it, phase, target, top_arch, gold, prestige, owned, slot_used, locked):
    cid = it.get("template_id") or it.get("id")
    name = it.get("name") or (engine.catalog.get(cid, {}) or {}).get("name") or cid
    tier = _tier(it.get("tier", 0))
    size = _size(it.get("size", 1))
    price = it.get("price")
    price = float(price) if price is not None else price_of(engine, cid, tier)
    if cid and not engine.card_meta(state["hero"], cid):
        alt = engine.resolve_by_name(name)
        if alt and engine.card_meta(state["hero"], alt):
            cid = alt
    cm = engine.card_meta(state["hero"], cid)
    reasons = []
    if not cm:
        return {"kind": "buy", "template_id": cid, "name": name, "tier": TIER_NAME.get(tier, tier),
                "size": size, "price": price, "util": 0.12, "reasons": [f"十胜样本外（{name}），仅按价格/摆位判断"]}

    hero = state["hero"]
    syn, syn_hits = engine.synergy(hero, cid, owned)
    prior_n = engine.norm_share(hero, cid)
    early = cm.get("early_share", 0.0)
    bridge = cm.get("bridge", 0)
    arch_bonus, arch_note = 0.0, None
    if target:
        if cid in [c["id"] for c in target["core_cards"]]:
            arch_bonus = target["completion"] * 0.5 + 0.35
            arch_note = f"目标原型核心（已 {target['got']}/{target['need']}）"
        else:
            arch_bonus = target["completion"] * 0.15

    if locked and target:
        tempo = 1.0 - min(1.0, max(0, state["day"] - 7) / 8.0)
        util = (0.32 * target["completion"] + 0.25 * syn + 0.22 * prior_n
                + 0.12 * arch_bonus + 0.09 * tempo)
        reasons.append(f"锁定 {engine._arch_name(hero, target)} {target['got']}/{target['need']}")
    else:
        prior_t = min(1.0, early / 0.25)
        util = (0.30 * prior_t + 0.20 * min(1.0, bridge / 2.0) + 0.25 * syn
                + 0.15 * arch_bonus * 2.0 + 0.10 * (1 - tier / 4.0) - 0.08 * (size - 1) / 2.0)
        if prestige <= 4:
            util += 0.06 * prior_t
        reasons.append("过渡期：先能打再谈阵容")

    affordable = price is None or price <= gold
    if not affordable:
        util *= 0.35
        reasons.append(f"买不起：{price:.0f}金 > {gold}金")
    if slot_used + size > 10:
        util -= 0.10
        reasons.append("摆位紧张（10 格）")
    if cm.get("share"):
        reasons.append(f"十胜阵容出现率 {cm['share'] * 100:.1f}%")
    if syn_hits:
        reasons.append(f"与场上 {syn_hits} 件协同")
    if arch_note:
        reasons.append(arch_note)
    return {"kind": "buy", "template_id": cid, "name": name, "tier": TIER_NAME.get(tier, tier),
            "size": size, "price": price, "affordable": affordable,
            "util": max(0.0, min(1.0, util)), "reasons": reasons}


def score_skip(state, gold, affordable_any, ctx, best_util):
    util = 0.20
    reasons = ["跳过：保留金币与摆位"]
    if not affordable_any:
        util += 0.18
        reasons.append("本店没有买得起的选项")
    if best_util is not None and best_util < 0.30:
        util += 0.10
        reasons.append("选项整体偏弱")
    if state["day"] <= 2:
        util += 0.06
        reasons.append("前期少花冤枉钱")
    return {"kind": "skip", "template_id": None, "name": "跳过", "util": min(0.95, util), "reasons": reasons}


def score_reroll(state, gold, reroll_cost, best_util, has_target):
    cost = float(reroll_cost or 1)
    util = 0.16
    reasons = [f"刷新：花费 {cost:.0f}金"]
    if cost > gold:
        return {"kind": "reroll", "template_id": None, "name": "刷新", "util": -0.05,
                "affordable": False, "reasons": ["金币不足以刷新"]}
    if has_target:
        util += 0.10
        reasons.append("锁定后刷核心件")
    if best_util is not None and best_util < 0.32:
        util += 0.12
        reasons.append("当前货架没有强件")
    return {"kind": "reroll", "template_id": None, "name": "刷新", "util": util,
            "cost": cost, "affordable": True, "reasons": reasons}


def score_event(state, opts, prestige, gold):
    out = []
    for pos, o in enumerate(opts):
        name = o.get("name") or o.get("title") or f"选项 {pos + 1}"
        kind = str(o.get("kind") or o.get("type") or "").lower()
        util = 0.40
        reasons = ["事件选项"]
        if "heal" in kind or "rest" in kind or "治疗" in name or "休息" in name:
            util = 0.70 if prestige <= 8 else 0.35
            reasons.append("回血：声望低时优先")
        elif "buy" in kind or "shop" in kind or "购买" in name or "商人" in name:
            util = 0.55 if gold >= 10 else 0.30
            reasons.append("消费换资源" if gold >= 10 else "钱少，别花")
        elif "fight" in kind or "battle" in kind or "战斗" in name:
            util = 0.55
            reasons.append("战斗：可能掉声望也可能拿收益")
        elif "gold" in kind or "coin" in kind or "钱" in name:
            util = 0.60
            reasons.append("白嫖金币")
        out.append({"kind": "event", "template_id": o.get("template_id"), "name": name,
                    "util": util, "reasons": reasons})
    return out


def score_levelup(options, state):
    out = []
    for pos, o in enumerate(options or []):
        name = o.get("name") or f"升级选项 {pos + 1}"
        tag = str(o.get("tag") or o.get("kind") or "").lower()
        util = 0.45
        reasons = ["技能/升级选项"]
        if "hp" in tag or "health" in tag or "生命" in name:
            util = 0.65 if state["prestige"] <= 8 else 0.40
            reasons.append("血量下限")
        if "gold" in tag or "金币" in name:
            util = 0.55
        out.append({"kind": "levelup", "template_id": o.get("template_id"), "name": name,
                    "util": util, "reasons": reasons})
    return out


# ---------------------------------------------------------------- pipeline
def build_options(engine, state):
    hero = state.get("hero") or "Mak"
    day = int(state.get("day") or 1)
    gold = int(state.get("gold") if state.get("gold") is not None else 10)
    prestige = int(state.get("prestige") if state.get("prestige") is not None else 15)
    owned = engine.owned_ids(state)
    arch_rows = engine.archetype_completion(hero, owned)
    top_arch = arch_rows[0] if arch_rows else None
    phase = state.get("phase")
    locked_cluster = state.get("locked_archetype")
    if phase is None:
        phase = "transition" if (day <= 6 and locked_cluster is None) else "locked"
    if locked_cluster is not None:
        phase = "locked"
    target = None
    if locked_cluster is not None:
        target = next((r for r in arch_rows if r["cluster"] == locked_cluster), top_arch)
    elif phase == "locked":
        target = top_arch
    slot_used = sum(_size(it.get("size", 1)) for it in (state.get("board") or []))
    ctx = detect_context(state)

    options = []
    if ctx in ("shop", "combat"):
        for it in (state.get("shop") or [])[:3]:
            options.append(score_buy(engine, state, it, phase, target, top_arch,
                                     gold, prestige, owned, slot_used, locked=(phase == "locked")))
        best = max((o["util"] for o in options if o["affordable"]), default=None)
        options.append(score_skip(state, gold, any(o.get("affordable", True) for o in options), ctx, best))
        if ctx == "shop":
            options.append(score_reroll(state, gold, state.get("reroll_cost"),
                                        best, has_target=target is not None))
    elif ctx == "event":
        options = score_event(state, state.get("event_options") or [], prestige, gold)
        options.append({"kind": "skip", "template_id": None, "name": "跳过", "util": 0.22,
                        "reasons": ["不冒险/不花钱"]})
    elif ctx == "levelup":
        options = score_levelup(state.get("levelup_options") or [], state)
        options.append({"kind": "skip", "template_id": None, "name": "跳过", "util": 0.20,
                        "reasons": ["先不看"]})
    return {"ctx": ctx, "options": options, "phase": phase, "target": target,
            "top_arch": top_arch, "slot_used": slot_used, "hero": hero,
            "day": day, "gold": gold, "prestige": prestige, "owned": owned}


def apply_learning(options, learn):
    """Blend sticky player style into utility: u' = u + beta * prior_of_player_choice."""
    if not learn:
        return options
    beta = float(learn.get("beta", 0.0) or 0.0)
    pref = learn.get("pref") or {}
    for o in options:
        key = o.get("template_id") or o.get("kind")
        p = pref.get(key)
        if p is not None:
            o["util"] = max(-0.2, min(1.2, o["util"] + beta * p))
            o["player_pref"] = round(p, 3)
    return options


def advise(engine, state, learn=None):
    built = build_options(engine, state)
    options = apply_learning(built["options"], learn)
    ctx = built["ctx"]
    T = CONTEXTS.get(ctx, 0.18)
    us = [o.get("util", 0.0) for o in options]
    degenerate = (max(us) - min(us)) < 0.05 if len(us) >= 2 else True
    if degenerate:
        shares = degenerate_order(options)
    else:
        shares = softmax_share(options, T)
    pcts = largest_remainder(shares)

    for i, o in enumerate(options):
        o["share"] = round(shares[i], 4)
        o["pct"] = pcts[i]
        o.pop("util", None) if ctx not in ("levelup",) else None
    options.sort(key=lambda o: -o["share"])
    for rank, o in enumerate(options):
        o["rank"] = rank + 1

    buys = [o for o in options if o["kind"] == "buy"]
    best_buy = max(buys, key=lambda o: o["share"]) if buys else None
    top = options[0] if options else None

    best_util = max((o.get("share", 0) for o in options), default=0)
    verdict = None
    if degenerate:
        verdict = "没有明显更优：按 60/25/15 分配，选你顺手的"
    elif top:
        if top["kind"] == "buy":
            verdict = f"首选 {top['name']}（{top['pct']}%，{top.get('tier', '')}）"
        elif top["kind"] == "skip":
            verdict = "跳过更好：省下金币等关键件"
        elif top["kind"] == "reroll":
            verdict = "刷一下：当前货架偏弱"
        elif top["kind"] in ("event", "levelup"):
            verdict = f"选 {top['name']}（{top['pct']}%）"
    if built["phase"] == "transition" and built["day"] >= 5 and built["top_arch"] and built["top_arch"]["completion"] >= 0.34:
        verdict = (verdict + "；" if verdict else "") + (
            f"换线闸门：{engine._arch_name(built['hero'], built['top_arch'])} 已 "
            f"{built['top_arch']['got']}/{built['top_arch']['need']}，可提前定线")

    budget = None
    if ctx in ("shop", "combat"):
        affordable = [o for o in buys if o.get("affordable")]
        cheapest = min((o["price"] for o in affordable if o.get("price")), default=None)
        reroll_cost = float(state.get("reroll_cost") or 1)
        reserve = reroll_cost + (cheapest or 0)
        enter_ok = built["gold"] >= reserve
        budget = {"reserve": round(reserve, 1), "cheapest": cheapest,
                  "enter_ok": enter_ok,
                  "note": None if enter_ok else "金币不够逛：离开，去白嫖事件攒钱"}

    phase_label = ("过渡 D%d" % built["day"]) if built["phase"] == "transition" else (
        "锁定 " + (engine._arch_name(built["hero"], built["target"]) if built["target"] else "?"))
    gap = 0.0
    if len(options) >= 2:
        gap = options[0]["share"] - options[1]["share"]
    confidence = "high" if gap >= 0.20 else ("medium" if gap >= 0.08 else "low")

    return {
        "hero": built["hero"], "day": built["day"], "hour": state.get("hour"),
        "gold": built["gold"], "prestige": built["prestige"],
        "phase": built["phase"], "phase_label": phase_label,
        "locked_archetype": state.get("locked_archetype"),
        "archetype": ({"cluster": built["target"]["cluster"],
                       "name": engine._arch_name(built["hero"], built["target"]),
                       "got": built["target"]["got"], "need": built["target"]["need"],
                       "completion": round(built["target"]["completion"], 3)}
                      if built["target"] else None),
        "context": ctx, "temperature": T, "normalized": 100, "degenerate": degenerate,
        "top": top, "options": options, "offers": options,
        "confidence": confidence, "verdict": verdict, "budget": budget,
        "slot_used": built["slot_used"],
    }
