"""Public matching entry point. Historical v2 arithmetic is retained for evaluation only."""
from .matching_v3 import SCORING_VERSION, evaluate_directions, evaluate_match

__all__ = ["SCORING_VERSION", "evaluate_match", "evaluate_directions"]
