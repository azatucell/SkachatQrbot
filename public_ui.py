"""User-visible language hygiene. Internal service names are never displayed."""
from __future__ import annotations
import re

_AI = re.compile(r"(?i)(?:gro[qk]|гро[кқ])(?:\.(?:com|ai))?")
_REPO = re.compile(r"(?i)(?:git[\s_-]*hub|гит[хһ][ауы]б)(?:\.com)?")


def has_hidden_name(text: str) -> bool:
    return bool(_AI.search(text) or _REPO.search(text))


def public_text(text: str, language: str = "uz") -> str:
    names = {"uz":("AI xizmati","kod xizmati"),
             "kaa":("AI xızmeti","kod xızmeti"),
             "ru":("AI-сервис","сервис кода")}
    ai, repo = names.get(language, names["uz"])
    return _REPO.sub(repo, _AI.sub(ai, str(text)))
