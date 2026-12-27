"""A stand-in for the model and its three packages. It knows some words that mean the same, and counts the others.

This file goes into the stand-in packages too, so it needs nothing but Python itself.
"""

import os
import re
import time
import zlib

SAME = {"boat": "ferry", "departure": "leaves", "departs": "leaves", "color": "paint", "guard": "keeper"}
SMALL = {"the", "a", "an", "of", "at", "is", "when", "does", "every", "day"}
# This word breaks the stand-in.
BREAKS = "kaboom"
PLACES = 4096


def ids(text):
    words = re.findall(r"\w+", text.rsplit("Query:", 1)[-1].lower())
    return [number(SAME.get(word, word)) for word in words if word not in SMALL]


def number(word):
    return zlib.crc32(word.encode())


def numbers(ids):
    time.sleep(float(os.environ.get("MODEL_SECONDS", 0)))
    if number(BREAKS) in ids:
        raise RuntimeError("the stand-in is broken")
    places = [one % PLACES for one in ids]
    return [places.count(place) + 0.0001 for place in range(PLACES)]
