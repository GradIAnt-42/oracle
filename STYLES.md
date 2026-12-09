# STYLES.md — Conventions d'écriture des scripts Python

Ce document décrit le style de rédaction des scripts Python à appliquer dans ce projet
(et, plus largement, dans tous les projets de l'auteur). Il sert de référence unique pour
tout nouveau code ou toute modification de code existant.

> **Principe directeur :** le code doit se lire comme une phrase. On privilégie l'intention
> explicite à la brièveté, et la documentation du type dans la docstring plutôt que dans la
> signature.

---

## 1. Imports en tête de fichier

Tous les `import` sont regroupés **en haut du script**, jamais à l'intérieur d'une fonction
ou d'un bloc.

```python
import datetime
```

**Seule exception tolérée :** un import différé pour une vraie nécessité technique (casser un
cycle d'import, dépendance optionnelle). Dans ce cas, l'import est **commenté** pour justifier
sa position.

```python
def load_optional_backend():
    # Deferred import: the heavy backend is only needed on demand
    import pandas
    ...
```

---

## 2. Nommage : explicite, par verbe, en `snake_case` strict

- **Fonctions** nommées par un **verbe d'action** qui décrit ce qu'elles font :
  `get_current_timestamp`, `calculate_time_difference`, `subtract_time_delta`,
  `create_timestamp`.
- **Variables** explicites, l'intention prime sur la longueur : `nombre_clients_actifs`
  plutôt que `n` ou `tmp`.
- **`snake_case` strict partout**, y compris sur les suffixes composés.

```python
# ✅ Correct
def get_date_info(date):
    ...

# ❌ À éviter — camelCase sur le suffixe
def get_dateInfo(date):
    ...
```

> **Note :** le code de référence historique (`timestamp.py`) contient encore quelques noms
> en camelCase (`get_dateInfo`, `get_formatedDate`, `get_unformatedDate`). Ce sont des
> exceptions à corriger, **pas** un modèle à suivre. La règle canonique est le `snake_case`
> strict.

---

## 3. Pas d'annotations de type dans la signature — le type va dans la docstring

On **n'utilise pas** les annotations `:` sur les paramètres ni sur le retour. Le type est
documenté **dans la docstring**, au format Google :

- `Args:` → `nom (type): description`
- `Returns:` → `type: description`

```python
# ✅ Correct — pas d'annotations, types dans la docstring
def get_dateinfo(date):
    """
    Retrieves date information from a string.

    Args:
        date (str): The date as a string in "YYYY-MM-DD" format.

    Returns:
        tuple[int, int, int]: A tuple containing the year, month, and day.
    """

    year, month, day = date.split(sep='-')
    return int(year), int(month), int(day)
```

```python
# ❌ À éviter — annotations de type dans la signature
def get_dateinfo(date: str) -> tuple[int, int, int]:
    ...
```

Les types complexes sont décrits précisément dans la docstring
(`tuple[str, str]`, `tuple[int, int, int]`, `datetime.datetime`, …).

---

## 4. Tout est rédigé en anglais

Descriptions, docstrings et commentaires sont **en anglais**, même quand l'échange avec
l'auteur se fait en français.

```python
def get_timestamp(str_timestamp):
    """
    Retrieves the timestamp from a string.

    Args:
        str_timestamp (str): The timestamp as a string.

    Returns:
        datetime.datetime: The timestamp as a datetime object.
    """

    # Remove milliseconds from the timestamp
    # because they are not supported by datetime.fromisoformat()
    str_timestamp_formated = str_timestamp.split(sep='.')[0]
    timestamp = datetime.datetime.fromisoformat(str_timestamp_formated)
    return timestamp
```

---

## 5. Conventions de mise en forme complémentaires

Observées et imposées dans le code de référence :

### En-têtes de section
Chaque groupe logique de fonctions est introduit par un en-tête en commentaire :

```python
### Timestamp Tools ###
```

### Une ligne vide après la docstring
Le corps de la fonction est toujours séparé de sa docstring par **une ligne vide**.

```python
def get_current_timestamp():
    """
    Retrieves the current timestamp.

    Returns:
        datetime.datetime: The current timestamp as a datetime object.
    """

    return datetime.datetime.now()
```

### Constantes en `UPPER_CASE`, même locales
Une constante reste en `UPPER_CASE` même définie à l'intérieur d'une fonction :

```python
def get_formated_date(date):
    """
    Formats the date to "YYYY-MMM-DD" format.

    Args:
        date (str): The date as a string in "YYYY-MM-DD" format.

    Returns:
        str: The formatted date in "YYYY-MMM-DD" format.
    """

    MONTH = {"01": "Jan", "02": "Feb", "03": "Mar", "04": "Apr", "05": "May", "06": "Jun",
             "07": "Jul", "08": "Aug", "09": "Sep", "10": "Oct", "11": "Nov", "12": "Dec"}
    year, month, day = date.split(sep='-')
    return f"{year}-{MONTH[month]}-{day}"
```

### Mots-clés explicites dans les appels
On nomme explicitement les arguments là où cela clarifie l'intention :

```python
str_timestamp.split(sep='.')      # ✅ plutôt que .split('.')
```

### Arguments par défaut inline
Les valeurs par défaut sont déclarées directement dans la signature :

```python
def subtract_time_delta(timestamp, hours=0, minutes=0, seconds=0):
    ...
```

---

## 6. Modèle de référence complet

Le squelette type d'une fonction conforme :

```python
import datetime


### Section Name ###

def verb_target_object(argument_one, optional_argument=0):
    """
    Short sentence describing what the function does.

    Args:
        argument_one (type): Description of the argument.
        optional_argument (type): Description of the optional argument.

    Returns:
        type: Description of the returned value.
    """

    # Inline comment in English explaining a non-obvious step
    result = compute_something(argument_one)
    return result
```

---

## Récapitulatif (checklist)

| Règle | Exigence |
|-------|----------|
| Imports | Tous en tête ; import différé seulement si commenté |
| Nommage fonctions | Verbe d'action, `snake_case` strict |
| Nommage variables | Explicite, intention > brièveté |
| Annotations de type | **Aucune** dans la signature |
| Types | Documentés dans la docstring (`Args:` / `Returns:`) |
| Langue | Anglais (docstrings, commentaires) |
| En-têtes de section | `### Nom Section ###` |
| Après docstring | Une ligne vide avant le corps |
| Constantes | `UPPER_CASE`, même locales |
| Mots-clés d'appel | Explicites (`split(sep='.')`) |
</content>
</invoke>
