"""Partie B · Airflow : le flux quotidien des comptes rendus.

extraire (partie A) → valider (porte qualité) → indexer (OpenSearch, rejouable) → controler (journal)

Les réglages (horaire, jour traité, dates, retries, seuil) sont ceux de VOTRE fiche MISSION.md.
Secours si l'interface d'Airflow ne répond pas :  python dags/atelier_cr.py   (exécute les cinq jours dans le terminal)
"""
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pendulum
from airflow.sdk import dag, task
from airflow.timetables.trigger import CronTriggerTimetable

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import a_fhir                                                                    # noqa: E402
from commun import (INDEX_BRUT, JOURS, MAPPING_BRUT, RENDU, REPRISE, SERVICES, TRAVAIL,    # noqa: E402
                    client, ecrire_ndjson, lire_ndjson)

PARIS = "Europe/Paris"
SOURCE = "mes_donnees"       # mettre "reprise" si votre partie A ne fonctionne pas (voir SUJET.md)
SEUIL_REJETS = 0.25          # B1 : 25 % de lignes rejetées au maximum


def jour_traite(logical_date) -> str:
    """Le jour d'export traité par une exécution, au format AAAA-MM-JJ (heure de Paris)."""
    # Règle de la fiche : l'exécution de 22 h 30 traite l'export du jour même
    return pendulum.instance(logical_date).in_timezone(PARIS).format("YYYY-MM-DD")


def documents_remplaces() -> set:
    """Tous les documents remplacés d'après les jours déjà extraits (y compris les jours suivants)."""
    remplaces = set()
    for fichier in TRAVAIL.glob("*/documents.ndjson"):
        for d in lire_ndjson(fichier):
            if d["remplace"]:
                remplaces.add(d["remplace"])
    return remplaces


def alerter(context):
    """Appelée quand une tâche échoue définitivement (après ses retries)."""
    ti = context["ti"]
    message = f"ALERTE {datetime.now():%Y-%m-%d %H:%M:%S} · {ti.dag_id}.{ti.task_id} : {context.get('exception')}"
    print(message)
    RENDU.mkdir(parents=True, exist_ok=True)
    with open(RENDU / "alertes.log", "a", encoding="utf-8") as f:
        f.write(message + "\n")


# B3 : tous les jours à 22 h 30 (Paris), du 30/11 au 04/12 exactement, avec rattrapage,
#      une exécution à la fois, 4 retries espacés de 10 s, alerte en cas d'échec définitif
@dag(dag_id="atelier_cr",
     schedule=CronTriggerTimetable("30 22 * * *", timezone=PARIS),
     start_date=pendulum.datetime(2026, 11, 30, tz=PARIS),
     end_date=pendulum.datetime(2026, 12, 4, 23, 59, tz=PARIS),
     catchup=True,
     max_active_runs=1,
     default_args={"retries": 4,
                   "retry_delay": timedelta(seconds=10),
                   "on_failure_callback": alerter},
     tags=["atelier"])
