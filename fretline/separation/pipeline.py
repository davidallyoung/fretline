"""Separate instruments with Mega and isolate electric guitar positions."""
from fretline.separation import mega, spatial
from fretline.telemetry import stage

STEMS = (*mega.STEMS, *spatial.PARTS)


def separate(mix, work, update):
    names = mega.separate(mix, work, lambda f: update("Analyzing 53 instrument categories", f))
    if not names:
        raise ValueError("No active instruments found. Try a different recording.")
    if "electric-guitar" in names:
        with stage("stems.spatial"):
            spatial.split_spatial(work / "electric-guitar.wav", work,
                                  lambda f: update("Isolating electric guitar positions", f))
