import json
import os
import time
from datetime import datetime, timezone

import requests

DRUGS = [
    "metformin",
    "atorvastatin",
    "levothyroxine",
    "lisinopril",
    "amlodipine",
    "metoprolol",
    "albuterol sulfate",
    "losartan",
    "gabapentin",
    "omeprazole",
    "sertraline",
    "rosuvastatin",
    "pantoprazole",
    "escitalopram",
    "amphetamine",
    "hydrochlorothiazide",
    "bupropion",
    "fluoxetine",
    "semaglutide",
    "montelukast",
    "trazodone",
    "simvastatin",
    "amoxicillin",
    "tamsulosin",
    "hydrocodone",
    "fluticasone",
    "meloxicam",
    "apixaban",
    "furosemide",
    "insulin glargine",
    "duloxetine",
    "ibuprofen",
    "famotidine",
    "empagliflozin",
    "carvedilol",
    "tramadol",
    "alprazolam",
    "prednisone",
    "hydroxyzine",
    "buspirone",
    "clopidogrel",
    "glipizide",
    "citalopram",
    "potassium chloride",
    "allopurinol",
    "aspirin",
    "cyclobenzaprine",
    "ergocalciferol",
    "oxycodone",
    "methylphenidate",
    "venlafaxine",
    "spironolactone",
    "ondansetron",
    "zolpidem",
    "cetirizine",
    "estradiol",
    "pravastatin",
    "lamotrigine",
    "quetiapine",
    "clonazepam",
    "dulaglutide",
    "azithromycin",
    "amoxicillin and clavulanate",
    "latanoprost",
    "cholecalciferol",
    "propranolol",
    "ezetimibe",
    "topiramate",
    "paroxetine",
    "diclofenac",
    "budesonide",
    "atenolol",
    "lisdexamfetamine",
    "doxycycline",
    "pregabalin",
    "glimepiride",
    "tizanidine",
    "clonidine",
    "fenofibrate",
    "insulin lispro",
    "valsartan",
    "cephalexin",
    "baclofen",
    "rivaroxaban",
    "amitriptyline",
    "finasteride",
    "dapagliflozin",
    "aripiprazole",
    "olmesartan",
    "oxybutynin",
    "tirzepatide",
    "lorazepam",
    "sumatriptan",
    "naproxen",
    "celecoxib",
    "warfarin",
    "bupivacaine hydrochloride",
    "lidocaine hydrochloride",
    "cisplatin",
    "methotrexate",
]

FEEDS = {
    "shortage": ("shortages.json", "generic_name",
                 ["company_name", "presentation", "status", "update_date"]),
    "recall": ("enforcement.json", "product_description",
               ["recall_number", "recall_initiation_date", "classification",
                "status", "reason_for_recall", "product_description"]),
}


def load(path, default):
    if os.path.exists(path):
        with open(path) as f:
            return json.load(f)
    return default


def fetch(feed, field, drug, labels):
    rows, skip = [], 0
    while True:
        r = requests.get("https://api.fda.gov/drug/" + feed,
                         params={"search": f'{field}:"{drug}"',
                                 "limit": 1000, "skip": skip},
                         timeout=30)
        if r.status_code == 404:  # nothing found
            break
        r.raise_for_status()
        data = r.json()
        rows += [{k: x.get(k, "?") for k in labels} for x in data["results"]]
        skip += 1000
        if skip >= data["meta"]["results"]["total"]:
            break
    return sorted({json.dumps(row, sort_keys=True) for row in rows})


now = datetime.now(timezone.utc).isoformat(timespec="seconds")
state = load("state.json", {})
changes = load("feed.json", {}).get("changes", [])
failed = []

for drug in DRUGS:
    for kind, (feed, field, labels) in FEEDS.items():
        key = f"{drug}|{kind}"
        time.sleep(1)  # go easy on the FDA's free service
        try:
            rows = fetch(feed, field, drug, labels)
        except Exception as error:
            print("Check failed:", key, error)
            failed.append(key)
            continue
        if key in state:
            for label, items in (("added", set(rows) - set(state[key])),
                                 ("removed", set(state[key]) - set(rows))):
                for item in sorted(items):
                    changes.insert(0, {"seen": now, "drug": drug, "type": kind,
                                       "change": label, "record": json.loads(item)})
        state[key] = rows

with open("state.json", "w") as f:
    json.dump(state, f)

with open("feed.json", "w") as f:
    json.dump({
        "last_checked": now,
        "failed_checks": failed,
        "drugs": DRUGS,
        "source": "openFDA (api.fda.gov)",
        "notice": "Test feed. May be incomplete or late. Not for medical "
                  "decisions. Confirm with FDA.",
        "changes": changes[:500],
    }, f, indent=2)

print("Done. Changes on file:", len(changes[:500]))
