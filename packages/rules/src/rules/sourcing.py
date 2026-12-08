"""Deterministic sourcing rules for parts quotes (brief 98).

A buyer sends one RFQ (request for quote) for a part to several suppliers from the tenant's own list and gets
quotes back: price, lead time, condition (new / surplus / refurbished / used), warranty. This module compares
the quotes of one RFQ line with fixed rules:

* ``compare_quotes``: per quote, the risk flags (each with a severity and a cited source), whether it is
  acceptable (no blocking flag), the total price and the arrival date; then the cheapest acceptable and the
  fastest acceptable quote. Quotes in another currency are never converted: they are flagged and left out
  of "cheapest".
* Counterfeit-risk rules for the grey market: a supplier that is not an authorized distributor of the
  part's manufacturer and gives no traceability is "grey market". On a safety part that blocks; so does a
  safety part with no warranty. A price far below the other quotes is a known counterfeit indicator.
* ``check_decision``: a person may only choose a quote these rules call acceptable.

The rules compare; a person decides and buys through their own channel. Nothing here places an order, takes
a payment, calls a model, reads the clock or touches I/O, and nothing here says a part is compatible or safe
to install: a different catalog number blocks, a different series points to the replacement rule verdict.
"""
from __future__ import annotations

from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from statistics import median
from typing import Literal, Optional, Sequence

from parser.core import normalize_catalog_number
from pydantic import BaseModel, ConfigDict, Field, field_validator

POLICY_VERSION = "sourcing-1.0"
NOTICE = ("Comparison only. Racklore places no orders and takes no payments: the buyer purchases through their own "
          "channel and records the decision here.")

CONDITIONS: tuple[str, ...] = ("new", "surplus", "refurbished", "used")
SUPPLIER_KINDS: tuple[str, ...] = ("authorized", "refurbisher", "surplus", "other")
Condition = Literal["new", "surplus", "refurbished", "used"]
SupplierKind = Literal["authorized", "refurbisher", "surplus", "other"]
Severity = Literal["block", "warn", "info"]

PRICE_FAR_BELOW = Decimal("0.5")      # below half the median of the other quotes
MIN_OTHERS_FOR_PRICE = 2
MAX_QUOTES = 50

SRC_COUNTERFEIT = ("SAE AS6081 (fraudulent / counterfeit electronic parts: avoidance, detection, mitigation, "
                   "distributors) and SAE AS5553 (counterfeit EEE parts: avoidance for buyers): buy from the "
                   "manufacturer or its authorized distributors; independent sources need traceability to the "
                   "manufacturer.")
SRC_SAFETY = ("ISO 13849-1 / ISO 13849-2 and IEC 62061 (safety-related parts of control systems): a safety "
              "function keeps its validated performance only with the specified part from a traceable source. "
              "Manufacturers' counterfeit notices say the same: buy safety components through authorized channels.")
SRC_WARRANTY = "Purchasing policy (this rule set): a part with no warranty has no remedy if it fails on arrival."
SRC_RFQ = "The buyer's RFQ (part, quantity, need-by date, allowed conditions)."
SRC_CATALOG = ("Catalog numbers compared with parser.core.normalize_catalog_number. Only the replacement rules "
               "(rules.engine, 'Check replacement') may say a different part or series fits.")
SRC_QUOTE = "The supplier's quote as confirmed by the buyer."
SRC_PRICE = ("SAE AS6081 and AS5553 list a price well below the market as a counterfeit indicator. Here: below "
             "half the median of the other quotes for the same line.")


class SourcingInputError(ValueError):
    """An input these rules cannot use, or a decision they refuse. The API answers 422."""

    def __init__(self, message: str, *, field: Optional[str] = None):
        super().__init__(message)
        self.message = message
        self.field = field


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SourcingRuleRequirement(_M):
    """What the RFQ line asks for."""
    catalog_number: str = Field(min_length=1, max_length=100)
    manufacturer: Optional[str] = Field(default=None, max_length=200)
    quantity: int = Field(ge=1, le=100_000)
    need_by: Optional[date] = None
    conditions_allowed: list[Condition] = Field(min_length=1, max_length=4)
    safety_part: bool = False
    currency: str = Field(default="USD", min_length=3, max_length=3)

    @field_validator("currency")
    @classmethod
    def _upper(cls, v: str) -> str:
        return v.upper()


