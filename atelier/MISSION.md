# Fiche de mission · lavogez.ethan

Cette fiche est la vôtre : les paramètres changent d'un étudiant à l'autre, et vos données aussi (lot 06).
Un code recopié chez un voisin donnera donc des réponses fausses. Le sujet commun est dans [SUJET.md](SUJET.md).

## Votre pathologie

| | |
|---|---|
| Pathologie | **hypertension artérielle** (code court `hta`) |
| Abréviation | HTA |
| Formes à reconnaître dans les textes | « hypertension artérielle », « HTA », « hypertension » |
| Diagnostics codés (CIM-10) | codes commençant par I10 |

## Partie A · vos deux chiffres (A7)

- Nombre de comptes rendus en vigueur de type LOINC **18842-5** (Lettre de sortie).
- Âge moyen des comptes rendus en vigueur du service **Cardiologie**.

## Partie B · votre DAG

- Votre DAG tourne **tous les jours à 22 h 30** (heure de Paris) et traite **l'export du jour même** : l'exécution du 30 novembre à 22 h 30 traite l'export du 30 novembre.
- Il doit traiter exactement les cinq exports, du 30 novembre au 4 décembre 2026, puis s'arrêter.
- En cas d'échec d'une tâche : **4 nouvelles tentatives**, espacées de **10 secondes**.
- Porte qualité : le flux s'arrête si plus de **25 %** des lignes d'un export sont rejetées.
- Une fois les cinq jours passés, rejouez l'exécution qui traite l'export du **jeudi 3 décembre**.

## Partie C · votre index et vos requêtes

- Nom de votre index : `cr_hta`
- Ligne de synonymes : `hypertension artérielle, hta, hypertension`
- Requête Q3 : service **Cardiologie**, comptes rendus datés du **2026-12-01** ou après.
- Phrase à analyser : « L'exacerbation de la bronchopneumopathie a été traitée »

## Vos questions rédigées

Elles sont dans `rendu/REPONSES.md`. Elles portent sur vos données : patient P0165, documents
CR62443 et CR80234.
