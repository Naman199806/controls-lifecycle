"""Edge normaliser (brief 292): the same fixed rules as ``rules.ingest_guards``, applied as readings stream in.

The collector may not import ``rules`` (it talks to the API over HTTP only), so the small stateful half lives here: one
``Normaliser`` per connection, one ``TagNorm`` per mapped tag (unit, scale, physical range, counter width). It never
writes to a plant system. Wiring it into ``collector.mapping.runner.on_value`` is an integration note in the PR.
"""
from .normaliser import Normalised, Normaliser, TagNorm

__all__ = ["Normalised", "Normaliser", "TagNorm"]