class Quote(_M):
    """One supplier's answer for one RFQ line. Fields may be unknown (None) until the buyer fills them."""
    id: str = Field(min_length=1, max_length=64)
    supplier_id: str = Field(min_length=1, max_length=64)
    supplier_name: str = Field(default="", max_length=200)
    supplier_kind: SupplierKind = "other"
    supplier_authorized_for: list[str] = Field(default_factory=list, max_length=50)
    catalog_number: Optional[str] = Field(default=None, max_length=100)
    condition: Optional[Condition] = None
    unit_price: Optional[Decimal] = Field(default=None, ge=0, max_digits=14, decimal_places=4)
    currency: Optional[str] = Field(default=None, min_length=3, max_length=3)
    quantity_available: Optional[int] = Field(default=None, ge=0, le=1_000_000)
    lead_time_days: Optional[int] = Field(default=None, ge=0, le=3650)
    warranty_months: Optional[int] = Field(default=None, ge=0, le=240)
    traceable: Optional[bool] = Field(default=None, description="Certificate of conformance / traceable to the OEM")
    valid_until: Optional[date] = None
    confirmed: bool = Field(default=False, description="A person confirmed the fields (AI extraction is not enough)")


class Flag(_M):
    code: str
    severity: Severity
    message: str
    source: str


class QuoteResult(_M):
    quote_id: str
    supplier_id: str
    supplier_name: str
    authorized: bool
    acceptable: bool = Field(description="No blocking flag: a person may choose it")
    flags: list[Flag]
    condition: Optional[Condition]
    unit_price: Optional[Decimal]
    currency: Optional[str]
    total_price: Optional[Decimal] = Field(description="unit price x requested quantity, in the quote's currency")
    lead_time_days: Optional[int]
    arrives_on: Optional[date]
    meets_need_by: Optional[bool]
    warranty_months: Optional[int]


class Comparison(_M):
    requirement: SourcingRuleRequirement
    quotes: list[QuoteResult]
    cheapest_acceptable: Optional[str] = Field(description="quote id")
    fastest_acceptable: Optional[str] = Field(description="quote id")
    notes: list[str]
    policy_version: str = POLICY_VERSION
    notice: str = NOTICE


class RuleInfo(_M):
    code: str
    severity: str
    description: str
    source: str


class Policy(_M):
    version: str
    conditions: list[str]
    supplier_kinds: list[str]
    rules: list[RuleInfo]
    notice: str


RULES: tuple[RuleInfo, ...] = (
    RuleInfo(code="not_confirmed", severity="block", source=SRC_QUOTE,
             description="Extracted from a supplier reply but not confirmed by a person yet."),
    RuleInfo(code="no_price", severity="block", source=SRC_QUOTE, description="The quote has no unit price."),
    RuleInfo(code="condition_unknown", severity="block", source=SRC_RFQ,
             description="The condition (new, surplus, refurbished, used) is not stated."),
    RuleInfo(code="condition_not_allowed", severity="block", source=SRC_RFQ,
             description="The condition is not one the RFQ allows."),
    RuleInfo(code="catalog_mismatch", severity="block", source=SRC_CATALOG,
             description="The quoted catalog number is a different part."),
    RuleInfo(code="series_differs", severity="warn", source=SRC_CATALOG,
             description="Same part, different series: check the replacement rule verdict before buying."),
    RuleInfo(code="unknown_source_safety", severity="block", source=SRC_SAFETY,
             description="Safety part from a supplier that is not authorized and gives no traceability."),
    RuleInfo(code="grey_market", severity="warn", source=SRC_COUNTERFEIT,
             description="Not an authorized distributor for this manufacturer and no traceability (grey market)."),
    RuleInfo(code="no_warranty", severity="warn / block on safety parts", source=SRC_WARRANTY,
             description="No warranty stated, or none given."),
    RuleInfo(code="price_far_below", severity="warn", source=SRC_PRICE,
             description="Price far below the other quotes for the same line."),
    RuleInfo(code="currency_differs", severity="warn", source=SRC_RFQ,
             description="Quoted in another currency: not converted, so not compared on price."),
    RuleInfo(code="late", severity="warn", source=SRC_RFQ, description="Arrives after the need-by date."),
    RuleInfo(code="short_quantity", severity="warn", source=SRC_RFQ,
             description="The supplier has fewer than the quantity asked for."),
    RuleInfo(code="expired", severity="warn", source=SRC_QUOTE, description="The quote's validity date has passed."),
    RuleInfo(code="lead_time_unknown", severity="info", source=SRC_QUOTE,
             description="No lead time: the arrival date is unknown, so it cannot be the fastest."),
    RuleInfo(code="catalog_not_stated", severity="info", source=SRC_QUOTE,
             description="The quote does not repeat the catalog number."),
)
_RULE = {r.code: r for r in RULES}


