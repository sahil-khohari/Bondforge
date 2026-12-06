"""Immutable Pydantic v2 domain models and boundary validators for BONDForge."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class DayCountConvention(str, Enum):
    """Supported institutional day-count fraction conventions."""

    ACT_365F = "ACT/365F"
    ACT_360 = "ACT/360"
    ACT_ACT_ISDA = "ACT/ACT_ISDA"
    ACT_ACT_ICMA = "ACT/ACT_ICMA"
    THIRTY_360_US = "30/360_US"
    THIRTY_E_360 = "30E/360"
    THIRTY_E_360_ISDA = "30E/360_ISDA"


class CouponFrequency(int, Enum):
    """Contractual coupon payments per year (and default periodic compounding base)."""

    AT_MATURITY = 0
    ANNUAL = 1
    SEMI_ANNUAL = 2
    QUARTERLY = 4
    MONTHLY = 12


class CouponType(str, Enum):
    """Supported bond coupon structures."""

    FIXED = "FIXED"
    ZERO_COUPON = "ZERO_COUPON"
    STEP_UP = "STEP_UP"
    FLOATING = "FLOATING"


class BusinessDayConvention(str, Enum):
    """Date rolling conventions for non-business coupon/settlement dates."""

    UNADJUSTED = "UNADJUSTED"
    FOLLOWING = "FOLLOWING"
    MODIFIED_FOLLOWING = "MODIFIED_FOLLOWING"
    PRECEDING = "PRECEDING"


class StubRule(str, Enum):
    """Schedule generation anchor direction determining front vs. back stub placement."""

    BACKWARD = "BACKWARD"
    FORWARD = "FORWARD"


class CompoundingConvention(str, Enum):
    """Yield compounding convention used during discounting and YTM inversion."""

    PERIODIC = "PERIODIC"
    CONTINUOUS = "CONTINUOUS"


class PriceQuoteType(str, Enum):
    """Whether an input/target bond price quote is Clean or Dirty."""

    CLEAN = "CLEAN"
    DIRTY = "DIRTY"


class PrecisionMode(str, Enum):
    """Arithmetic mode: exact fixed-point Decimal vs. high-throughput IEEE-754 float64."""

    DECIMAL = "DECIMAL"
    FLOAT64 = "FLOAT64"


class StepUpCoupon(BaseModel):
    """Coupon rate transition entry for step-up / step-down fixed-income instruments."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    effective_date: date
    coupon_rate: Decimal = Field(ge=Decimal("0"), le=Decimal("1"))


class AmortizationEntry(BaseModel):
    """Scheduled principal repayment prior to or at final maturity."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    payment_date: date
    principal_amount: Decimal = Field(gt=Decimal("0"))


class OptionEvent(BaseModel):
    """Embedded issuer call or holder put exercise right."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    exercise_date: date
    exercise_price: Decimal = Field(gt=Decimal("0"))
    option_type: Literal["CALL", "PUT"]


