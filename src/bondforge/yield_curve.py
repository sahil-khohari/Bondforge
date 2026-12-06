"""Deterministic Yield Curve construction, conversion, interpolation, forward rates, and validation (Phase 3)."""

from __future__ import annotations

from bisect import bisect_right
from datetime import date, datetime
from decimal import Decimal, localcontext
from enum import Enum
from typing import Sequence

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, field_validator, model_validator

from bondforge.conventions import DECIMAL_PRECISION, year_fraction
from bondforge.exceptions import CurveArbitrageError, ValidationError
from bondforge.market_data import MarketSnapshot, QuoteConvention
from bondforge.models import CompoundingConvention, DayCountConvention


class InterpolationMethod(str, Enum):
    """Supported deterministic curve interpolation schemes."""

    LINEAR_ZERO = "LINEAR_ZERO"
    LOG_LINEAR_DF = "LOG_LINEAR_DF"


class ExtrapolationPolicy(str, Enum):
    """Explicit handling policy for maturities outside the observed node range."""

    NONE = "NONE"
    FLAT_FORWARD = "FLAT_FORWARD"


class ForwardCompounding(str, Enum):
    """Compounding convention for implied forward interest rates."""

    SIMPLE = "SIMPLE"
    PERIODIC = "PERIODIC"
    CONTINUOUS = "CONTINUOUS"


def _resolve_curve_compounding_freq(
    compounding: CompoundingConvention,
    compounding_frequency: int | None,
) -> int | None:
    if compounding == CompoundingConvention.CONTINUOUS:
        return None
    if compounding_frequency is None or compounding_frequency <= 0:
        raise ValidationError(
            "PERIODIC compounding requires a positive integer compounding_frequency"
        )
    return compounding_frequency


def zero_rate_to_discount_factor(
    zero_rate: Decimal,
    t: Decimal,
    compounding: CompoundingConvention,
    compounding_frequency: int | None = None,
) -> Decimal:
    """Convert an annualized zero rate at year fraction `t` into a discount factor using Decimal arithmetic."""
    if not zero_rate.is_finite() or not t.is_finite():
        raise ValidationError("zero_rate and year fraction t must be finite")
    if t < Decimal("0"):
        raise ValidationError(f"Year fraction t must be non-negative, got {t}")
    if t == Decimal("0"):
        return Decimal("1")

    with localcontext() as ctx:
        ctx.prec = DECIMAL_PRECISION
        if compounding == CompoundingConvention.CONTINUOUS:
            exponent = -zero_rate * t
            if exponent > Decimal("500") or exponent < Decimal("-500"):
                raise ValidationError(f"Continuous discount exponent out of domain: {exponent}")
            return exponent.exp()

        freq = _resolve_curve_compounding_freq(compounding, compounding_frequency)
        assert freq is not None
        m_dec = Decimal(freq)
        base = Decimal("1") + (zero_rate / m_dec)
        if base <= Decimal("0"):
            raise ValidationError(
                f"Zero rate ({zero_rate}) violates compounding domain 1 + r/m > 0 for m={freq}"
            )
        return base ** (-m_dec * t)


def discount_factor_to_zero_rate(
    discount_factor: Decimal,
    t: Decimal,
    compounding: CompoundingConvention,
    compounding_frequency: int | None = None,
) -> Decimal:
    """Convert a strictly positive discount factor at year fraction `t > 0` into an annualized zero rate."""
    if not discount_factor.is_finite() or not t.is_finite():
        raise ValidationError("discount_factor and year fraction t must be finite")
    if t <= Decimal("0"):
        raise ValidationError(f"Year fraction t must be strictly positive for zero-rate conversion, got {t}")
    if discount_factor <= Decimal("0"):
        raise ValidationError(f"Discount factor must be strictly positive, got {discount_factor}")

    with localcontext() as ctx:
        ctx.prec = DECIMAL_PRECISION
        if compounding == CompoundingConvention.CONTINUOUS:
            return -(discount_factor.ln()) / t

        freq = _resolve_curve_compounding_freq(compounding, compounding_frequency)
        assert freq is not None
        m_dec = Decimal(freq)
        return m_dec * (discount_factor ** (Decimal("-1") / (m_dec * t)) - Decimal("1"))


