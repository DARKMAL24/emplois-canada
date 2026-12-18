"""Collecte des offres d'emploi pour travailleurs étrangers -> jobs.json
Sources : Guichet-Emplois (CSV à configurer), liste EIMT (open.canada.ca), Adzuna (API).
Usage : python fetch_jobs.py
"""
import csv, io, json, os, re, sys, unicodedata, urllib.parse, urllib.request
from datetime import datetime, timezone

# ---------- CONFIG : à remplir ----------
# URL directe du fichier CSV (clic droit > copier le lien sur la page du jeu de données, open.canada.ca)
JOBBANK_CSV_URL = os.environ.get("JOBBANK_CSV_URL", "")
EIMT_CSV_URL = os.environ.get("EIMT_CSV_URL", "")
# Noms de colonnes de VOS fichiers (à ajuster après avoir ouvert les CSV)
JOBBANK_COLS = {"title": "Title", "employer": "Employer", "city": "City",
                "province": "Province", "salary": "Salary", "url": "URL", "desc": "Description"}
EIMT_COLS = {"employer": "Employer"}
ADZUNA_ID = os.environ.get("ADZUNA_APP_ID", "")
ADZUNA_KEY = os.environ.get("ADZUNA_APP_KEY", "")
ADZUNA_QUERIES = ["LMIA", "EIMT", "visa sponsorship", "travailleurs étrangers", "foreign workers"]
# ----------------------------------------

KEYWORDS = ["lmia", "eimt", "foreign worker", "travailleur étranger", "travailleurs étrangers",
            "visa sponsorship", "work permit", "permis de travail", "relocation", "relocalisation"]
DOMAINS = {
    "Santé": ["nurse", "infirm", "préposé", "health", "santé", "pharmac"],
    "Construction et métiers": ["electric", "électric", "weld", "soud", "plomb", "carpent", "construction", "mécanic"],
    "Transport et logistique": ["driver", "camion", "chauffeur", "logistic", "warehouse", "entrepôt"],
    "Restauration et hôtellerie": ["cook", "cuisin", "restaurant", "hotel", "hôtel", "serveu"],
    "Agriculture et transformation": ["farm", "agricol", "plant", "meat", "food process", "transformation"],
    "Technologies de l'information": ["developer", "développeur", "software", "it ", "data", "informatique"],
    "Services à la clientèle": ["customer", "clientèle", "call cent", "support"],
    "Finance et administration": ["account", "comptab", "admin", "finance", "bookkeep"],
}

def norm(s):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9 ]", "", s).strip()

def fmt_num(n):
    return f"{int(n):,}".replace(",", " ")

def fmt_date(iso_str):
    if not iso_str:
        return ""
    return iso_str[:10]  # Garde AAAA-MM-JJ

def get(url, headers=None):
    req = urllib.request.Request(url, headers={"User-Agent": "emplois-etrangers-bot/1.0", **(headers or {})})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()

def read_csv(url):
    raw = get(url)
    text = raw.decode("utf-8-sig", errors="replace")
    return list(csv.DictReader(io.StringIO(text)))

def guess_domain(text):
    t = (text or "").lower()
    for d, kws in DOMAINS.items():
        if any(k in t for k in kws):
            return d
    return "Autre"

def matched_keyword(text):
    t = (text or "").lower()
    for k in KEYWORDS:
        if k in t:
            return k
    return ""

def load_eimt():
    if not EIMT_CSV_URL:
        print("EIMT_CSV_URL vide : liste EIMT ignorée", file=sys.stderr); return set()
    col = EIMT_COLS["employer"]
    return {norm(r.get(col, "")) for r in read_csv(EIMT_CSV_URL) if r.get(col)}

def from_jobbank(eimt):
    if not JOBBANK_CSV_URL:
        print("JOBBANK_CSV_URL vide : Guichet-Emplois ignoré", file=sys.stderr); return []
    c, out = JOBBANK_COLS, []
    for i, r in enumerate(read_csv(JOBBANK_CSV_URL)):
        text = " ".join([r.get(c["title"], ""), r.get(c["desc"], "")])
        emp = r.get(c["employer"], "")
        is_eimt = norm(emp) in eimt
        kw = matched_keyword(text)
        if not (is_eimt or kw):
            continue
        out.append({"id": f"jb-{i}", "title": r.get(c["title"], ""), "employer": emp,
                    "domain": guess_domain(text), "province": r.get(c["province"], ""),
                    "city": r.get(c["city"], ""), "salary": r.get(c["salary"], ""),
                    "url": r.get(c["url"], ""), "eimt_employer": is_eimt,
                    "keyword": kw or ("Employeur EIMT" if is_eimt else ""),
                    "date": "", "source": "Guichet-Emplois"})
    return out

def from_adzuna(eimt):
    if not (ADZUNA_ID and ADZUNA_KEY):
        print("Clés Adzuna absentes : Adzuna ignoré", file=sys.stderr); return []
    out = []
    for q in ADZUNA_QUERIES:
        qs = urllib.parse.urlencode({"app_id": ADZUNA_ID, "app_key": ADZUNA_KEY,
                                     "what": q, "results_per_page": 50})
        data = json.loads(get(f"https://api.adzuna.com/v1/api/jobs/ca/search/1?{qs}"))
        for r in data.get("results", []):
            emp = (r.get("company") or {}).get("display_name", "")
            loc = (r.get("location") or {}).get("area", [])
            sal = ""
            if r.get("salary_min"):
                smin = fmt_num(r["salary_min"])
                smax = fmt_num(r.get("salary_max") or r["salary_min"])
                sal = f"{smin}–{smax} $/an" if smin != smax else f"{smin} $/an"
            text = r.get("title", "") + " " + r.get("description", "")
            kw = matched_keyword(text) or q
            out.append({"id": f"az-{r.get('id')}", "title": r.get("title", ""), "employer": emp,
                        "domain": guess_domain(text),
                        "province": loc[1] if len(loc) > 1 else "", "city": loc[-1] if loc else "",
                        "salary": sal, "url": r.get("redirect_url", ""),
                        "eimt_employer": norm(emp) in eimt,
                        "keyword": kw,
                        "date": fmt_date(r.get("created", "")),
                        "source": "Adzuna"})
    return out

def main():
    eimt = load_eimt()
    jobs = from_jobbank(eimt) + from_adzuna(eimt)
    seen, unique = set(), []
    for j in jobs:
        key = (norm(j["title"]), norm(j["employer"]), norm(j["city"]))
        if key not in seen:
            seen.add(key); unique.append(j)
    # Tri : les offres les plus récentes en premier
    unique.sort(key=lambda j: j.get("date") or "", reverse=True)
    with open("jobs.json", "w", encoding="utf-8") as f:
        json.dump({"updated": datetime.now(timezone.utc).isoformat(), "jobs": unique},
                  f, ensure_ascii=False, indent=1)
    print(f"{len(unique)} offres écrites dans jobs.json")

if __name__ == "__main__":
    main()
