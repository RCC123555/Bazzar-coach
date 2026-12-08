import json
B=json.load(open(r"D:\steam\steamapps\common\The Bazaar\BazaarPlusPlusV6\builds.json",encoding="utf-8"))
print(json.dumps(B["schemas"],ensure_ascii=False)[:1200])
h=B["heroes"]["Mak"]
print("card_index",type(h["card_index"]),len(h["card_index"]),h["card_index"][:5])
print("global cards",len(B["cards"]),B["cards"][h["card_index"][180]])
print("window",B["window"]); print("enchantments",len(B["enchantments"]),B["enchantments"][:3])
print("heroes",list(B["heroes"].keys()))
