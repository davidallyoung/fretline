"""Route the mix to a separator and run the applicable guitar analyses."""
import logging

from fretline.separation import lead, mega, spatial, sw

logger = logging.getLogger(__name__)
MODELS = {"mega": (*mega.STEMS, *spatial.PARTS),
          "sw": (*sw.STEMS, "lead", "rhythm", *spatial.PARTS)}


def separate(mix, work, model, update):
    """Write stems to the staging directory and return any optional-pass warning."""
    if model == "mega":
        names = mega.separate(mix, work, lambda f: update("Analyzing 53 instrument categories", f))
        if not names:
            raise ValueError("No active instruments found. Try another separator.")
        if "electric-guitar" in names:
            spatial.split_spatial(work / "electric-guitar.wav", work,
                                  lambda f: update("Isolating electric guitar positions", f))
    elif model == "sw":
        sw.separate(mix, work, lambda f: update("Separating six stems with BS-RoFormer", f))
        guitar = work / "guitar.wav"
        # The six primary stems are useful even if the optional guitar pass fails.
        try:
            update("Loading guitar model", 0)
            lead.split_roles(guitar, work, lambda f: update("Estimating lead and rhythm", f))
            spatial.split_spatial(guitar, work, lambda f: update("Isolating stereo positions", f))
        except Exception:
            logger.exception("Guitar estimates unavailable")
            return "Some guitar estimates failed. The main instrument tracks are available."
    else:
        raise ValueError("Choose a supported separator.")
