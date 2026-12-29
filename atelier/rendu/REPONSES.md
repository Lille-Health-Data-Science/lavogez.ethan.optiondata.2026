# Réponses rédigées · lavogez.ethan

Répondez sous chaque question, en quelques lignes. Ne modifiez pas les titres.

## A-1 · Recherche FHIR

Écrivez la requête de recherche FHIR (la ligne `GET ...`) qui renverrait, sur un serveur FHIR R4, les
DocumentReference du patient **P0165**, de type LOINC **18842-5**
(Lettre de sortie), datés du **2026-12-01** ou après, du plus récent au plus ancien,
par pages de 20.

Réponse : GET [base]/DocumentReference?patient=P0165&type=http://loinc.org|18842-5&date=ge2026-12-01&_sort=-date&_count=20

## A-2 · Deux documents de vos exports

Que deviennent les documents **CR62443** et **CR80234** dans votre traitement, et pourquoi ?
Citez pour chacun la règle du sujet (R1 à R6) et ce que vous avez observé dans la ressource.

Réponse : Le document CR62443 fait parti de la règle R2 (document annulé) car il est dans l'export du 3/12 avec status = entered-in-error. Le patient P0198 est pourtant connu et texte présent mais comme R2 passe avant R3 et R4, c'est le statut qui décide : le document a été saisi par erreur, donc mon traitement l'ignore.
Il est compté dans annules, sans être un rejet, et il ne fait jamais partie des comptes rendus en vigueur.

Quant au document CR80234, il fait lui parti de la règle R6 (document remplacé) car il arrive le 3/12 avec statut = current, le patient P0061 est connu et texte présent. Il est donc valide et entre bien dans les comptes rendus en vigueur ce jour-là. Cependant, le 4/12, un nouveau document CR81926, du même patient P0061, contient relatesTo avec le code replaces, qui pointe vers DocumentReference/CR80234. Le document CR80234 sort donc des comptes rendus en vigueur le 4/12 et c'est le nouveau document CR81926 qui le remplace.

## B-1 · Prévoir les exécutions

Votre DAG vient d'être créé, il est en pause. Vous l'activez le **jeudi 3 décembre 2026 à 10 h 00**
(heure de Paris). Quelles exécutions le scheduler lance-t-il aussitôt ? Donnez leur `logical_date` et le jour d'export
que chacune traite. Quand aura lieu l'exécution suivante ?

Réponse : Mon DAG tourne tous les jours à 22 h 30 (heure de Paris), avec catchup=True et une start_date au 30/11.
En l'activant le 3/12 à 10 h, le scheduler rattrape donc toutes les échéances de 22 h 30 déjà passées,
une par une et dans l'ordre. Celle du 3/12 à 22 h 30 n'est pas encore arrivée, elle n'est pas lancée.

Il lance donc trois exécutions. Avec CronTriggerTimetable, la logical_date correspond à l'heure du déclenchement, et ma règle est de traiter l'export du jour même :
- logical_date 2026-11-30 22:30, soit 21:30 UTC : traite l'export du 30/11
- logical_date 2026-12-01 22:30 : traite l'export du 1/12
- logical_date 2026-12-02 22:30 : traite l'export du 2/12

L'exécution suivante aura lieu le 3/12 à 22 h 30 et traitera l'export du 3 décembre. La dernière suivra le 4 décembre à 22 h 30, puis le DAG s'arrêtera grâce à end_date.

## B-2 · Rejouer un jour

Vous avez rejoué l'export du **jeudi 3 décembre** après les cinq jours. Qu'est-ce qui aurait pu changer
dans l'index, et comment votre tâche `indexer` l'évite-t-elle ? Pourquoi les exécutions ne doivent-elles pas tourner
en parallèle ?

Réponse : Rejouer le 3/12 réindexe ses documents ce qui peut causer 2 risques : créer des doublons, et faire revenir un document
remplacé depuis. Par exemple, dans mes données et résultat précédent, CR80234 arrive le 3/12 mais il est remplacé le 4/12 par CR81926 :
le réindexer tel quel aurait donné 428 documents au lieu de 427.