def policy() -> Policy:
    return Policy(version=POLICY_VERSION, conditions=list(CONDITIONS), supplier_kinds=list(SUPPLIER_KINDS),
                  rules=list(RULES), notice=NOTICE)


def is_authorized(kind: str, authorized_for: Sequence[str], manufacturer: Optional[str]) -> bool:
    """An authorized distributor (or the manufacturer) for this part's manufacturer. An empty brand list means
    the supplier is authorized for every brand it sells (e.g. the manufacturer's own store)."""
    if kind != "authorized":
        return False
    if not authorized_for or not manufacturer:
        return True
    want = manufacturer.strip().casefold()
    return any(b.strip().casefold() == want for b in authorized_for)


def _flag(code: str, message: str, *, severity: Optional[Severity] = None) -> Flag:
    r = _RULE[code]
    sev = severity or ("block" if r.severity.startswith("block") else r.severity)   # type: ignore[assignment]
    return Flag(code=code, severity=sev, message=message, source=r.source)


def _money(v: Decimal) -> Decimal:
    return v.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _quote_flags(req: SourcingRuleRequirement, q: Quote, today: date, others: list[Decimal], authorized: bool) -> list[Flag]:
    out: list[Flag] = []
    cur = (q.currency or req.currency).upper()
    if not q.confirmed:
        out.append(_flag("not_confirmed", "Confirm the extracted fields before comparing this quote."))
    if q.unit_price is None:
        out.append(_flag("no_price", "No unit price: ask the supplier for one."))
    if q.condition is None:
        out.append(_flag("condition_unknown", "Condition not stated: ask whether it is new, surplus, refurbished or used."))
    elif q.condition not in req.conditions_allowed:
        out.append(_flag("condition_not_allowed", f"Condition {q.condition} is not allowed on this RFQ "
                                                  f"(allowed: {', '.join(req.conditions_allowed)})."))
    if q.catalog_number and q.catalog_number.strip():
        want_base, want_series = normalize_catalog_number(req.catalog_number)
        got_base, got_series = normalize_catalog_number(q.catalog_number)
        if got_base != want_base:
            out.append(_flag("catalog_mismatch", f"Quoted {q.catalog_number.strip()}, a different part from "
                                                 f"{req.catalog_number}. Use 'Check replacement' for a rule verdict."))
        elif want_series and got_series and got_series != want_series:
            out.append(_flag("series_differs", f"Series {got_series} quoted, series {want_series} asked for. "
                                               f"Check the replacement rule verdict before buying."))
    else:
        out.append(_flag("catalog_not_stated", "The quote does not repeat the catalog number; confirm it with the supplier."))
    traced = q.traceable is True
    if not authorized and not traced:
        if req.safety_part:
            out.append(_flag("unknown_source_safety", "Safety part from a supplier that is not an authorized "
                                                      "distributor and gives no traceability to the manufacturer."))
        else:
            out.append(_flag("grey_market", "Not an authorized distributor for this manufacturer and no "
                                            "traceability given: counterfeit risk (grey market)."))
    if not q.warranty_months:
        stated = "No warranty given" if q.warranty_months == 0 else "No warranty stated"
        if req.safety_part:
            out.append(_flag("no_warranty", f"{stated} on a safety part.", severity="block"))
        else:
            out.append(_flag("no_warranty", f"{stated}.", severity="warn"))
    if q.unit_price is not None and cur == req.currency and len(others) >= MIN_OTHERS_FOR_PRICE:
        mid = Decimal(median(others))
        if mid > 0 and q.unit_price < mid * PRICE_FAR_BELOW:
            out.append(_flag("price_far_below", f"{_money(q.unit_price)} {cur} is less than half the median of the "
                                                f"other quotes ({_money(mid)} {cur}): a counterfeit indicator."))
    if cur != req.currency:
        out.append(_flag("currency_differs", f"Quoted in {cur}, the RFQ is in {req.currency}: not converted, "
                                             f"not compared on price."))
    if q.lead_time_days is None:
        out.append(_flag("lead_time_unknown", "No lead time: ask the supplier when it ships."))
    elif req.need_by is not None and today + timedelta(days=q.lead_time_days) > req.need_by:
        out.append(_flag("late", f"Arrives {today + timedelta(days=q.lead_time_days)}, after the need-by date "
                                 f"{req.need_by}."))
    if q.quantity_available is not None and q.quantity_available < req.quantity:
        out.append(_flag("short_quantity", f"{q.quantity_available} available, {req.quantity} asked for."))
    if q.valid_until is not None and q.valid_until < today:
        out.append(_flag("expired", f"Quote valid until {q.valid_until}: ask for a fresh one."))
    return out


