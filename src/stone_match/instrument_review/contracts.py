from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class Swap:
    """A work zone replaced its measuring instrument at a point in time."""
    zone: str
    device: str
    swapped: datetime


@dataclass(frozen=True)
class Plate:
    """A certified reference plate measured on the replacement instrument."""
    plate: str
    zone: str
    certified: tuple[float, ...]
    readings: tuple[float, ...]
    observed: datetime
    received: datetime
