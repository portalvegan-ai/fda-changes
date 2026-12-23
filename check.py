import json
import os
import time
from datetime import datetime, timezone

import requests

CATEGORIES = {
    "Diabetes and weight": "metformin,semaglutide,insulin glargine,empagliflozin,glipizide,dulaglutide,insulin lispro,glimepiride,dapagliflozin,tirzepatide",
    "Heart and blood pressure": "lisinopril,amlodipine,metoprolol,losartan,hydrochlorothiazide,furosemide,carvedilol,spironolactone,propranolol,atenolol,clonidine,valsartan,olmesartan",
    "Cholesterol": "atorvastatin,rosuvastatin,simvastatin,pravastatin,ezetimibe,fenofibrate",
    "Blood thinners and antiplatelets": "apixaban,clopidogrel,aspirin,rivaroxaban,warfarin",
    "Mental health and sleep": "sertraline,escitalopram,bupropion,fluoxetine,trazodone,duloxetine,alprazolam,hydroxyzine,buspirone,citalopram,venlafaxine,zolpidem,quetiapine,clonazepam,paroxetine,amitriptyline,aripiprazole,lorazepam",
    "ADHD": "amphetamine,methylphenidate,lisdexamfetamine",
    "Pain, inflammation and migraine": "hydrocodone,meloxicam,ibuprofen,tramadol,cyclobenzaprine,oxycodone,diclofenac,tizanidine,baclofen,naproxen,celecoxib,sumatriptan",
    "Seizure and nerve": "gabapentin,lamotrigine,topiramate,pregabalin",
    "Breathing and allergy": "albuterol sulfate,montelukast,fluticasone,cetirizine,budesonide",
    "Stomach and nausea": "omeprazole,pantoprazole,famotidine,ondansetron",
    "Antibiotics": "amoxicillin,azithromycin,amoxicillin and clavulanate,doxycycline,cephalexin",
    "Hormones and steroids": "levothyroxine,prednisone,estradiol",
    "Urology and prostate": "tamsulosin,oxybutynin,finasteride",
    "Vitamins and minerals": "potassium chloride,ergocalciferol,cholecalciferol",
    "Anesthetics": "bupivacaine hydrochloride,lidocaine hydrochloride",
    "Cancer and immune": "cisplatin,methotrexate",
    "Other": "allopurinol,latanoprost",
}
CATEGORY = {d: c for c, names in CATEGORIES.items() for d in names.split(",")}
VERSION = 3


def fetch(feed, search=None):
    rows, skip = [], 0
    while True:
        params = {"limit": 1000, "skip": skip}
        if search:
            params["search"] = search
        r = requests.get("https://api.fda.gov/drug/" + feed,
                         params=params, timeout=60)
        r.raise_for_status()  # on any failure, stop and keep yesterday's feed
        data = r.json()
        rows += data["results"]
        skip += 1000
        if skip >= data["meta"]["results"]["total"]:
            return rows
        time.sleep(1)


def load(path, default):
    if os.path.exists(path):
        with open(path) as f:
            return json.load(f)
    return default


def pick(x, fields):
    return {k: x.get(k, "?") for k in fields.split()}


drugs, current = {}, {}


def add(kind, name, record, fda_category):
    name = name.strip().lower()
    category = CATEGORY.get(name) or fda_category or "Not categorized"
    entry = drugs.setdefault(name, {"category": category,
                                    "shortages": [], "ongoing_recalls": []})
    if fda_category and entry["category"] == "Not categorized":
        entry["category"] = fda_category
    entry["shortages" if kind == "shortage" else "ongoing_recalls"].append(record)
    current[json.dumps([name, kind, record], sort_keys=True)] = entry


for x in fetch("shortages.json"):
    record = pick(x, "company_name presentation package_ndc dosage_form status "
                     "availability shortage_reason related_info "
                     "initial_posting_date update_date")
    add("shortage", x.get("generic_name", "unknown"), record,
        (x.get("therapeutic_category") or [None])[0])

for x in fetch("enforcement.json", 'status:"Ongoing"'):
    record = pick(x, "recall_number recalling_firm product_description "
                     "reason_for_recall classification recall_initiation_date "
                     "code_info distribution_pattern")
    names = x.get("openfda", {}).get("generic_name")
    add("recall", names[0] if names else "unmatched recalls", record, None)

now = datetime.now(timezone.utc).isoformat(timespec="seconds")
state = load("state.json", {})
changes = load("feed.json", {}).get("changes", [])
if state.get("version") != VERSION:  # new design: start fresh
    changes = []
else:
    old = set(state["rows"])
    for label, rows in (("added", set(current) - old),
                        ("removed", old - set(current))):
        for row in sorted(rows):
            name, kind, record = json.loads(row)
            changes.insert(0, {"seen": now, "drug": name, "type": kind,
                               "change": label, "record": record})

with open("state.json", "w") as f:
    json.dump({"version": VERSION, "rows": sorted(current)}, f)

# added after comparing, so a new day alone is not a "change"
for entry in drugs.values():
    for row in entry["shortages"]:
        row["days_since_first_posted"] = None
        if row["status"] == "Current":
            try:
                start = datetime.strptime(row["initial_posting_date"], "%m/%d/%Y")
                row["days_since_first_posted"] = (datetime.now() - start).days
            except ValueError:
                pass

categories = {}
for name, entry in sorted(drugs.items()):
    categories.setdefault(entry.pop("category"), {})[name] = entry

count = len(drugs) - ("unmatched recalls" in drugs)
with open("feed.json", "w") as f:
    json.dump({"last_checked": now, "drug_count": count,
               "source": "openFDA (api.fda.gov)",
               "notice": "Test feed. May be incomplete or late. Not for "
                         "medical decisions. Confirm with FDA.",
               "categories": categories, "changes": changes[:500]}, f)

print("Done. Drugs:", count, "Changes on file:", len(changes[:500]))