def compare_quotes(req: SourcingRuleRequirement, quotes: Sequence[Quote], *, today: date) -> Comparison:
    """Flags per quote and the cheapest / fastest acceptable quote. ``today`` is passed in (no clock here)."""
    if len(quotes) > MAX_QUOTES:
        raise SourcingInputError(f"at most {MAX_QUOTES} quotes per line", field="quotes")
    priced = {q.id: q.unit_price for q in quotes
              if q.unit_price is not None and (q.currency or req.currency).upper() == req.currency and q.confirmed}
    results: list[QuoteResult] = []
    for q in quotes:
        auth = is_authorized(q.supplier_kind, q.supplier_authorized_for, req.manufacturer)
        others = [v for k, v in priced.items() if k != q.id]
        fl = _quote_flags(req, q, today, others, auth)
        arrives = today + timedelta(days=q.lead_time_days) if q.lead_time_days is not None else None
        meets = None if arrives is None or req.need_by is None else arrives <= req.need_by
        results.append(QuoteResult(
            quote_id=q.id, supplier_id=q.supplier_id, supplier_name=q.supplier_name, authorized=auth,
            acceptable=not any(f.severity == "block" for f in fl), flags=fl, condition=q.condition,
            unit_price=q.unit_price, currency=(q.currency or req.currency).upper(),
            total_price=_money(q.unit_price * req.quantity) if q.unit_price is not None else None,
            lead_time_days=q.lead_time_days, arrives_on=arrives, meets_need_by=meets,
            warranty_months=q.warranty_months))
    notes: list[str] = []
    pool = [r for r in results if r.acceptable and r.currency == req.currency and r.total_price is not None]
    on_time = [r for r in pool if r.meets_need_by is not False]
    if req.need_by is not None and pool and not [r for r in pool if r.meets_need_by]:
        notes.append(f"No acceptable quote is known to arrive by the need-by date {req.need_by}.")
    base = on_time or pool
    cheapest = min(base, key=lambda r: (r.total_price, r.arrives_on or date.max, r.quote_id)) if base else None
    timed = [r for r in results if r.acceptable and r.arrives_on is not None]
    fastest = min(timed, key=lambda r: (r.arrives_on, r.total_price if r.currency == req.currency and
                                        r.total_price is not None else Decimal("Infinity"), r.quote_id)) \
        if timed else None
    if not any(r.acceptable for r in results) and results:
        notes.append("No quote is acceptable yet: see the blocking flags.")
    return Comparison(requirement=req, quotes=results, cheapest_acceptable=cheapest.quote_id if cheapest else None,
                      fastest_acceptable=fastest.quote_id if fastest else None, notes=notes)


def check_decision(comparison: Comparison, quote_id: str) -> QuoteResult:
    """The quote a person chose, if these rules call it acceptable; otherwise why not."""
    for r in comparison.quotes:
        if r.quote_id == quote_id:
            if not r.acceptable:
                why = "; ".join(f.message for f in r.flags if f.severity == "block")
                raise SourcingInputError(f"This quote cannot be chosen: {why}", field="quote_id")
            return r
    raise SourcingInputError("That quote is not part of this RFQ line", field="quote_id")


__all__ = ["CONDITIONS", "NOTICE", "POLICY_VERSION", "RULES", "SUPPLIER_KINDS", "Comparison", "Condition", "Flag",
           "Policy", "Quote", "QuoteResult", "SourcingRuleRequirement", "RuleInfo", "SourcingInputError", "SupplierKind",
           "check_decision", "compare_quotes", "is_authorized", "policy"]

# Old names kept as aliases: the classes were renamed so OpenAPI schema names stay unique.
Requirement = SourcingRuleRequirement
