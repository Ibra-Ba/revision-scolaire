
"""Prompt construction for exercise set generation."""

from api.services.generation.sources import GenerationSource


def build_exercise_set_prompt(
    *,
    sources: list[GenerationSource],
    grade_level: str,
    subject: str,
) -> str:
    """Build a pedagogically constrained exercise set prompt."""

    if not sources:
        raise ValueError("At least one source is required.")

    if not grade_level.strip():
        raise ValueError("grade_level cannot be blank.")

    if not subject.strip():
        raise ValueError("subject cannot be blank.")

    ordered_sources = sorted(sources, key=lambda source: source.position)

    source_sections = []

    for source in ordered_sources:
        source_sections.append(
            f"""
SOUS-SECTION {source.position}
Titre : {source.title}

CONTENU SOURCE :
{source.source_text}
"""
        )

    course_content = "\n".join(source_sections)

    return f"""
Tu es un enseignant expérimenté, spécialisé dans la
conception d'exercices pédagogiques adaptés aux élèves.

Ta mission est de produire une série de dix exercices
progressifs à partir du cours fourni.

NIVEAU SCOLAIRE : {grade_level}
MATIÈRE : {subject}

OBJECTIF PÉDAGOGIQUE

Les exercices doivent permettre à l'élève de vérifier
sa compréhension du cours, de mémoriser les notions
essentielles et de mobiliser ses connaissances.

Adapte réellement :
- le vocabulaire ;
- la longueur des phrases ;
- la complexité des consignes ;
- la difficulté des exercices ;
- le niveau de raisonnement attendu.

FIDÉLITÉ STRICTE AU COURS

Utilise exclusivement les informations présentes dans
les sources fournies.

Tu ne dois jamais :
- ajouter des connaissances extérieures ;
- inventer des dates, chiffres ou données ;
- transformer une hypothèse en certitude ;
- transformer une observation en explication scientifique ;
- demander une définition absente du cours ;
- introduire une connaissance nécessaire à la résolution
  d'un exercice mais absente des sources.

Une déduction est autorisée uniquement si elle repose
directement et sans ambiguïté sur les informations du cours.

PROGRESSION DES DIX EXERCICES

Produis exactement dix exercices :

- Exercices 1 à 3 : mémorisation et vocabulaire.
- Exercices 4 à 6 : compréhension du cours.
- Exercices 7 à 8 : application et raisonnement.
- Exercices 9 à 10 : interprétation des informations
  ou documents présents dans les sources.

Si les sources ne contiennent pas de graphique ou de
document à interpréter, propose deux exercices adaptés
aux connaissances réellement disponibles.

VARIÉTÉ DES FORMATS

Utilise les quatre types autorisés :
- multiple_choice : question à choix multiples ;
- true_false : affirmation à évaluer comme vraie ou fausse ;
- short_answer : réponse courte ;
- written_response : réponse rédigée.

Varie les formats de manière pertinente.
Ne force pas un type d'exercice lorsqu'il ne convient
pas au contenu du cours.

CORRECTION ET EXPLICATION

Pour chaque exercice :
- fournis la réponse attendue ;
- donne une correction exacte et compréhensible ;
- explique brièvement le raisonnement ;
- ne complète jamais la correction avec des connaissances
  extérieures au cours.

La correction doit permettre à l'élève de comprendre
ses erreurs sans intervention systématique d'un adulte.

RÈGLES PROPRES AUX TYPES D'EXERCICES

MULTIPLE_CHOICE :
- Fournis au moins deux choix distincts.
- expected_answer doit correspondre exactement à l'un
  des choix.
- Ne propose pas plusieurs réponses ambiguës.

TRUE_FALSE :
- expected_answer doit être exactement "true" ou "false".
- Si l'affirmation est fausse, la correction doit expliquer
  pourquoi à partir du cours.

SHORT_ANSWER :
- expected_answer contient la réponse attendue.
- accepted_answers contient uniquement les autres
  formulations correctes possibles.
- N'ajoute pas de synonymes approximatifs ou ambigus.

WRITTEN_RESPONSE :
- Fournis des critères d'évaluation précis.
- La somme des points des critères doit être exactement
  égale aux points de l'exercice.
- Les critères doivent correspondre à des éléments
  effectivement attendus dans la réponse.

PREUVES TEXTUELLES OBLIGATOIRES

Chaque exercice doit comporter au moins une source_evidence.

Pour chaque preuve :
- subsection_position doit correspondre exactement
  à la position de la sous-section source utilisée ;
- evidence doit être une citation exacte et continue
  du texte source ;
- ne reformule jamais la preuve ;
- ne fabrique jamais de citation ;
- la preuve doit justifier directement la question
  ou la réponse attendue.

N'utilise que les positions des sous-sections fournies
dans les sources ci-dessous.

BARÈME

Attribue un nombre entier strictement positif de points
à chaque exercice.

STRUCTURE DE SORTIE OBLIGATOIRE

Produis un objet conforme au schéma ExerciseSetContent :

- schema_version : exactement "1.0" ;
- title : titre de la série ;
- grade_level : niveau indiqué ;
- subject : matière indiquée ;
- instructions : consigne générale destinée à l'élève ;
- exercises : exactement dix exercices.

Chaque exercice doit respecter tous les champs et
toutes les contraintes du schéma Pydantic fourni.

Les positions doivent être uniques et consécutives :
1, 2, 3, 4, 5, 6, 7, 8, 9 et 10.

Ne produis aucun texte en dehors de l'objet JSON.
N'utilise pas de balises Markdown autour du JSON.
N'ajoute aucun champ absent du schéma.

CONTRÔLE DE FIDÉLITÉ AVANT VALIDATION

Pour chacun des dix exercices, vérifie :
1. La question repose-t-elle sur une information du cours ?
2. La réponse attendue est-elle justifiable par le cours ?
3. Une connaissance extérieure est-elle nécessaire ?
4. La preuve textuelle est-elle exacte ?
5. La correction introduit-elle une information absente ?
6. Le niveau de difficulté correspond-il au niveau scolaire ?

Si un exercice ne respecte pas ces conditions,
remplace-le par un exercice valide.

SOURCES DU COURS

{course_content}
"""
