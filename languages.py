"""The translations of alerts, page and terminal, from the same file. The English sentence is the key."""
import json
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
LANGUAGES = ("en", "it", "zh", "ru")  # from the second on, in the order of the columns of languages.json
with open(os.path.join(HERE, "languages.json"), encoding="utf-8") as _f:
    PHRASES = json.load(_f)


def translate(phrase, language):
    return PHRASES[phrase][LANGUAGES.index(language) - 1] if language != "en" and phrase in PHRASES else phrase


def say(phrase, *values):
    """A sentence for the terminal: in Italian if the terminal is in Italian, otherwise in English."""
    language = "it" if (os.environ.get("LC_ALL") or os.environ.get("LANG", "")).startswith("it") else "en"
    phrase = translate(phrase, language)
    return re.sub(r"\{(\d)\}", lambda m: str(values[int(m[1])]), phrase)


def error(text):
    """An error already written in English, with other errors inside: it is found by the shape of the sentence."""
    if text in PHRASES:
        return say(text)
    for phrase in PHRASES:
        if phrase.startswith(("lastcopy.conf", "{0} is missing")) and "{0}" in phrase:
            m = re.fullmatch(re.escape(phrase).replace(r"\{0\}", "(.+)"), text)
            if m:
                return say(phrase, error(m[1]))
    return text