class CurveNode(BaseModel):
    """Single immutable yield-curve pillar containing consistent zero rate and discount factor."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    maturity_date: date
    year_fraction: Decimal = Field(gt=Decimal("0"))
    zero_rate: Decimal
    discount_factor: Decimal = Field(gt=Decimal("0"))
    source_instrument_id: str | None = None

    @field_validator("year_fraction", "zero_rate", "discount_factor")
    @classmethod
    def _validate_finite(cls, value: Decimal) -> Decimal:
        if not value.is_finite():
            raise ValueError(f"CurveNode numeric field must be finite, got {value}")
        return value


class CurveMetadata(BaseModel):
    """Explicit curve conventions, provenance, and valuation metadata."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    curve_id: str = Field(min_length=1, max_length=128)
    currency: str = Field(min_length=3, max_length=3)
    valuation_date: date
    day_count: DayCountConvention
    compounding: CompoundingConvention
    compounding_frequency: int | None = Field(default=None, gt=0)
    interpolation: InterpolationMethod
    extrapolation: ExtrapolationPolicy
    snapshot_id: str | None = None
    constructed_at: datetime | None = None
    provenance: dict[str, str] = Field(default_factory=dict)

    @field_validator("currency")
    @classmethod
    def _normalize_currency(cls, value: str) -> str:
        return value.upper()

    @model_validator(mode="after")
    def _validate_metadata(self) -> CurveMetadata:
        if self.day_count == DayCountConvention.ACT_ACT_ICMA:
            raise ValueError(
                "ACT/ACT_ICMA requires coupon reference periods and is unsupported as a curve day-count basis"
            )
        if self.compounding == CompoundingConvention.PERIODIC and self.compounding_frequency is None:
            raise ValueError("PERIODIC curve compounding requires explicit compounding_frequency")
        return self


