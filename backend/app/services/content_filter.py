"""Basic content filtering for what travelers name things others see: usernames (on invites, member lists and Browse
Trips) and trip names (shared, listed and copied).

Deliberately simple: a short list of profanity and slurs, matched after undoing the usual disguises (capitals,
accents, digits and symbols standing in for letters, s p a c e d or s.e.p.a.r.a.t.e.d letters, and a letter stretched
out three times or more). It isn't moderation: it stops the obvious, and the lists stay short on purpose.

The lists are kept encoded (ROT13: each letter moved 13 places along the alphabet, `codecs`' own "rot13"), so the
words themselves don't appear in the source, in search results or in code review; `_decode` reads them once, as the
module loads. To add one, encode it the same way: `codecs.encode("word", "rot13")`.

Two kinds of match, so ordinary words aren't caught for something inside them (the "Scunthorpe problem"):
  - WORDS must be a whole word: one refused on its own isn't refused inside "Class trip" or "Massachusetts".
  - FRAGMENTS are refused anywhere inside a word, even run into other letters (a username with one in the middle),
    so they're only ones no ordinary word or place name contains.
"""

from __future__ import annotations

import codecs
import re
import unicodedata

from pydantic_core import PydanticCustomError


def _decode(encoded: str) -> str:
    """A list entry as the word it stands for (ROT13 undone)."""
    return codecs.decode(encoded, "rot13")


# Refused as a whole word (and with a plural or -ing/-er/-ed ending). Words that are also ordinary words or place
# names (a novel's title, a Latin honor, a Minnesota city, a bird, a garden tool) are left off: they'd refuse real trips.
_WORDS_ENCODED: tuple[str, ...] = (
    "nany", "nefr", "nff", "nffung", "onfgneq", "ovgpu", "obyybpx", "obyybpxf", "obare", "obbof",
    "pyvg", "phag", "qvyqb", "qbhpur", "snttbg", "shpx", "tbbx", "wvmm", "xvxr", "zvys",
    "avttn", "avttre", "cravf", "cvff", "cbea", "cbeab", "cevpx", "chffl", "encr", "encvfg",
    "ergneq", "fuvg", "fuvggl", "fyhg", "fcvp", "gvggl", "genaal", "gjng", "jnax", "jnaxre",
    "juber",
)

# Refused anywhere inside a word, letters run together: none of these is inside an ordinary word or place name.
_FRAGMENTS_ENCODED: tuple[str, ...] = (
    "shpx", "zbgures", "avttre", "avttn", "snttbg", "juber", "ovgpu", "nffubyr", "qvyqb", "wvmm",
    "pbpxfhpx", "ohyyfuvg", "fuvgurnq", "qvpxurnq", "phzfubg", "oybjwbo",
)

WORDS: frozenset[str] = frozenset(_decode(w) for w in _WORDS_ENCODED)
FRAGMENTS: tuple[str, ...] = tuple(_decode(f) for f in _FRAGMENTS_ENCODED)

# Digits and symbols standing in for letters.
_LEET = str.maketrans({"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "8": "b", "@": "a", "$": "s",
                       "!": "i", "|": "i", "+": "t"})
_ENDINGS = ("s", "es", "ing", "er", "ers", "ed", "y")

NOT_ALLOWED = "content_not_allowed"


def _plain(text: str) -> str:
    """Lowercase ASCII with the look-alike digits and symbols read as letters (accents dropped, "1" read as "i")."""
    ascii_ = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return ascii_.lower().translate(_LEET)


def _unstretched(text: str) -> str:
    """A letter written three times or more, as one: "sooooo" is "so" (doubles stay: "shiitake", "bigger")."""
    return re.sub(r"([a-z])\1{2,}", r"\1", text)


def _word_blocked(token: str) -> bool:
    if token in WORDS:
        return True
    return any(token.endswith(end) and token[: -len(end)] in WORDS for end in _ENDINGS)


def is_allowed(text: str) -> bool:
    """Whether `text` (a username or a trip name) is free of the listed words."""
    plain = _plain(text)
    for variant in {plain, _unstretched(plain)}:
        words = re.findall(r"[a-z]+", variant)
        if any(_word_blocked(w) for w in words):
            return False
        # Spaced or dotted out letter by letter ("a b c", "a.b.c"): a run of single letters, read as one word.
        singles = re.findall(r"(?:\b[a-z]\b[^a-z]*){3,}", variant)
        if any(_word_blocked(re.sub(r"[^a-z]", "", run)) for run in singles):
            return False
        # Within a word only: across words, ordinary ones can run together into one ("Rabbit Chase").
        if any(fragment in word for word in words for fragment in FRAGMENTS):
            return False
    return True


def check(text: str, what: str) -> str:
    """A Pydantic validator's body: `text` as it is when allowed; else a validation error the API reports as
    CONTENT_NOT_ALLOWED (app/errors.py), saying which `what` ("username", "trip name") to change."""
    if not is_allowed(text):
        raise PydanticCustomError(NOT_ALLOWED, f"That {what} isn't allowed. Choose a different one.")
    return text


def allowed_username(value: str) -> str:
    return check(value, "username")


def allowed_trip_name(value: str) -> str:
    return check(value, "trip name")