class BondTermSheet(BaseModel):
    """Canonical immutable representation of a fixed-income security term sheet."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    bond_id: str = Field(min_length=1, max_length=128)
    face_value: Decimal = Field(default=Decimal("100"), gt=Decimal("0"))
    currency: str = Field(default="INR", min_length=3, max_length=3)
    issue_date: date
    maturity_date: date
    first_coupon_date: date | None = None
    penultimate_coupon_date: date | None = None

    coupon_type: CouponType = CouponType.FIXED
    coupon_rate: Decimal = Field(default=Decimal("0"), ge=Decimal("0"), le=Decimal("1"))
    frequency: CouponFrequency = CouponFrequency.SEMI_ANNUAL
    day_count: DayCountConvention = DayCountConvention.THIRTY_360_US
    business_day_convention: BusinessDayConvention = BusinessDayConvention.UNADJUSTED
    calendar_id: str = Field(default="NONE", min_length=1, max_length=32)
    end_of_month: bool = True
    stub_rule: StubRule = StubRule.BACKWARD
    ex_dividend_days: int = Field(default=0, ge=0, le=90)
    adjust_accrual_dates: bool = False

    spread: Decimal = Field(default=Decimal("0"), ge=Decimal("-0.5"), le=Decimal("1"))
    floating_index: str = Field(default="REFERENCE_RATE", min_length=1, max_length=64)
    fixing_lag_days: int = Field(default=2, ge=0, le=30)
    floating_index_rate: Decimal | None = Field(default=None, ge=Decimal("-0.5"), le=Decimal("1"))
    floor_rate: Decimal | None = Field(default=None, ge=Decimal("-0.5"), le=Decimal("1"))
    cap_rate: Decimal | None = Field(default=None, ge=Decimal("-0.5"), le=Decimal("1"))

    step_schedule: tuple[StepUpCoupon, ...] = ()
    amortization_schedule: tuple[AmortizationEntry, ...] = ()
    call_put_schedule: tuple[OptionEvent, ...] = ()

    @model_validator(mode="after")
    def _validate_term_sheet(self) -> BondTermSheet:
        if self.maturity_date <= self.issue_date:
            raise ValueError(
                f"maturity_date ({self.maturity_date}) must be strictly after "
                f"issue_date ({self.issue_date})"
            )

        if self.coupon_type == CouponType.ZERO_COUPON and self.coupon_rate != Decimal("0"):
            raise ValueError("ZERO_COUPON bond must have coupon_rate == 0")

        if self.coupon_type == CouponType.FIXED and self.frequency == CouponFrequency.AT_MATURITY:
            if self.coupon_rate < Decimal("0"):
                raise ValueError("coupon_rate cannot be negative")

        if self.floor_rate is not None and self.cap_rate is not None and self.floor_rate > self.cap_rate:
            raise ValueError("floor_rate cannot exceed cap_rate")

        if self.first_coupon_date is not None:
            if not (self.issue_date < self.first_coupon_date <= self.maturity_date):
                raise ValueError("first_coupon_date must lie in (issue_date, maturity_date]")

        if self.penultimate_coupon_date is not None:
            if not (self.issue_date <= self.penultimate_coupon_date < self.maturity_date):
                raise ValueError("penultimate_coupon_date must lie in [issue_date, maturity_date)")
            if self.first_coupon_date is not None and self.penultimate_coupon_date < self.first_coupon_date:
                raise ValueError("penultimate_coupon_date cannot precede first_coupon_date")

        if self.step_schedule:
            prev_date: date | None = None
            for step in self.step_schedule:
                if not (self.issue_date <= step.effective_date < self.maturity_date):
                    raise ValueError("step_schedule effective_date must lie in [issue_date, maturity_date)")
                if prev_date is not None and step.effective_date <= prev_date:
                    raise ValueError("step_schedule dates must be strictly increasing")
                prev_date = step.effective_date

        if self.amortization_schedule:
            prev_amort_date: date | None = None
            total_principal = Decimal("0")
            for entry in self.amortization_schedule:
                if not (self.issue_date < entry.payment_date <= self.maturity_date):
                    raise ValueError("amortization payment_date must lie in (issue_date, maturity_date]")
                if prev_amort_date is not None and entry.payment_date <= prev_amort_date:
                    raise ValueError("amortization_schedule dates must be strictly increasing")
                prev_amort_date = entry.payment_date
                total_principal += entry.principal_amount
            if abs(total_principal - self.face_value) > Decimal("1e-9"):
                raise ValueError(
                    f"amortization_schedule principal sum ({total_principal}) "
                    f"must equal face_value ({self.face_value})"
                )

        if self.call_put_schedule:
            prev_opt_date: date | None = None
            for opt in self.call_put_schedule:
                if not (self.issue_date < opt.exercise_date < self.maturity_date):
                    raise ValueError("option exercise_date must lie strictly in (issue_date, maturity_date)")
                if prev_opt_date is not None and opt.exercise_date <= prev_opt_date:
                    raise ValueError("call_put_schedule dates must be strictly increasing")
                prev_opt_date = opt.exercise_date

        return self


class CashFlow(BaseModel):
    """Single contractual coupon and/or principal cash flow with full schedule provenance."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    accrual_start: date
    accrual_end: date
    payment_date: date
    unadjusted_payment_date: date | None = None
    reference_start: date | None = None
    reference_end: date | None = None
    accrual_year_fraction: Decimal | None = None
    coupon_rate: Decimal
    coupon_amount: Decimal
    principal_amount: Decimal
    total_amount: Decimal
    remaining_principal: Decimal
    is_stub: bool = False
    ex_dividend_date: date | None = None
    fixing_date: date | None = None
    reference_index_rate: Decimal | None = None

    @model_validator(mode="after")
    def _fill_defaults(self) -> CashFlow:
        if self.accrual_end < self.accrual_start:
            raise ValueError("accrual_end cannot precede accrual_start")
        if self.unadjusted_payment_date is None:
            object.__setattr__(self, "unadjusted_payment_date", self.payment_date)
        if self.reference_start is None:
            object.__setattr__(self, "reference_start", self.accrual_start)
        if self.reference_end is None:
            object.__setattr__(self, "reference_end", self.accrual_end)
        return self

    @property
    def adjusted_payment_date(self) -> date:
        """Alias for payment_date after business-day roll adjustment."""
        return self.payment_date


class ScheduledOptionEvent(BaseModel):
    """Call or put exercise event preserved in a generated bond schedule."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    option_type: Literal["CALL", "PUT"]
    unadjusted_exercise_date: date
    adjusted_exercise_date: date
    exercise_price: Decimal


class BondSchedule(BaseModel):
    """Complete deterministic schedule including cash flows and option metadata."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    bond_id: str
    cashflows: tuple[CashFlow, ...]
    option_events: tuple[ScheduledOptionEvent, ...] = ()
    calendar_id: str
    stub_rule: StubRule
    day_count: DayCountConvention
    provenance: dict[str, str] = Field(default_factory=dict)


class PricingResult(BaseModel):
    """Deterministic output of a single bond valuation or YTM solve."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    bond_id: str
    settlement_date: date
    dirty_price: Decimal
    clean_price: Decimal
    accrued_interest: Decimal
    ytm: Decimal | None = None
    ytw: Decimal | None = None
    worst_exercise_date: date | None = None
    compounding: CompoundingConvention
    day_count: DayCountConvention
    precision_mode: PrecisionMode
    remaining_cashflows: int
    is_ex_dividend: bool = False
    provenance: dict[str, str] = Field(default_factory=dict)
