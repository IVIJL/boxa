"""How many files of one client the other one does not have.  missing.py LAB"""
import json
import sys
from pathlib import Path

lab = Path(sys.argv[1])
selection = json.loads((lab / "selection.json").read_text())
clients = {}
for slot, name in selection.items():
    if slot == "schema":
        continue
    pair = json.loads((lab / "pairs" / name / "pair.json").read_text())
    folder = lab / pair["runtime"] / "client" if pair["origin"] == "compiled-lab" else lab / "pairs" / name / "client"
    clients[pair["origin"]] = {str(path.relative_to(folder)) for path in folder.rglob("*") if path.is_file()}
for origin, files in clients.items():
    other = next(value for key, value in clients.items() if key != origin)
    gone = sorted(files - other)
    print(f"{origin}: {len(files)} files, {len(gone)} not in the other client, {sum(path.endswith('.js') for path in gone)} of them scripts")
