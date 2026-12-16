"""Drone detection model (not connected yet)."""


def load():
    """Load the model once at start-up (None = no model yet)."""
    return None


def predict(model, audio, rate):
    """Return the drone probability 0..1 for 16-bit mono PCM audio at `rate` Hz."""
    raise NotImplementedError("model.predict() is not written yet")