Ma tâche indexer utilise l'identifiant du document comme _id, réindexer écrase au lieu de dupliquer. Elle relit aussi tous les jours déjà extraits pour connaître les documents remplacés, ne les réindexe pas et les retire de l'index. Après le rejeu, le contrôle donne bien un total de 427.

Les exécutions ne doivent ainsi pas tourner en parallèle, car chaque jour dépend des précédents. Un remplacement peut
viser un document d'un jour antérieur, et le contrôle doit compter un index stable. 

## C-1 · Lire les résultats

(a) Votre analyseur `fr_medical` transforme « L'exacerbation de la bronchopneumopathie a été traitée » en une liste de termes (clé `analyse` de
`rendu/reponses.json`). Expliquez ce qui est arrivé à chaque mot, filtre par filtre.
(b) Expliquez l'écart entre `q4_brut` et `q4_fr`, puis pourquoi `q1` est plus grand que `q2`.

Réponse : 

(a) Le tokenizer `standard` découpe la phrase en mots. L'élision retire « L' » de `L'exacerbation`,
puis tout passe en minuscules. Les mots vides `de` et `la` sont supprimés (`a` et `été` ne sont pas dans la
liste). L'asciifolding retire les accents (`été` → `ete`, `traitée` → `traitee`), puis la racinisation
`light_french` réduit les mots à leur racine : `exacerb`, `bronchopneumopath`, `trait`.

(b) Sur `cr_brut`, sans synonymes, « HTA » ne trouve que l'abréviation écrite telle quelle (38). Alors que sur `cr_hta`, les synonymes étendent « HTA » à « hypertension artérielle » et « hypertension » (241). Et `q1` (233) est plus grand que `q2` (59) car `match` cherche les documents contenant au moins un des mots « hypertension » ou « artérielle », n'importe où dans le texte : un compte rendu qui parle seulement de « pression artérielle » est compté. `match_phrase` exige l'expression exacte, les deux mots côte à côte et dans cet ordre, ce qui est beaucoup plus restrictif.

## D-1 · Regard critique

(a) Donnez l'identifiant d'un compte rendu de votre corpus que la recherche par mot-clé compte à tort, et recopiez la
phrase en cause. (b) Donnez-en un que EDS-NLP classe mal, si vous en trouvez un, et dites pourquoi.
(c) En cinq lignes : que vérifieriez-vous avant d'utiliser cette cohorte dans une étude, et quelles précautions
imposeraient des données de santé réelles ?

Réponse :

(a) CR83150 est compté à tort par la recherche par mot-clé, à cause de la phrase « Pas d'hypertension artérielle connue. » : le mot est présent, mais la pathologie est niée. Le médecin l'a annoté « non », et EDS-NLP le classe bien en `nie`.

(b) Je n'ai pas trouvé de compte rendu mal classé par EDS-NLP : sur les 40 documents annotés, sa précision et son rappel valent 1, et aucune autre « hypertension » (portale, pulmonaire) n'est affirmée à tort dans mon corpus. Ses limites restent possibles : une forme courte comme « hypertension » peut désigner une autre pathologie, et une négation ou une hypothèse formulée de façon inhabituelle peut lui échapper.

(c) Avant d'utiliser la cohorte, je vérifierais sur un échantillon plus large que 40 documents, relu par plusieurs médecins, que les performances se maintiennent, puis les patients non codés un par un (diagnostic oublié, ou erreur du NLP ?). Je contrôlerais aussi les dates et les doublons de patients. Avec des données réelles, il faudrait les pseudonymiser, travailler dans un environnement sécurisé (et non un OpenSearch sans sécurité), respecter le RGPD et la réglementation (finalité déclarée, information des patients, avis éthique selon l'étude) et limiter l'accès aux seules personnes habilitées.