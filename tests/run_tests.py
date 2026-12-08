"""BazaarCoach v0.3 单元测试（无第三方依赖，直接 python tests/run_tests.py）。"""
import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "engine"))

import decision  # noqa: E402
import learning as learn_mod  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    if cond:
        print(f"PASS  {name}")
    else:
        FAILS.append(name)
        print(f"FAIL  {name}  {extra}")


class StubEngine:
    """最小引擎桩：只提供 decision 需要的字典。"""

    def __init__(self):
        self.data_dir = os.path.join(ROOT, "data")
        self.prices = {"by_id": {"t1": {1: 5, 2: 10}}, "by_tier": {1: 3, 2: 9}}
        self.meta = {"hero": "Mak"}
        self.prior = {"t1": 0.3, "t2": 0.15}
        self.tier = {"t1": 1, "t2": 2}
        self.tier_num = {"t1": 1, "t2": 2}
        self.size = {"t1": 1, "t2": 2}
        self.tempo = {"t1": 1.0, "t2": 1.0}
        self.synergy = {"t1": 0.0, "t2": 0.0}
        self.target = []
        self.cards = {
            "t1": {"id": "t1", "name": "Test Sword", "tier": "Bronze", "size": 1, "heroes": ["Mak"], "type": "Item"},
            "t2": {"id": "t2", "name": "Test Shield", "tier": "Bronze", "size": 2, "heroes": ["Mak"], "type": "Item"},
        }
        self.archetypes = [{"name": "cluster-0", "core": [], "share": 0.0, "size": 8}]
        self.work = {}

    def name(self, tid):
        return self.cards.get(tid, {}).get("name", tid)

    def prior_for(self, tid):
        return self.prior.get(tid)

    def size_of(self, tid):
        return self.cards.get(tid, {}).get("size", 1) or 1

    def tier_of(self, tid):
        return self.cards.get(tid, {}).get("tier")

    def tier_num_of(self, tid):
        return self.tier_num.get(tid)

    def tempo_for(self, tid, day=None):
        return self.tempo.get(tid)


def state_shop(gold=20, prestige=15, day=3):
    return {
        "hero": "Mak",
        "day": day,
        "hour": 1,
        "gold": gold,
        "prestige": prestige,
        "context": "shop",
        "board": [],
        "shop": [
            {"template_id": "t1", "name": "Test Sword", "pos": 0},
            {"template_id": "t2", "name": "Test Shield", "pos": 1},
            {"template_id": "t1", "name": "Test Sword", "pos": 2},
        ],
    }


def test_share_norm():
    eng = StubEngine()
    adv = decision.advise(eng, state_shop())
    opts = adv["options"]
    check("sum(share)==100", sum(o["share"] for o in opts) == 100, str([o["share"] for o in opts]))
    check("context=shop", adv["context"] == "shop", adv["context"])
    check("has reroll+skip", any(o["kind"] == "reroll" for o in opts) and any(o["kind"] == "skip" for o in opts))
    check("top is chosen", adv["top"]["share"] == max(o["share"] for o in opts))
    # 第一名必须显著高于均分（旧版 5%/11% 卡死的回归测试）
    check("top share > 25", adv["top"]["share"] > 25, str(adv["top"]))


def test_degenerate():
    eng = StubEngine()
    eng.prior = {"t1": 0.9, "t2": 0.05}
    st = state_shop()
    st["shop"] = [{"template_id": "t1"}, {"template_id": "t1"}, {"template_id": "t1"}]
    adv = decision.advise(eng, st)
    shares = sorted((o["share"] for o in adv["options"] if o["kind"] == "buy"), reverse=True)
    check("degenerate fallback 60/25/15", shares[:3] == [60, 25, 15], str(shares))


def test_context():
    for ctx, expect in [("shop", "shop"), ("event", "event"), ("levelup", "levelup")]:
        eng = StubEngine()
        st = state_shop()
        st["context"] = ctx
        check(f"context detect {ctx}", decision.detect_context(st) == expect, decision.detect_context(st))
    eng = StubEngine()
    st = state_shop()
    st["context"] = "combat"
    check("context combat", decision.detect_context(st) == "combat")


def test_budget():
    eng = StubEngine()
    poor = decision.advise(eng, state_shop(gold=1))
    check("poor budget blocks shop", poor["budget"]["enter_ok"] is False, str(poor["budget"]))
    check("poor reroll skip too", any(o["kind"] == "reroll" and o["share"] == 0 for o in poor["options"]))
    rich = decision.advise(eng, state_shop(gold=30))
    check("rich can afford", any(o["affordable"] for o in rich["offers"]))


def test_price_fallback():
    eng = StubEngine()
    check("price id|tier", decision.price_of(eng, "t1", 2) == 10)
    check("price tier fallback", decision.price_of(eng, "t2", 3) == 9 or decision.price_of(eng, "t2", 2) == 10)


def test_learning():
    tmp = tempfile.mkdtemp()
    L = learn_mod.Learning(tmp, os.path.join(ROOT, "data"), bpp_db=os.path.join(ROOT, "data", "bazaarplusplus.db"))
    check("fresh beta=0.50", L.beta == 0.5, str(L.beta))
    L.baseline_runs = L.runs + 10  # 模拟已打 10 局
    check("beta 10 runs = 0.30", learn_mod.Learning.beta_for(10) == 0.3)
    check("beta 20 runs = 0.0", learn_mod.Learning.beta_for(20) == 0.0)
    eng = StubEngine()
    st = state_shop()
    adv = decision.advise(eng, st)
    L.record_offered(st, adv, "dec-1")
    prev = dict(st)
    cur = dict(st)
    cur["board"] = [{"template_id": "t1", "name": "Test Sword"}]
    L.observe(prev, cur, adv)
    pref, n = L.pref_for("hero:Mak", "card:t1")
    check("choice recorded", n == 1, str((pref, n)))
    check("pref > 0 for bought card", pref > 0, str(pref))
    pref2, _ = L.pref_for("hero:Mak", "card:t2")
    check("pref <= 0 for unbought", pref2 <= 0, str(pref2))
    state = json.load(open(os.path.join(tmp, "state.json"), "r", encoding="utf-8"))
    check("weights state saved", state["runs"] == 0 and "orig" in state, str(state)[:120])


def test_advice_shape():
    eng = StubEngine()
    adv = decision.advise(eng, state_shop())
    for k in ("phase_label", "phase", "context", "confidence", "verdict", "options", "offers",
              "normalized", "degenerate", "budget"):
        check(f"advice field {k}", k in adv)
    check("normalized==100", adv["normalized"] == 100)
    check("confidence known", adv["confidence"] in ("high", "medium", "low"))


def main():
    for fn in [test_share_norm, test_degenerate, test_context, test_budget, test_price_fallback,
               test_learning, test_advice_shape]:
        try:
            fn()
        except Exception as e:  # noqa: BLE001
            FAILS.append(fn.__name__ + " raised")
            print(f"FAIL  {fn.__name__} raised: {type(e).__name__}: {e}")
    print("\n" + ("ALL PASS" if not FAILS else f"{len(FAILS)} FAILED: {FAILS}"))
    sys.exit(0 if not FAILS else 1)


if __name__ == "__main__":
    main()