class CurveConstructionConfig(BaseModel):
    """Deterministic configuration and arbitrage/consistency policy for curve building."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    curve_id: str = Field(min_length=1, max_length=128)
    currency: str = Field(default="INR", min_length=3, max_length=3)
    valuation_date: date
    day_count: DayCountConvention = DayCountConvention.ACT_365F
    compounding: CompoundingConvention = CompoundingConvention.CONTINUOUS
    compounding_frequency: int | None = Field(default=None, gt=0)
    interpolation: InterpolationMethod = InterpolationMethod.LOG_LINEAR_DF
    extrapolation: ExtrapolationPolicy = ExtrapolationPolicy.NONE
    allow_negative_rates: bool = True
    enforce_monotone_discount: bool = False
    min_discount_factor: Decimal = Field(default=Decimal("1e-12"), gt=Decimal("0"))
    max_discount_factor: Decimal = Field(default=Decimal("10"), gt=Decimal("1"))

    @field_validator("currency")
    @classmethod
    def _normalize_currency(cls, value: str) -> str:
        return value.upper()

    @model_validator(mode="after")
    def _validate_config(self) -> CurveConstructionConfig:
        if self.day_count == DayCountConvention.ACT_ACT_ICMA:
            raise ValueError(
                "ACT/ACT_ICMA requires coupon reference periods and is unsupported as a curve day-count basis"
            )
        if self.compounding == CompoundingConvention.PERIODIC and self.compounding_frequency is None:
            raise ValueError("PERIODIC curve compounding requires explicit compounding_frequency")
        if self.min_discount_factor >= self.max_discount_factor:
            raise ValueError("min_discount_factor must be strictly less than max_discount_factor")
        return self


def _validate_curve_nodes(
    nodes: Sequence[CurveNode],
    metadata: CurveMetadata,
    *,
    allow_negative_rates: bool = True,
    enforce_monotone_discount: bool = False,
    min_discount_factor: Decimal = Decimal("1e-12"),
    max_discount_factor: Decimal = Decimal("10"),
) -> None:
    """Validate structural, mathematical, and configurable arbitrage bounds on curve nodes."""
    if not nodes:
        raise ValidationError("Yield curve must contain at least one CurveNode")

    prev_mat: date | None = None
    prev_t: Decimal | None = None
    prev_df: Decimal | None = None

    for node in nodes:
        if node.maturity_date <= metadata.valuation_date:
            raise ValidationError(
                f"CurveNode maturity ({node.maturity_date}) must follow valuation_date ({metadata.valuation_date})"
            )
        if prev_mat is not None:
            if node.maturity_date == prev_mat:
                raise ValidationError(f"Duplicate curve node maturity_date: {node.maturity_date}")
            if node.maturity_date < prev_mat:
                raise ValidationError("Curve nodes must be strictly ordered by maturity_date")
        if prev_t is not None and node.year_fraction <= prev_t:
            raise ValidationError("Curve nodes must have strictly increasing year_fraction")

        expected_t = year_fraction(metadata.valuation_date, node.maturity_date, metadata.day_count)
        if abs(node.year_fraction - expected_t) > Decimal("1e-12"):
            raise ValidationError(
                f"CurveNode year_fraction ({node.year_fraction}) inconsistent with "
                f"day_count {metadata.day_count.value} ({expected_t})"
            )

        expected_df = zero_rate_to_discount_factor(
            node.zero_rate,
            node.year_fraction,
            metadata.compounding,
            metadata.compounding_frequency,
        )
        if abs(expected_df - node.discount_factor) > Decimal("1e-10"):
            raise ValidationError(
                f"Inconsistent zero_rate ({node.zero_rate}) vs discount_factor ({node.discount_factor}) "
                f"on node {node.maturity_date}"
            )

        # Explicit configurable arbitrage / market consistency checks
        if not allow_negative_rates and (node.zero_rate < Decimal("0") or node.discount_factor > Decimal("1")):
            raise CurveArbitrageError(
                f"Negative interest rate / DF > 1 disallowed by config at {node.maturity_date}: "
                f"z={node.zero_rate}, df={node.discount_factor}"
            )

        if node.discount_factor < min_discount_factor or node.discount_factor > max_discount_factor:
            raise CurveArbitrageError(
                f"Discount factor ({node.discount_factor}) at {node.maturity_date} violates "
                f"bounds [{min_discount_factor}, {max_discount_factor}]"
            )

        if enforce_monotone_discount and prev_df is not None and node.discount_factor > prev_df:
            raise CurveArbitrageError(
                f"Non-monotone discount factor at {node.maturity_date}: "
                f"DF({node.maturity_date})={node.discount_factor} > prior DF={prev_df} "
                f"(implies negative forward rate)"
            )

        prev_mat = node.maturity_date
        prev_t = node.year_fraction
        prev_df = node.discount_factor


class ZeroRateCurve(BaseModel):
    """Immutable yield curve view anchored on zero rates."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    metadata: CurveMetadata
    nodes: tuple[CurveNode, ...]

    @model_validator(mode="after")
    def _validate(self) -> ZeroRateCurve:
        _validate_curve_nodes(self.nodes, self.metadata)
        return self


