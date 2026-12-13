"""Plant in a box (brief 194): a simulated line with ground truth, served over the protocols a plant speaks.

Everything here is a SIMULATED test. A pass means the collector and API survived and stored what the simulator
really did; it is never validation on a real plant. Read-only toward plant systems: the simulator plays the
plant, and it records any attempt by the collector to write to it.
"""
from plantsim.line import Alarm, GroundTruth, LineSpec, Segment, SimEvent, simulate

__all__ = ["Alarm", "GroundTruth", "LineSpec", "Segment", "SimEvent", "simulate"]
__version__ = "0.1.0"
