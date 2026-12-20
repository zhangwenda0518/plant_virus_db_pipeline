"""Keep the historical record registry independent of the strict coverage matrix."""

import json


def catalog(data):
    strict = json.loads((data / "virus_directory.json").read_bytes())["species"]
    registry = json.loads((data / "virus_pages/index.json").read_bytes())["entities"]
    path = data / "virus_pages/history/supplement.json"
    if path.exists():
        registry.extend(json.loads(path.read_bytes()))
    known = {r["name"] for r in strict}
    ids = {}
    for e in registry:
        name = e["i"] or e["n"]
        if not name or e["s"] in ids:
            raise ValueError(e["s"])
        ids[e["s"]] = name
        if name not in known:
            strict.append(dict(name=name, family=e.get("f", ""), aliases=[], url=""))
            known.add(name)
    return strict, registry