class DiscountFactorCurve(BaseModel):
    """Immutable yield curve view anchored on discount factors."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    metadata: CurveMetadata
    nodes: tuple[CurveNode, ...]

    @model_validator(mode="after")
    def _validate(self) -> DiscountFactorCurve:
        _validate_curve_nodes(self.nodes, self.metadata)
        return self


class YieldCurve(BaseModel):
    """Unified deterministic yield curve supporting exact node lookup, interpolation, extrapolation, and forward rates."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    metadata: CurveMetadata
    nodes: tuple[CurveNode, ...]

    _maturity_map: dict[date, Decimal] = PrivateAttr(default_factory=dict)
    _zero_map: dict[date, Decimal] = PrivateAttr(default_factory=dict)
    _t_grid: tuple[Decimal, ...] = PrivateAttr(default=())
    _ln_dfs: tuple[Decimal, ...] = PrivateAttr(default=())

    @model_validator(mode="after")
    def _validate(self) -> YieldCurve:
        _validate_curve_nodes(self.nodes, self.metadata)
        with localcontext() as ctx:
            ctx.prec = DECIMAL_PRECISION
            self._maturity_map = {n.maturity_date: n.discount_factor for n in self.nodes}
            self._zero_map = {n.maturity_date: n.zero_rate for n in self.nodes}
            self._t_grid = tuple(n.year_fraction for n in self.nodes)
            self._ln_dfs = tuple(n.discount_factor.ln() for n in self.nodes)
        return self

    def validate_against_config(self, config: CurveConstructionConfig) -> None:
        """Apply strict CurveConstructionConfig arbitrage and consistency checks."""
        if config.currency != self.metadata.currency:
            raise ValidationError("Curve currency does not match config currency")
        if config.valuation_date != self.metadata.valuation_date:
            raise ValidationError("Curve valuation_date does not match config valuation_date")
        _validate_curve_nodes(
            self.nodes,
            self.metadata,
            allow_negative_rates=config.allow_negative_rates,
            enforce_monotone_discount=config.enforce_monotone_discount,
            min_discount_factor=config.min_discount_factor,
            max_discount_factor=config.max_discount_factor,
        )

    def to_zero_rate_curve(self) -> ZeroRateCurve:
        """Return a ZeroRateCurve representation."""
        return ZeroRateCurve(metadata=self.metadata, nodes=self.nodes)

    def to_discount_factor_curve(self) -> DiscountFactorCurve:
        """Return a DiscountFactorCurve representation."""
        return DiscountFactorCurve(metadata=self.metadata, nodes=self.nodes)

    def discount_factor(self, target_date: date) -> Decimal:
        """Evaluate deterministic discount factor DF(valuation_date -> target_date)."""
        if target_date < self.metadata.valuation_date:
            raise ValidationError(
                f"target_date ({target_date}) cannot precede curve valuation_date ({self.metadata.valuation_date})"
            )
        if target_date == self.metadata.valuation_date:
            return Decimal("1")

        # O(1) exact node lookup
        exact_df = self._maturity_map.get(target_date)
        if exact_df is not None:
            return exact_df

        t = year_fraction(self.metadata.valuation_date, target_date, self.metadata.day_count)
        first_node = self.nodes[0]
        last_node = self.nodes[-1]

        with localcontext() as ctx:
            ctx.prec = DECIMAL_PRECISION

            # Short-end out-of-range (0 < t < t_first)
            if t < first_node.year_fraction:
                if self.metadata.extrapolation == ExtrapolationPolicy.NONE:
                    raise ValidationError(
                        f"target_date ({target_date}) precedes first curve node ({first_node.maturity_date}) "
                        f"under ExtrapolationPolicy.NONE"
                    )
                f_short = -(self._ln_dfs[0]) / first_node.year_fraction
                return (-f_short * t).exp()

            # Long-end out-of-range (t > t_last)
            if t > last_node.year_fraction:
                if self.metadata.extrapolation == ExtrapolationPolicy.NONE:
                    raise ValidationError(
                        f"target_date ({target_date}) exceeds last curve node ({last_node.maturity_date}) "
                        f"under ExtrapolationPolicy.NONE"
                    )
                if len(self.nodes) >= 2:
                    prev_node = self.nodes[-2]
                    f_last = -(self._ln_dfs[-1] - self._ln_dfs[-2]) / (
                        last_node.year_fraction - prev_node.year_fraction
                    )
                else:
                    f_last = -(self._ln_dfs[0]) / last_node.year_fraction
                return last_node.discount_factor * (-f_last * (t - last_node.year_fraction)).exp()

            # O(log N) bracketed interior interpolation (t_a < t < t_b)
            right_idx = bisect_right(self._t_grid, t)
            left_idx = max(0, right_idx - 1)
            right_idx = min(len(self.nodes) - 1, left_idx + 1)
            left_node = self.nodes[left_idx]
            right_node = self.nodes[right_idx]

            weight = (t - left_node.year_fraction) / (
                right_node.year_fraction - left_node.year_fraction
            )

            if self.metadata.interpolation == InterpolationMethod.LOG_LINEAR_DF:
                ln_df_left = self._ln_dfs[left_idx]
                ln_df_right = self._ln_dfs[right_idx]
                ln_df = ln_df_left + weight * (ln_df_right - ln_df_left)
                return ln_df.exp()

            if self.metadata.interpolation == InterpolationMethod.LINEAR_ZERO:
                z_interp = left_node.zero_rate + weight * (right_node.zero_rate - left_node.zero_rate)
                return zero_rate_to_discount_factor(
                    z_interp,
                    t,
                    self.metadata.compounding,
                    self.metadata.compounding_frequency,
                )

        raise ValidationError(f"Unsupported interpolation method: {self.metadata.interpolation!r}")

    def zero_rate(
        self,
        target_date: date,
        *,
        compounding: CompoundingConvention | None = None,
        compounding_frequency: int | None = None,
    ) -> Decimal:
        """Evaluate implied annualized zero rate at target_date under specified compounding."""
        if target_date <= self.metadata.valuation_date:
            raise ValidationError(
                f"target_date ({target_date}) must be strictly after valuation_date ({self.metadata.valuation_date})"
            )

        target_comp = compounding or self.metadata.compounding
        target_freq = (
            compounding_frequency
            if compounding_frequency is not None
            else (
                self.metadata.compounding_frequency
                if target_comp == CompoundingConvention.PERIODIC
                else None
            )
        )

        # Direct lookup if same compounding and exact node
        if (
            target_comp == self.metadata.compounding
            and target_freq == self.metadata.compounding_frequency
        ):
            for node in self.nodes:
                if node.maturity_date == target_date:
                    return node.zero_rate

        df = self.discount_factor(target_date)
        t = year_fraction(self.metadata.valuation_date, target_date, self.metadata.day_count)
        return discount_factor_to_zero_rate(df, t, target_comp, target_freq)

    def forward_rate(
        self,
        start_date: date,
        end_date: date,
        *,
        forward_compounding: ForwardCompounding = ForwardCompounding.CONTINUOUS,
        compounding_frequency: int | None = None,
    ) -> Decimal:
        """Compute implied annualized forward rate over [start_date, end_date]."""
        if start_date < self.metadata.valuation_date:
            raise ValidationError(
                f"Forward start_date ({start_date}) cannot precede valuation_date ({self.metadata.valuation_date})"
            )
        if end_date <= start_date:
            raise ValidationError(
                f"Forward end_date ({end_date}) must be strictly after start_date ({start_date})"
            )

        df_start = self.discount_factor(start_date)
        df_end = self.discount_factor(end_date)
        tau = year_fraction(start_date, end_date, self.metadata.day_count)
        if df_start <= Decimal("0") or df_end <= Decimal("0") or tau <= Decimal("0"):
            raise ValidationError("Invalid discount factors or zero forward interval")

        with localcontext() as ctx:
            ctx.prec = DECIMAL_PRECISION
            ratio = df_start / df_end
            if forward_compounding == ForwardCompounding.CONTINUOUS:
                return ratio.ln() / tau
            if forward_compounding == ForwardCompounding.SIMPLE:
                return (ratio - Decimal("1")) / tau
            if forward_compounding == ForwardCompounding.PERIODIC:
                freq = (
                    compounding_frequency
                    if compounding_frequency is not None
                    else self.metadata.compounding_frequency
                )
                if freq is None or freq <= 0:
                    raise ValidationError(
                        "PERIODIC forward_rate requires positive compounding_frequency"
                    )
                m_dec = Decimal(freq)
                return m_dec * (ratio ** (Decimal("1") / (m_dec * tau)) - Decimal("1"))

        raise ValidationError(f"Unsupported forward compounding: {forward_compounding!r}")