def atelier_cr():

    @task
    def extraire(logical_date=None) -> str:
        """Écrit travail/<jour>/documents.ndjson, rejets.ndjson et compteurs.json ; renvoie le jour (XCom léger)."""
        jour = jour_traite(logical_date)
        if SOURCE == "reprise":
            resultat = json.loads((REPRISE / "jours" / f"{jour}.json").read_text(encoding="utf-8"))
        else:
            resultat = a_fhir.lire_jour(jour)
        ecrire_ndjson(TRAVAIL / jour / "documents.ndjson", resultat["documents"])
        ecrire_ndjson(TRAVAIL / jour / "rejets.ndjson", resultat["rejets"])
        (TRAVAIL / jour / "compteurs.json").write_text(json.dumps(resultat["compteurs"]))
        print(jour, resultat["compteurs"])
        return jour

    @task
    def valider(jour: str) -> str:
        """Porte qualité : trop de rejets, ou un document non conforme au schéma, et le flux s'arrête."""
        import pandas as pd
        import pandera.pandas as pa

        c = json.loads((TRAVAIL / jour / "compteurs.json").read_text())
        df = pd.DataFrame(lire_ndjson(TRAVAIL / jour / "documents.ndjson"))

        # (1) part de lignes rejetées
        rejets = c["json"] + c["patient_inconnu"] + c["texte_absent"]
        part = rejets / c["lignes"] if c["lignes"] else 0
        print(f"{jour} : {rejets} rejets sur {c['lignes']} lignes ({part:.1%})")
        if part > SEUIL_REJETS:
            raise ValueError(f"Porte qualité : {part:.1%} de rejets le {jour} (seuil {SEUIL_REJETS:.0%})")

        # (2) schéma des documents valides
        if not df.empty:
            schema = pa.DataFrameSchema({
                "id": pa.Column(str, unique=True),
                "patient_id": pa.Column(str, pa.Check.str_matches(r"^P\d{4}$")),
                "service": pa.Column(str, pa.Check.isin(list(SERVICES))),
                "date": pa.Column(str, pa.Check(
                    lambda s: pd.to_datetime(s, utc=True).dt.tz_convert(PARIS).dt.strftime("%Y-%m-%d") == jour)),
                "age": pa.Column(int, pa.Check.in_range(0, 120)),
                "sexe": pa.Column(str, pa.Check.isin(["F", "M"])),
                "texte": pa.Column(str, pa.Check(lambda s: s.str.strip().str.len() > 0)),
            })
            schema.validate(df)
        return jour

    @task
    def indexer(jour: str) -> str:
        """Charge les documents du jour dans l'index brut. Rejouer un jour ne doit rien changer à l'index."""
        from opensearchpy import helpers

        os_ = client()
        if not os_.indices.exists(index=INDEX_BRUT):
            os_.indices.create(index=INDEX_BRUT, body=MAPPING_BRUT)
        documents = lire_ndjson(TRAVAIL / jour / "documents.ndjson")

        # remplacés connus, y compris par un jour ultérieur (cas du rejeu)
        remplaces = documents_remplaces()
        a_indexer = [d for d in documents if d["id"] not in remplaces]

        # _id = identifiant du document : réindexer écrase, sans créer de doublon
        actions = ({"_op_type": "index", "_index": INDEX_BRUT, "_id": d["id"], "_source": d}
                   for d in a_indexer)
        helpers.bulk(os_, actions, chunk_size=500)

        # retirer les documents remplacés déjà présents dans l'index
        if remplaces:
            os_.delete_by_query(index=INDEX_BRUT, body={"query": {"ids": {"values": sorted(remplaces)}}},
                                conflicts="proceed")
        os_.indices.refresh(index=INDEX_BRUT)
        print(f"{jour} : {len(a_indexer)} documents indexés, {len(remplaces)} remplacés retirés")
        return jour

    @task
    def controler(jour: str, ti=None, run_id=None):
        """Compare l'index à ce que disent les fichiers, puis écrit une ligne dans rendu/controles.ndjson."""
        os_ = client()
        os_.indices.refresh(index=INDEX_BRUT)
        total = os_.count(index=INDEX_BRUT)["count"]
        # Attendu : tous les documents valides déjà extraits, moins ceux qui ont été remplacés
        ids, remplaces = set(), set()
        for fichier in sorted(TRAVAIL.glob("*/documents.ndjson")):
            for d in lire_ndjson(fichier):
                ids.add(d["id"])
                if d["remplace"]:
                    remplaces.add(d["remplace"])
        attendu = len(ids - remplaces)
        c = json.loads((TRAVAIL / jour / "compteurs.json").read_text())
        ligne = {"jour": jour, "run_id": run_id, "essai": ti.try_number, "source": SOURCE,
                 "lignes": c["lignes"], "valides": c["valides"], "remplacements": c["remplacements"],
                 "total_index": total, "attendu": attendu, "ecrit_le": datetime.now().isoformat(timespec="seconds")}
        RENDU.mkdir(parents=True, exist_ok=True)
        with open(RENDU / "controles.ndjson", "a", encoding="utf-8") as f:
            f.write(json.dumps(ligne, ensure_ascii=False) + "\n")
        print(ligne)
        if total != attendu:
            raise ValueError(f"Contrôle en échec le {jour} : {total} documents dans l'index, {attendu} attendus")

    controler(indexer(valider(extraire())))


le_dag = atelier_cr()

if __name__ == "__main__":
    # Secours sans l'interface :  python dags/atelier_cr.py               les cinq exécutions, dans l'ordre
    #                             python dags/atelier_cr.py 2026-12-02    seulement l'exécution lancée ce jour-là
    EXECUTIONS = [pendulum.datetime(2026, 11, 30, 22, 30, tz=PARIS)] + \
                 [pendulum.datetime(2026, 12, j, 22, 30, tz=PARIS) for j in range(1, 5)]   # B6
    for quand in EXECUTIONS:
        if not sys.argv[1:] or quand.format("YYYY-MM-DD") in sys.argv[1:]:
            le_dag.test(logical_date=quand)
