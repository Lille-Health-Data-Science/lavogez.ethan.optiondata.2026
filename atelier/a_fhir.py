"""Partie A · FHIR : lire les exports du jour et en tirer des comptes rendus propres.

Lancer :  python a_fhir.py            (affiche le bilan des cinq jours et l'enregistre dans rendu/reponses.json)
Ce fichier n'utilise que la bibliothèque standard : il est aussi importé par le DAG de la partie B.
"""
import base64
import json
from datetime import date

from commun import DONNEES, JOURS, enregistrer

# A7 : deux paramètres de VOTRE fiche MISSION.md
TYPE_SUIVI = "18842-5"        # le code LOINC du type de document à compter
SERVICE_SUIVI = "Cardiologie"     # le service dont on veut l'âge moyen

SEXES = {"female": "F", "male": "M"}

def charger_patients() -> dict:
    """Référentiel des patients : {"P0001": {"sexe": "F" ou "M", "naissance": date(1950, 3, 12)}, ...}."""
    patients = {}
    for ligne in (DONNEES / "referentiel" / "Patient.ndjson").read_text(encoding="utf-8").splitlines():
        if not ligne.strip():
            continue
        r = json.loads(ligne)
        naissance = r.get("birthDate")
        patients[r["id"]] = {
            "sexe": SEXES.get(r.get("gender"), r.get("gender")),
            "naissance": date.fromisoformat(naissance[:10]) if naissance else None,
        }
    return patients


def texte_du_document(ressource: dict):
    """Le texte du compte rendu (pièce jointe en base64, encodée en UTF-8), ou None s'il n'y en a pas."""
    content = ressource.get("content") or []
    if not content:
        return None
    data = (content[0].get("attachment") or {}).get("data")
    if not data:
        return None
    try:
        texte = base64.b64decode(data).decode("utf-8")
    except ValueError:  # base64 ou UTF-8 invalide
        return None
    return texte if texte.strip() else None


def age_a_la_date(naissance: date, jour: date) -> int:
    """Âge en années révolues à la date du document."""
    anniversaire_pas_passe = (jour.month, jour.day) < (naissance.month, naissance.day)
    return jour.year - naissance.year - anniversaire_pas_passe


def id_reference(reference: str):
    """'Patient/P0001' -> 'P0001' ; 'DocumentReference/CR123' -> 'CR123'."""
    return reference.split("/")[-1] if reference else None


def aplatir(ressource: dict, patients: dict) -> dict:
    """Une DocumentReference valide → un dictionnaire à plat, prêt à indexer.

    Clés attendues : id, patient_id, service, type_code, date, age, sexe, texte, remplace
    (remplace : identifiant du document remplacé, « CR12345 », ou None).
    """
    patient_id = id_reference((ressource.get("subject") or {}).get("reference"))
    patient = patients[patient_id]
    date_doc = ressource.get("date") or (ressource.get("context") or {}).get("period", {}).get("start")

    remplace = None
    for rel in ressource.get("relatesTo") or []:
        if rel.get("code") == "replaces":
            remplace = id_reference((rel.get("target") or {}).get("reference"))

    return {
        "id": ressource["id"],
        "patient_id": patient_id,
        "service": ((ressource.get("context") or {}).get("practiceSetting") or {}).get("text"),
        "type_code": ((ressource.get("type") or {}).get("coding") or [{}])[0].get("code"),
        "date": date_doc,
        "age": age_a_la_date(patient["naissance"], date.fromisoformat(date_doc[:10])),
        "sexe": patient["sexe"],
        "texte": texte_du_document(ressource),
        "remplace": remplace,
    }


