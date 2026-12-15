from huggingface_hub import HfApi
api = HfApi()
L = dict(es="spa es", fr="fra fr", de="deu de", it="ita it", nl="nld nl", pl="pol pl", ro="ron ro", uk="ukr uk", ru="rus ru", sv="swe sv")
names = {m.id.split("/")[1]: m for m in api.list_models(author="Helsinki-NLP", search="opus-mt", limit=3000)}
print(len(names), "models")
for c in L:
    pick = [n for n in (f"opus-mt-tc-big-en-{c}", f"opus-mt-en-{c}", f"opus-mt-tc-big-{c}-en", f"opus-mt-{c}-en") if n in names]
    for n in pick:
        i = api.model_info("Helsinki-NLP/" + n, files_metadata=True)
        files = {s.rfilename: round((s.size or 0) / 1e6) for s in i.siblings if s.rfilename.endswith((".bin", ".safetensors", ".h5"))}
        print(c, n, (i.card_data or {}).get("license"), files)
print([n for n in names if n.startswith("opus-mt-tc-big") and ("-en" in n)])
print([n for n in names if n.startswith("opus-mt-tc-bible-big")][:80])
