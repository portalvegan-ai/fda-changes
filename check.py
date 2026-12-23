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

MERGE = {
    "Anesthetics": "Anesthesia", "Antibiotics": "Anti-Infective",
    "Heart and blood pressure": "Cardiovascular", "Cholesterol": "Cardiovascular",
    "Blood thinners and antiplatelets": "Hematology",
    "Cancer and immune": "Oncology", "Diabetes and weight": "Endocrinology/Metabolism",
    "Hormones and steroids": "Endocrinology/Metabolism",
    "Mental health and sleep": "Psychiatry", "ADHD": "Psychiatry",
    "Seizure and nerve": "Neurology", "Stomach and nausea": "Gastroenterology",
    "Breathing and allergy": "Pulmonary/Allergy",
    "Pain, inflammation and migraine": "Analgesia/Addiction",
    "Urology and prostate": "Urology",
    "Not categorized": "Recall only, not yet categorized",
}
categories = {}
for name, entry in sorted(drugs.items()):
    category = entry.pop("category")
    categories.setdefault(MERGE.get(category, category), {})[name] = entry

count = len(drugs) - ("unmatched recalls" in drugs)
with open("feed.json", "w") as f:
    json.dump({"last_checked": now, "drug_count": count,
               "source": "openFDA (api.fda.gov)",
               "notice": "Test feed. May be incomplete or late. Not for "
                         "medical decisions. Confirm with FDA.",
               "categories": categories, "changes": changes[:500]}, f)

print("Done. Drugs:", count, "Changes on file:", len(changes[:500]))

# ---- free preview page for people (a summary and a small sample only) ----
from html import escape

totals, sample = [], []
for category, group in sorted(categories.items()):
    totals.append((category, len(group)))
    for name, entry in group.items():
        for row in entry["shortages"]:
            if row["status"] == "Current" and len(sample) < 8 \
                    and category not in [s[1] for s in sample]:
                sample.append((name, category, row["days_since_first_posted"]))
                break


def table(head, rows):
    cells = lambda tag, row: "".join(f"<{tag}>{escape(str(v))}</{tag}>" for v in row)
    return ("<div class=box><table><tr>" + cells("th", head) + "</tr>"
            + "".join("<tr>" + cells("td", r) + "</tr>" for r in rows)
            + "</table></div>")


page = f"""<!doctype html><html lang=en><meta charset=utf-8>
<meta name=viewport content="width=device-width, initial-scale=1">
<title>FDA shortage and recall feed</title>
<style>
:root{{color-scheme:light dark}}
body{{font-family:system-ui,sans-serif;max-width:46rem;margin:auto;padding:1.5rem;line-height:1.5}}
.big{{font-size:3rem;font-weight:700;color:#0a7d6c;margin:0}}
.box{{overflow-x:auto}}table{{border-collapse:collapse;width:100%}}
th,td{{text-align:left;padding:.45rem .6rem;border-bottom:1px solid #8884}}
</style>
<h1>FDA drug shortage and recall feed</h1>
<p class=big>{count}</p><p>drug listings, checked {escape(now[:10])} (UTC)</p>
<p>Full data for software and AI agents: <a href="/changes">/changes</a> (paid, test mode).</p>
<h2>Sample of current shortages</h2>
{table(["Drug", "Category", "Days listed"], [(n, c, d if d is not None else "?") for n, c, d in sample])}
<h2>Listings by category</h2>
{table(["Category", "Listings"], sorted(totals, key=lambda t: -t[1]))}
<p><small>Source: openFDA. Test service; may be incomplete or late.
Not for medical decisions. Confirm with FDA.</small></p>
</html>"""

with open("preview.html", "w") as f:
    f.write(page)

# ---- small files, so one lookup doesn't need the whole feed ----
import re
import shutil

shutil.rmtree("drugs", ignore_errors=True)
os.makedirs("drugs")
for category, group in categories.items():
    for name, entry in group.items():
        slug = re.sub(r"[^a-z0-9]+", "-", name).strip("-")[:100]
        with open(f"drugs/{slug}.json", "w") as f:
            json.dump({"drug": name, "category": category,
                       "last_checked": now, **entry}, f)

with open("updates.json", "w") as f:
    json.dump({"last_checked": now, "changes": changes[:500]}, f)