def _make_metadata(
    config: CurveConstructionConfig,
    *,
    snapshot_id: str | None = None,
    constructed_at: datetime | None = None,
    source_convention: str,
) -> CurveMetadata:
    return CurveMetadata(
        curve_id=config.curve_id,
        currency=config.currency,
        valuation_date=config.valuation_date,
        day_count=config.day_count,
        compounding=config.compounding,
        compounding_frequency=config.compounding_frequency,
        interpolation=config.interpolation,
        extrapolation=config.extrapolation,
        snapshot_id=snapshot_id,
        constructed_at=constructed_at,
        provenance={
            "builder": "bondforge.yield_curve",
            "source_convention": source_convention,
            "allow_negative_rates": str(config.allow_negative_rates),
            "enforce_monotone_discount": str(config.enforce_monotone_discount),
        },
    )


def build_curve_from_zero_rates(
    zero_nodes: Sequence[tuple[date, Decimal] | tuple[date, Decimal, str | None]],
    config: CurveConstructionConfig,
    *,
    snapshot_id: str | None = None,
    constructed_at: datetime | None = None,
) -> YieldCurve:
    """Deterministically construct a validated YieldCurve from (maturity_date, zero_rate) nodes."""
    if not zero_nodes:
        raise ValidationError("Cannot build YieldCurve from empty zero_nodes")

    metadata = _make_metadata(
        config,
        snapshot_id=snapshot_id,
        constructed_at=constructed_at,
        source_convention="ZERO_RATE",
    )

    built_nodes: list[CurveNode] = []
    with localcontext() as ctx:
        ctx.prec = DECIMAL_PRECISION
        for item in zero_nodes:
            mat_date = item[0]
            z_rate = item[1]
            src_id = item[2] if len(item) == 3 else None
            if mat_date <= config.valuation_date:
                raise ValidationError(
                    f"Node maturity_date ({mat_date}) must follow valuation_date ({config.valuation_date})"
                )
            t = year_fraction(config.valuation_date, mat_date, config.day_count)
            df = zero_rate_to_discount_factor(
                z_rate, t, config.compounding, config.compounding_frequency
            )
            built_nodes.append(
                CurveNode(
                    maturity_date=mat_date,
                    year_fraction=t,
                    zero_rate=z_rate,
                    discount_factor=df,
                    source_instrument_id=src_id,
                )
            )

    _validate_curve_nodes(
        built_nodes,
        metadata,
        allow_negative_rates=config.allow_negative_rates,
        enforce_monotone_discount=config.enforce_monotone_discount,
        min_discount_factor=config.min_discount_factor,
        max_discount_factor=config.max_discount_factor,
    )
    return YieldCurve(metadata=metadata, nodes=tuple(built_nodes))


