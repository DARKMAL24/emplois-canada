"""Collecte des offres d'emploi pour travailleurs étrangers -> jobs.json
Sources : Guichet-Emplois (API Open Canada automatique), liste EIMT (employeurs_eimt.json), Adzuna (API).
Usage : python fetch_jobs.py
"""
import csv, io, json, os, re, sys, unicodedata, urllib.parse, urllib.request
from datetime import datetime, timezone

# ---------- CONFIG ----------
JOBBANK_RESOURCE_ID = "a30d69fc-0b42-4ec1-8513-944ca3ee38a3"
JOBBANK_CSV_URL = os.environ.get("JOBBANK_CSV_URL", "")

JOBBANK_COL_ALIASES = {
    "id": ["i_d_w_i_c_lieu_emploi", "i_d_w_i_c", "id"],
    "title": ["appellation_affichee_sur_source", "appellation_d_emploi", "title", "titre"],
    "employer": ["employeur", "employer", "agence_de_placement"],
    "city": ["ville", "lieu_de_travail", "city"],
    "province": ["provinces_territoires", "province", "province_territory"],
    "salary_min": ["salaire_minimum", "salary_min"],
    "salary_max": ["salaire_maximum", "salary_max"],
    "salary_raw": ["rmunration", "remuneration", "salaire_par", "salary"],
    "date": ["date_initiale_affichage_de_l_offre_d_emploi", "date_initiale_de_laffichage_de_loffre_demploi", "date"],
    "cnp": ["code_cnp_21_nom", "code_cnp_2021_nom", "code_cnp_2016_nom", "nom_code_cnp_2021"],
    "url": ["url", "lien", "link"],
}

ADZUNA_ID = os.environ.get("ADZUNA_APP_ID", "")
ADZUNA_KEY = os.environ.get("ADZUNA_APP_KEY", "")
ADZUNA_QUERIES = ["LMIA", "EIMT", "visa sponsorship", "travailleurs étrangers", "foreign workers"]
# ----------------------------

KEYWORDS = ["lmia", "eimt", "foreign worker", "travailleur étranger", "travailleurs étrangers",
            "visa sponsorship", "work permit", "permis de travail", "relocation", "relocalisation",
            "immigration", "parrainage", "étranger"]
DOMAINS = {
    "Santé": ["nurse", "infirm", "préposé", "health", "santé", "pharmac", "médic"],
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

def _clean_key(k):
    s = unicodedata.normalize("NFKD", k or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "_", s).strip("_")

def fmt_num(n):
    return f"{int(float(n)):,}".replace(",", " ")

def fmt_date(iso_str):
    if not iso_str:
        return ""
    return str(iso_str)[:10]

def get(url, headers=None):
    req = urllib.request.Request(url, headers={"User-Agent": "emplois-etrangers-bot/1.0", **(headers or {})})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()

def fetch_fresh_jobbank_url(resource_id):
    api_url = f"https://open.canada.ca/data/en/api/3/action/resource_show?id={resource_id}"
    data = json.loads(get(api_url).decode("utf-8"))
    if data.get("success") and data.get("result", {}).get("url"):
        return data["result"]["url"]
    return ""

def _decode_csv_bytes(raw):
    if raw.startswith(b"\xff\xfe"):
        return raw.decode("utf-16-le", errors="replace"), "utf-16-le"
    if raw.startswith(b"\xfe\xff"):
        return raw.decode("utf-16-be", errors="replace"), "utf-16-be"
    sample = raw[:400]
    if sample.count(b"\x00") > 20:
        even_nulls = sum(1 for i in range(0, len(sample), 2) if sample[i] == 0)
        odd_nulls = sum(1 for i in range(1, len(sample), 2) if sample[i] == 0)
        enc = "utf-16-be" if even_nulls > odd_nulls else "utf-16-le"
        return raw.decode(enc, errors="replace"), enc
    return raw.decode("utf-8-sig", errors="replace"), "utf-8-sig"

def _detect_delimiter(first_line):
    candidates = ["\t", ";", "|", ","]
    return max(candidates, key=lambda d: first_line.count(d))

def read_csv(url):
    raw = get(url)
    text, enc = _decode_csv_bytes(raw)
    first_line = text.splitlines()[0] if text.splitlines() else ""
    delimiter = _detect_delimiter(first_line)
    reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)
    rows = []
    for row in reader:
        cleaned = {_clean_key(k): (v or "").strip() for k, v in row.items() if k}
        rows.append(cleaned)
    headers = [_clean_key(h) for h in (reader.fieldnames or [])]
    print(f"Guichet-Emplois : enc={enc} | séparateur={repr(delimiter)} | nb_cols={len(headers)}", file=sys.stderr)
    return rows, headers

