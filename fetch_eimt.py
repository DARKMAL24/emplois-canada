"""Télécharge le dernier fichier EIMT (données ouvertes) et le convertit en employeurs_eimt.json."""
import io, json, re, sys
import requests
import openpyxl

DATASET_ID = "90fed587-1364-4f33-a9ee-208181dc0b97"
APIS = [
    "https://open.canada.ca/data/api/action/package_show?id=" + DATASET_ID,
    "https://ouvert.canada.ca/data/api/action/package_show?id=" + DATASET_ID,
]
OUT = "employeurs_eimt.json"

PROVS = {
    "Alberta": "Alberta", "Colombie-Britannique": "Colombie-Britannique", "Manitoba": "Manitoba",
    "Nouveau-Brunswick": "Nouveau-Brunswick", "Nouvelle- cosse": "Nouvelle-Écosse", "Nunavut": "Nunavut",
    "Ontario": "Ontario", "Qu bec": "Québec", "Saskatchewan": "Saskatchewan",
    "Terre-Neuve-et-Labrador": "Terre-Neuve-et-Labrador",
    "Territoires-du-Nord-Ouest": "Territoires du Nord-Ouest", "Yukon": "Yukon",
    "le-du-Prince- douard": "Île-du-Prince-Édouard",
}
CODES = {"AB": "Alberta", "BC": "Colombie-Britannique", "MB": "Manitoba", "NB": "Nouveau-Brunswick",
         "NS": "Nouvelle-Écosse", "NU": "Nunavut", "ON": "Ontario", "QC": "Québec", "SK": "Saskatchewan",
         "NL": "Terre-Neuve-et-Labrador", "NT": "Territoires du Nord-Ouest", "YT": "Yukon",
         "PE": "Île-du-Prince-Édouard"}
VOLETS = {"Haut salaire": "Haut salaire", "Bas salaire": "Bas salaire",
          "Agriculture primaire": "Agriculture primaire", "Talent mondial": "Talent mondial",
          "R sident Permanent seulement": "Résident permanent seulement"}


def quarter_key(text):
    """'2026q2' -> (2026, 2); sinon (0, 0)."""
    m = re.search(r"(20\d\d)\D{0,3}q([1-4])", text.lower())
    return (int(m.group(1)), int(m.group(2))) if m else (0, 0)


def pick_resource(resources):
    """Choisit le fichier XLSX français 'positive' le plus récent."""
    cands = []
    for r in resources:
        url = r.get("url", "")
        if not url.lower().split("?")[0].endswith(".xlsx"):
            continue
        name = url.lower().rsplit("/", 1)[-1]
        if "pos" not in name:
            continue
        lang_ok = name.endswith("_fr.xlsx") or "_fr" in name
        cands.append((lang_ok, quarter_key(name), url))
    if not cands:
        return None
    cands.sort(key=lambda c: (c[0], c[1]))
    return cands[-1][2]


def find_url():
    last_err = None
    for api in APIS:
        try:
            resp = requests.get(api, timeout=60)
            resp.raise_for_status()
            res = resp.json()["result"]["resources"]
            url = pick_resource(res)
            if url:
                return url
            print("Aucun fichier XLSX 'pos' trouvé. Ressources vues :")
            for r in res:
                print(" -", r.get("url"))
        except Exception as e:  # noqa
            last_err = e
            print("API en échec :", api, e)
    raise SystemExit(f"Impossible de trouver le fichier EIMT ({last_err})")


def fix_prov(prov, adr):
    if prov in PROVS:
        return PROVS[prov]
    m = re.search(r",\s*([A-Z]{2})\s+[A-Z]\d[A-Z]", adr or "")
    if m and m.group(1) in CODES:
        return CODES[m.group(1)]
    return "Autre"


def convert(content):
    wb = openpyxl.load_workbook(io.BytesIO(content), read_only=True)
    ws = wb.active
    rows = list(ws.iter_rows(values_only=True))
    # Repère la ligne d'en-tête (celle qui contient 'Employeur')
    start = next(i for i, r in enumerate(rows[:10]) if r and any("Employeur" == str(c).strip() for c in r if c)) + 1
    out = []
    for r in rows[start:]:
        if not r or not r[2]:
            continue
        prov, volet, emp, adr, prof, _statut, eimt, postes = (list(r) + [None] * 8)[:8]
        prov = str(prov or "").strip()
        volet = str(volet or "").strip()
        emp = str(emp).strip()
        adr = str(adr or "").strip()
        prof = str(prof or "").strip()
        prov = fix_prov(prov, adr)
        volet = VOLETS.get(volet, volet)
        ville = adr.rsplit(",", 1)[0].strip() if "," in adr else adr
        m = re.match(r"^(\d{5})-(.*)$", prof)
        code, titre = (m.group(1), m.group(2).strip()) if m else ("", prof)
        if titre.lower() in ("(blank)", ""):
            titre = "Profession non précisée"
        try:
            eimt, postes = int(eimt or 0), int(postes or 0)
        except (TypeError, ValueError):
            continue
        out.append({"employeur": emp, "ville": ville, "province": prov, "volet": volet,
                    "cnp": code, "profession": titre, "eimt": eimt, "postes": postes})
    return out


def main():
    url = sys.argv[1] if len(sys.argv) > 1 else find_url()
    print("Fichier utilisé :", url)
    if url.startswith("http"):
        resp = requests.get(url, timeout=180)
        resp.raise_for_status()
        content = resp.content
    else:
        content = open(url, "rb").read()
    data = convert(content)
    if len(data) < 1000:  # garde-fou : on n'écrase pas le site avec un fichier suspect
        raise SystemExit(f"Seulement {len(data)} lignes : fichier suspect, aucune mise à jour.")
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
    print(len(data), "employeurs écrits dans", OUT)


if __name__ == "__main__":
    main()