def build_curve_from_discount_factors(
    df_nodes: Sequence[tuple[date, Decimal] | tuple[date, Decimal, str | None]],
    config: CurveConstructionConfig,
    *,
    snapshot_id: str | None = None,
    constructed_at: datetime | None = None,
) -> YieldCurve:
    """Deterministically construct a validated YieldCurve from (maturity_date, discount_factor) nodes."""
    if not df_nodes:
        raise ValidationError("Cannot build YieldCurve from empty df_nodes")

    metadata = _make_metadata(
        config,
        snapshot_id=snapshot_id,
        constructed_at=constructed_at,
        source_convention="DISCOUNT_FACTOR",
    )

    built_nodes: list[CurveNode] = []
    with localcontext() as ctx:
        ctx.prec = DECIMAL_PRECISION
        for item in df_nodes:
            mat_date = item[0]
            df = item[1]
            src_id = item[2] if len(item) == 3 else None
            if mat_date <= config.valuation_date:
                raise ValidationError(
                    f"Node maturity_date ({mat_date}) must follow valuation_date ({config.valuation_date})"
                )
            t = year_fraction(config.valuation_date, mat_date, config.day_count)
            z_rate = discount_factor_to_zero_rate(
                df, t, config.compounding, config.compounding_frequency
            )
            built_nodes.append(
                CurveNode(
                    maturity_date=mat_date,
                    year_fraction=t,
                    zero_rate=z_rate,
                    discount_factor=df,
                    source_instrument_id=src_id,
                )
            )

    _validate_curve_nodes(
        built_nodes,
        metadata,
        allow_negative_rates=config.allow_negative_rates,
        enforce_monotone_discount=config.enforce_monotone_discount,
        min_discount_factor=config.min_discount_factor,
        max_discount_factor=config.max_discount_factor,
    )
    return YieldCurve(metadata=metadata, nodes=tuple(built_nodes))