def _pick_col(headers, field):
    header_set = set(headers)
    for alias in JOBBANK_COL_ALIASES[field]:
        if alias in header_set:
            return alias
    return None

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
    try:
        with open("employeurs_eimt.json", encoding="utf-8") as f:
            return {norm(e["employeur"]) for e in json.load(f) if e.get("employeur")}
    except FileNotFoundError:
        print("employeurs_eimt.json absent : badge EIMT ignoré", file=sys.stderr)
        return set()

def _format_jb_salary(r, cols):
    smin = r.get(cols["salary_min"], "") if cols["salary_min"] else ""
    smax = r.get(cols["salary_max"], "") if cols["salary_max"] else ""
    unit = r.get(cols["salary_raw"], "") if cols["salary_raw"] else ""
    try:
        if smin:
            a = fmt_num(smin)
            b = fmt_num(smax) if smax else a
            base = f"{a}–{b}" if a != b else a
            return f"{base} {unit}".strip()
    except ValueError:
        pass
    return unit

def from_jobbank(eimt):
    csv_url = ""
    try:
        csv_url = fetch_fresh_jobbank_url(JOBBANK_RESOURCE_ID)
        print("Guichet-Emplois : URL fraîche récupérée via API Open Canada", file=sys.stderr)
    except Exception as exc:
        print(f"API Open Canada indisponible ({exc}), repli sur JOBBANK_CSV_URL", file=sys.stderr)
        csv_url = JOBBANK_CSV_URL

    if not csv_url:
        print("Aucune URL Guichet-Emplois disponible : ignoré", file=sys.stderr)
        return []

    try:
        rows, headers = read_csv(csv_url)
    except Exception as exc:
        print(f"Erreur lecture CSV Guichet-Emplois (ignoré) : {exc}", file=sys.stderr)
        return []

    cols = {field: _pick_col(headers, field) for field in JOBBANK_COL_ALIASES}
    print(f"Guichet-Emplois : {len(rows)} lignes lues | mapping={cols}", file=sys.stderr)

    out = []
    for i, r in enumerate(rows):
        title = (r.get(cols["title"], "") if cols["title"] else "") or (r.get(cols["cnp"], "") if cols["cnp"] else "")
        emp = r.get(cols["employer"], "") if cols["employer"] else ""
        extra = " ".join(v for k, v in r.items() if k.startswith(("conditions_d_emploi", "avantages_financiers", "code_cnp")))
        text = f"{title} {extra}".strip()
        is_eimt = bool(emp) and (norm(emp) in eimt)
        kw = matched_keyword(text)
        if not (is_eimt or kw):
            continue
        row_id = r.get(cols["id"], "") if cols["id"] else str(i)
        out.append({
            "id": f"jb-{row_id}",
            "title": title,
            "employer": emp or "Guichet-Emplois",
            "domain": guess_domain(text),
            "province": r.get(cols["province"], "") if cols["province"] else "",
            "city": r.get(cols["city"], "") if cols["city"] else "",
            "salary": _format_jb_salary(r, cols),
            "url": r.get(cols["url"], "") if cols["url"] else "https://www.guichetemplois.gc.ca",
            "eimt_employer": is_eimt,
            "keyword": kw or ("Employeur EIMT" if is_eimt else ""),
            "date": fmt_date(r.get(cols["date"], "") if cols["date"] else ""),
            "source": "Guichet-Emplois",
        })
    print(f"Guichet-Emplois : {len(out)} offres retenues", file=sys.stderr)
    return out

def from_adzuna(eimt):
    if not (ADZUNA_ID and ADZUNA_KEY):
        print("Clés Adzuna absentes : Adzuna ignoré", file=sys.stderr)
        return []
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
    unique.sort(key=lambda j: j.get("date") or "", reverse=True)
    with open("jobs.json", "w", encoding="utf-8") as f:
        json.dump({"updated": datetime.now(timezone.utc).isoformat(), "jobs": unique},
                  f, ensure_ascii=False, indent=1)
    print(f"{len(unique)} offres écrites dans jobs.json")

if __name__ == "__main__":
    main()