def lire_jour(jour: str, patients: dict = None) -> dict:
    """Lit donnees/export/<jour>/DocumentReference.ndjson et applique les règles R1 à R5 du sujet.

    Retourne {"jour", "documents": [...], "rejets": [{"ligne", "id", "motif"}], "compteurs": {...}}.
    Motifs de rejet : "json", "patient_inconnu", "texte_absent".
    """
    patients = patients or charger_patients()
    documents, rejets, vus = [], [], set()
    c = {"lignes": 0, "json": 0, "annules": 0, "patient_inconnu": 0, "texte_absent": 0, "doublons": 0,
         "valides": 0, "remplacements": 0}
    fichier = DONNEES / "export" / jour / "DocumentReference.ndjson"
    for n, ligne in enumerate(fichier.read_text(encoding="utf-8").splitlines(), start=1):
        if not ligne.strip():
            continue
        c["lignes"] += 1
        # R1 : JSON invalide
        try:
            r = json.loads(ligne)
        except json.JSONDecodeError:
            c["json"] += 1
            rejets.append({"ligne": n, "id": None, "motif": "json"})
            continue
        doc_id = r.get("id")

        # R2 : document annulé (ignoré, pas un rejet)
        if r.get("status") == "entered-in-error":
            c["annules"] += 1
            continue

        # R3 : patient absent du référentiel
        if id_reference((r.get("subject") or {}).get("reference")) not in patients:
            c["patient_inconnu"] += 1
            rejets.append({"ligne": n, "id": doc_id, "motif": "patient_inconnu"})
            continue

        # R4 : pas de texte
        if texte_du_document(r) is None:
            c["texte_absent"] += 1
            rejets.append({"ligne": n, "id": doc_id, "motif": "texte_absent"})
            continue

        # R5 : doublon dans le fichier, on garde la première occurrence
        if doc_id in vus:
            c["doublons"] += 1
            continue
        vus.add(doc_id)

        doc = aplatir(r, patients)
        documents.append(doc)
        c["valides"] += 1
        if doc["remplace"]:  # R6 : compté ici, appliqué dans bilan()
            c["remplacements"] += 1
    return {"jour": jour, "documents": documents, "rejets": rejets, "compteurs": c}


def bilan():
    """Enchaîne les cinq jours, applique les remplacements (R6) et enregistre les réponses de la partie A."""
    patients = charger_patients()
    base = {}                                    # les documents en vigueur, par identifiant
    remplaces = set()                            # tous les documents remplacés depuis le début
    reponses = {"jours": {}}
    print(f"{'jour':<12}{'lignes':>7}{'json':>6}{'annulés':>8}{'pat. inc.':>10}{'sans texte':>11}{'doublons':>9}"
          f"{'valides':>8}{'rempl.':>7}{'en vigueur':>11}")
    for jour in JOURS:
        resultat = lire_jour(jour, patients)
        for d in resultat["documents"]:
            base[d["id"]] = d
            if d["remplace"]:
                remplaces.add(d["remplace"])
        for doc_id in remplaces:                 # R6 : un remplacé sort, même s'il datait d'un autre jour
            base.pop(doc_id, None)
        c = resultat["compteurs"]
        reponses["jours"][jour] = {**c, "en_vigueur": len(base)}
        print(f"{jour:<12}{c['lignes']:>7}{c['json']:>6}{c['annules']:>8}{c['patient_inconnu']:>10}"
              f"{c['texte_absent']:>11}{c['doublons']:>9}{c['valides']:>8}{c['remplacements']:>7}{len(base):>11}")
    finals = list(base.values())
    reponses["documents"] = len(finals)
    reponses["patients"] = len({d["patient_id"] for d in finals})
    reponses["age_moyen"] = round(sum(d["age"] for d in finals) / len(finals), 2)
    reponses["femmes"] = sum(d["sexe"] == "F" for d in finals)
    # A7 : parmi les comptes rendus en vigueur, le nombre de documents de votre type (TYPE_SUIVI)
    #      et l'âge moyen, arrondi à 2 décimales, de ceux de votre service (SERVICE_SUIVI)
    du_service = [d["age"] for d in finals if d["service"] == SERVICE_SUIVI]
    reponses["documents_du_type"] = sum(d["type_code"] == TYPE_SUIVI for d in finals)
    reponses["age_moyen_du_service"] = round(sum(du_service) / len(du_service), 2) if du_service else None
    enregistrer("A", reponses)
    return finals


if __name__ == "__main__":
    bilan()
 