def build_curve_from_snapshot(
    snapshot: MarketSnapshot,
    config: CurveConstructionConfig,
) -> YieldCurve:
    """Construct a validated YieldCurve deterministically from a MarketSnapshot.

    Supports homogeneous ZERO_RATE, DISCOUNT_FACTOR, or single-period DEPOSIT_RATE quotes.
    Coupon swap / par-bond curve bootstrapping is explicitly rejected until implemented
    and independently validated.
    """
    if snapshot.currency != config.currency:
        raise ValidationError(
            f"Snapshot currency ({snapshot.currency}) does not match config currency ({config.currency})"
        )
    if snapshot.valuation_date != config.valuation_date:
        raise ValidationError(
            f"Snapshot valuation_date ({snapshot.valuation_date}) does not match "
            f"config valuation_date ({config.valuation_date})"
        )

    conventions = {q.quote_convention for q in snapshot.quotes}
    if len(conventions) != 1:
        raise ValidationError(
            f"Mixed quote conventions in snapshot {snapshot.snapshot_id!r} require explicit conversion: {conventions}"
        )
    conv = next(iter(conventions))

    ordered_quotes = sorted(snapshot.quotes, key=lambda q: q.maturity_date or date.max)

    if conv == QuoteConvention.ZERO_RATE:
        nodes = [
            (q.maturity_date, q.effective_mid, q.instrument_id)
            for q in ordered_quotes
            if q.maturity_date is not None
        ]
        return build_curve_from_zero_rates(
            nodes,
            config,
            snapshot_id=snapshot.snapshot_id,
            constructed_at=snapshot.as_of,
        )

    if conv == QuoteConvention.DISCOUNT_FACTOR:
        nodes = [
            (q.maturity_date, q.effective_mid, q.instrument_id)
            for q in ordered_quotes
            if q.maturity_date is not None
        ]
        return build_curve_from_discount_factors(
            nodes,
            config,
            snapshot_id=snapshot.snapshot_id,
            constructed_at=snapshot.as_of,
        )

    if conv == QuoteConvention.DEPOSIT_RATE:
        # Simple money-market deposit: DF(T) = 1 / (1 + r * tau)
        with localcontext() as ctx:
            ctx.prec = DECIMAL_PRECISION
            df_nodes: list[tuple[date, Decimal, str | None]] = []
            for q in ordered_quotes:
                assert q.maturity_date is not None
                tau = year_fraction(config.valuation_date, q.maturity_date, config.day_count)
                denom = Decimal("1") + q.effective_mid * tau
                if denom <= Decimal("0"):
                    raise ValidationError(
                        f"Deposit quote {q.instrument_id!r} produces non-positive DF denominator {denom}"
                    )
                df_nodes.append((q.maturity_date, Decimal("1") / denom, q.instrument_id))
        return build_curve_from_discount_factors(
            df_nodes,
            config,
            snapshot_id=snapshot.snapshot_id,
            constructed_at=snapshot.as_of,
        )

    raise ValidationError(
        f"Quote convention {conv.value} is not supported for direct curve construction "
        "(multi-instrument par-swap bootstrapping is not claimed in Phase 3)"
    )


def convert_zero_curve_to_discount_curve(curve: ZeroRateCurve) -> DiscountFactorCurve:
    """Convert a ZeroRateCurve into a validated DiscountFactorCurve."""
    return DiscountFactorCurve(metadata=curve.metadata, nodes=curve.nodes)


def convert_discount_curve_to_zero_curve(curve: DiscountFactorCurve) -> ZeroRateCurve:
    """Convert a DiscountFactorCurve into a validated ZeroRateCurve."""
    return ZeroRateCurve(metadata=curve.metadata, nodes=curve.nodes)
