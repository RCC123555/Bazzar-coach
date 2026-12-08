import sqlite3,json
con=sqlite3.connect(r"D:\steam\steamapps\common\The Bazaar\BazaarPlusPlusV6\bazaarplusplus.db")
r=con.execute("select battle_id,player_hand_json from battle_snapshots limit 1").fetchone()
h=json.loads(r[1]); print("keys",list(h.keys())); 
import itertools
for k,v in h.items():
    print(k, type(v).__name__, (len(v) if hasattr(v,'__len__') else v))
print(json.dumps(h,ensure_ascii=False)[:800])
cols=[x[1] for x in con.execute("pragma table_info(battles)")]
print(cols)
