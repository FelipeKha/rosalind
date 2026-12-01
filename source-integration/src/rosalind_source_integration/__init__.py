"""Rosalind source integration service.

Runs in the compute plane: reads a source (initial Stalwart JMAP), persists
source envelopes and lifecycle state in each user's personal data environment,
and emits durable events for downstream processing.
"""

__version__ = "0.1.0"
