"""What a source is about. The words of each topic are in topics.json: that is the only file to edit to change them."""
import json
import os
import re
from functools import lru_cache

with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "topics.json"), encoding="utf-8") as f:
    TOPICS = json.load(f)


def renew(newer):
    """Newer words for the topics this version knows. An unknown topic is skipped: the page could not translate its name."""
    words = {t["id"]: t["words"] for t in newer if t["id"] in RULES}
    RULES.update({k: _rule(w) for k, w in words.items()})
    of.cache_clear()


def _rule(words):
    """'climat*' matches every word that starts that way. A hyphen also stands for a space."""
    pieces = [re.escape(p.rstrip("*")).replace(r"\-", "[ -]") + (r"\w*" if p.endswith("*") else "") for p in words.split()]
    return re.compile(rf"(?<![\w])(?:{'|'.join(pieces)})(?!\w)", re.I)


RULES = {a["id"]: _rule(a["words"]) for a in TOPICS}


@lru_cache(maxsize=4096)  # the page asks for the list often, and redoing the work is noticeable on a Raspberry
def of(main_text, fallback=""):
    """The topics found in title and tags. The description is used only if nothing is found there."""
    for text in (main_text, fallback):
        found = [a for a, rule in RULES.items() if rule.search(text)]
        if found:
            return found
    return []
