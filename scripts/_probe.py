import json,io,zipfile,sqlite3,os
G=r"D:\steam\steamapps\common\The Bazaar\TheBazaar_Data\StreamingAssets\GameData.db.zip"
z=zipfile.ZipFile(G); name=[n for n in z.namelist() if n.endswith("GameData.db")][0]
db=z.read(name)
c=sqlite3.connect(":memory:"); c.deserialize(db)
ids=[r[0] for r in c.execute("select Id from cards")]
print("cards",len(ids),ids[:2])
B=json.load(open(r"D:\steam\steamapps\common\The Bazaar\BazaarPlusPlusV6\builds.json",encoding="utf-8"))
print("top keys",list(B.keys()))
h=B["heroes"]["Mak"]
print("hero keys",list(h.keys()))
b=h["builds"][0]
print("build[0] len",len(b),"types",[type(x).__name__ for x in b])
print("refs0",b[0][:5]); print("layout0",b[1][:3] if b[1] else b[1]); print("stats0",b[2])
print("cards top",B["cards"][:3] if isinstance(B["cards"],list) else B["cards"])
# does build ref point to hero cards list?
refs=b[0]
first_ref=refs[0]
print("ref type",type(first_ref),first_ref)
for k in range(len(b[0][:1])):
    print("ref",b[0][0])
print("hero cards len",len(h.get("cards",[])), h.get("cards",[])[:2])
