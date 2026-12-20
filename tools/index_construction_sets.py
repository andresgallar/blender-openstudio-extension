"""Add what each library construction set contains to the libraries' .json index.

The Inspector uses it to show the construction a surface inherits. Run with Blender's
Python and the OpenStudio SDK on the path, from the repository root:

    blender --background --factory-startup --python-use-system-env \\
        --python tools/index_construction_sets.py
"""

import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import openstudio  # noqa: E402

from src.core.constructions import set_contents  # noqa: E402

LIB = os.path.join(ROOT, "src", "libraries")
for fn in sorted(os.listdir(LIB)):
    if not fn.endswith(".json"):
        continue
    path = os.path.join(LIB, fn)
    with open(path, encoding="utf-8") as fh:
        index = json.load(fh)
    model = openstudio.model.Model.load(openstudio.path(path[:-5] + ".osm")).get()
    for item in index["construction_sets"]:
        cs = model.getDefaultConstructionSetByName(item["name"])
        item["constructions"] = set_contents(cs.get()) if cs.is_initialized() else {}
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(index, fh, indent=2)
        fh.write("\n")
    print(f"{fn}: {len(index['construction_sets'])} construction sets indexed")
