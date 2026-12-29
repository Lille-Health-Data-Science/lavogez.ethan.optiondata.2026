"""Partie D · EDS-NLP et cohorte : qui a vraiment la pathologie, et qui n'est pas codé ?

Lancer :  python d_cohorte.py
"""
import csv

from opensearchpy import helpers

from commun import DONNEES, INDEX_BRUT, REPRISE, client, enregistrer, lire_ndjson

SOURCE = "mes_donnees"        # mettre "reprise" si l'index brut vient de reprise/charger_reprise.py
# D1 : les paramètres de VOTRE fiche MISSION.md
PATHOLOGIE = "hta"             # le code court de votre pathologie, par exemple "ic"
FORMES = ["hypertension artérielle", "HTA", "hypertension"]                   # les formes à reconnaître dans le texte
PREFIXES_CIM10 = ["I10"]           # les débuts de codes CIM-10, par exemple ["I50"]
INDEX_FR = "cr_hta"
SERVICE = "Cardiologie"

PRIORITE = ["affirme", "nie", "familial", "hypothese"]


def construire_nlp():
    """Le pipeline EDS-NLP : phrases, normalisation, repérage des formes, négation, famille, hypothèse."""
    import edsnlp
    import edsnlp.pipes as eds

    nlp = edsnlp.blank("eds")
    nlp.add_pipe(eds.sentences())
    nlp.add_pipe(eds.normalizer())
    nlp.add_pipe(eds.matcher(terms={PATHOLOGIE: FORMES}, attr="NORM"))  # insensible casse et accents
    nlp.add_pipe(eds.negation())
    nlp.add_pipe(eds.family())
    nlp.add_pipe(eds.hypothesis())
    return nlp


def statut(nlp, texte: str) -> str:
    """« affirme », « nie », « familial », « hypothese » ou « absent » (règle de priorité : voir le sujet)."""
    doc = nlp(texte)
    trouves = set()
    for ent in doc.ents:
        if ent.label_ != PATHOLOGIE:
            continue
        if ent._.negation:
            trouves.add("nie")
        elif ent._.family:
            trouves.add("familial")
        elif ent._.hypothesis:
            trouves.add("hypothese")
        else:
            trouves.add("affirme")
    for s in PRIORITE:  # premier statut présent dans l'ordre du sujet
        if s in trouves:
            return s
    return "absent"


def precision_rappel(predit: dict, verite: dict) -> tuple:
    """Précision et rappel d'une méthode sur les documents annotés."""
    vp = sum(predit[i] and verite[i] for i in verite)
    fp = sum(predit[i] and not verite[i] for i in verite)
    fn = sum(not predit[i] and verite[i] for i in verite)
    precision = round(vp / (vp + fp), 3) if vp + fp else 0.0
    rappel = round(vp / (vp + fn), 3) if vp + fn else 0.0
    return precision, rappel


def executer():
    os_ = client()
    documents = [h["_source"] for h in helpers.scan(os_, index=INDEX_BRUT, query={"query": {"match_all": {}}})]
    nlp = construire_nlp()
    statuts = {d["id"]: statut(nlp, d["texte"]) for d in documents}
    r = {"documents": len(documents)}
    r["statuts"] = {s: sum(v == s for v in statuts.values()) for s in ["affirme", "nie", "familial", "hypothese", "absent"]}

    # Enrichir l'index : le statut devient un champ sur lequel on filtre
    actions = ({"_op_type": "update", "_index": INDEX_FR, "_id": doc_id, "doc": {"statut": s}}
               for doc_id, s in statuts.items())
    helpers.bulk(os_, actions, chunk_size=500)
    os_.indices.refresh(index=INDEX_FR)
    r["affirmes_service"] = os_.count(index=INDEX_FR, body={"query": {"bool": {"filter": [
        {"term": {"statut": "affirme"}}, {"term": {"service": SERVICE}}]}}})["count"]

    # Évaluer contre les 40 comptes rendus relus par un médecin
    base = REPRISE if SOURCE == "reprise" else DONNEES
    nom = f"annotations_{PATHOLOGIE}.csv" if SOURCE == "reprise" else "annotations.csv"
    with open(base / nom, encoding="utf-8") as f:
        annotations = {l["id"]: l["pathologie_presente"] == "oui" for l in csv.DictReader(f, delimiter=";")}
    verite = {i: v for i, v in annotations.items() if i in statuts}
    mot_cle = {i: statuts[i] != "absent" for i in verite}    # mentionnée, quel que soit le statut
    par_nlp = {i: statuts[i] == "affirme" for i in verite}    # seulement affirmée
    r["mot_cle_precision"], r["mot_cle_rappel"] = precision_rappel(mot_cle, verite)
    r["nlp_precision"], r["nlp_rappel"] = precision_rappel(par_nlp, verite)

    # Cohorte : patients avec au moins un compte rendu affirmé, et parmi eux ceux sans diagnostic codé
    conditions = lire_ndjson(base / "referentiel" / "Condition.ndjson")
    patient_du_doc = {d["id"]: d["patient_id"] for d in documents}
    affirmes = {patient_du_doc[i] for i, s in statuts.items() if s == "affirme"}

    codes = set()
    for c in conditions:
        verif = [x.get("code") for x in (c.get("verificationStatus") or {}).get("coding", [])]
        if "confirmed" not in verif:
            continue
        cim = [x.get("code") or "" for x in (c.get("code") or {}).get("coding", [])]
        if any(code.startswith(tuple(PREFIXES_CIM10)) for code in cim):
            codes.add(((c.get("subject") or {}).get("reference") or "").split("/")[-1])

    non_codes = affirmes - codes
    r["patients_affirmes"] = len(affirmes)
    r["patients_non_codes"] = len(non_codes)
    r["taux_non_codes"] = round(len(non_codes) / len(affirmes), 3) if affirmes else 0.0
    enregistrer("D", r)


if __name__ == "__main__":
    executer()
