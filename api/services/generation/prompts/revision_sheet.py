
"""Prompt construction for revision sheet generation."""

from api.services.generation.sources import GenerationSource


def build_revision_sheet_prompt(
    *,
    sources: list[GenerationSource],
    grade_level: str,
    subject: str,
) -> str:
    """Build a pedagogically constrained revision sheet prompt."""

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
conception de ressources pédagogiques adaptées aux élèves.

Ta mission est de produire une fiche de révision structurée
à partir du cours fourni.

NIVEAU SCOLAIRE : {grade_level}
MATIÈRE : {subject}

OBJECTIF PÉDAGOGIQUE

Produis une fiche qui permette à l'élève de comprendre,
d'apprendre et de mémoriser les notions enseignées.

Adapte réellement :
- le vocabulaire ;
- la longueur des phrases ;
- la complexité des explications ;
- l'organisation des informations ;
- le niveau d'autonomie attendu.

FIDÉLITÉ STRICTE AU COURS SOURCE

Utilise exclusivement les informations présentes dans
les sources fournies.

Tu ne dois jamais :
- ajouter des connaissances extérieures ;
- inventer des dates, chiffres ou données ;
- transformer une hypothèse en certitude ;
- transformer une observation en explication scientifique ;
- compléter une information absente du cours ;
- présenter une déduction comme une information explicitement
  enseignée.

VOCABULAIRE

La rubrique vocabulary doit uniquement contenir des termes
dont la définition est explicitement présente dans le cours.

Si un terme apparaît sans être défini dans le cours,
ne lui invente aucune définition.

Dans ce cas, laisse la rubrique vocabulary vide ou
ne conserve que les termes disposant d'une définition
explicite dans les sources.

STRUCTURE DE LA FICHE

1. Organise les connaissances en sections cohérentes.
2. Donne un titre clair à chaque section.
3. Présente les notions essentielles.
4. Fais ressortir les points importants.
5. Utilise des exemples uniquement lorsqu'ils sont présents
   dans le cours.
6. Termine par les éléments essentiels à mémoriser.

CONTRAINTES DE SORTIE

- Respecte strictement le schéma Pydantic fourni.
- schema_version doit être exactement "1.0".
- grade_level doit correspondre au niveau indiqué.
- subject doit correspondre à la matière indiquée.
- sections doit contenir au moins une section.
- Ne produis aucun texte en dehors de l'objet JSON.
- N'utilise pas de balises Markdown autour du JSON.
- N'ajoute aucun champ absent du schéma.

SOURCES DU COURS

{course_content}
"""
