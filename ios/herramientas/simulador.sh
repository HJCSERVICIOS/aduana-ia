#!/usr/bin/env bash
# Elige el primer iPhone simulado disponible y escribe su id. Lo usa el robot de GitHub.
set -euo pipefail
xcrun simctl list devices available -j \
  | python3 -c 'import json,sys
d=json.load(sys.stdin)["devices"]
ios=[(k,v) for k,v in d.items() if "iOS" in k]
ios.sort(key=lambda kv: [int(x) for x in kv[0].split("iOS-")[-1].split("-")], reverse=True)
for _,devs in ios:
    for x in devs:
        if x["name"].startswith("iPhone") and "Pro Max" in x["name"]:
            print(x["udid"]); sys.exit()
for _,devs in ios:
    for x in devs:
        if x["name"].startswith("iPhone"):
            print(x["udid"]); sys.exit()
sys.exit("No hay iPhone simulado")'
