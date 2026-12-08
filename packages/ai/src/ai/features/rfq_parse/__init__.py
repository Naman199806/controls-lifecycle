"""RFQ quote reading (brief 98): turn a supplier's pasted or forwarded reply into quote fields, each with the
exact words it came from. The buyer confirms every field; rules.sourcing compares only confirmed quotes.

AI extracts and cites; it never chooses a supplier and never says a part is compatible or safe to install.
"""
from ai.features.rfq_parse.parse import (
    AI_LABEL, FEATURE, FIELDS, MAX_TEXT, SYSTEM_PROMPT, AiStatus, CitedValue, DroppedValue, ExtractedQuote,
    QuoteExtraction, RequestedLine, parse_quote,
)

__all__ = ["AI_LABEL", "FEATURE", "FIELDS", "MAX_TEXT", "SYSTEM_PROMPT", "AiStatus", "CitedValue", "DroppedValue",
           "ExtractedQuote", "QuoteExtraction", "RequestedLine", "parse_quote"]
