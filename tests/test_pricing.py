"""Unit, edge-case, and Phase 1 mathematical invariant tests for bondforge.pricing."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal
import math

import pytest
from pydantic import ValidationError as PydanticValidationError

from bondforge.exceptions import ConvergenceError, ValidationError
from bondforge.models import (
    AmortizationEntry,
    BondTermSheet,
    CashFlow,
    CompoundingConvention,
    CouponFrequency,
    CouponType,
    DayCountConvention,
    PriceQuoteType,
)
from bondforge.pricing import (
    compute_accrued_interest,
    compute_year_fraction_basic,
    generate_basic_schedule,
    price_from_yield,
    solve_ytm,
)


def _sample_fixed_bond(
    *,
    bond_id: str = "CORP-5Y-8PCT",
    face_value: str = "100",
    coupon_rate: str = "0.08",
    frequency: CouponFrequency = CouponFrequency.SEMI_ANNUAL,
    day_count: DayCountConvention = DayCountConvention.THIRTY_360_US,
    issue_date: date = date(2026, 1, 15),
    maturity_date: date = date(2031, 1, 15),
) -> BondTermSheet:
    return BondTermSheet(
        bond_id=bond_id,
        face_value=Decimal(face_value),
        issue_date=issue_date,
        maturity_date=maturity_date,
        coupon_type=CouponType.FIXED,
        coupon_rate=Decimal(coupon_rate),
        frequency=frequency,
        day_count=day_count,
    )


def test_par_bond_reprices_exactly_at_coupon_rate() -> None:
    for freq in (
        CouponFrequency.ANNUAL,
        CouponFrequency.SEMI_ANNUAL,
        CouponFrequency.QUARTERLY,
        CouponFrequency.MONTHLY,
    ):
        bond = _sample_fixed_bond(frequency=freq, day_count=DayCountConvention.THIRTY_360_US)
        res = price_from_yield(bond, date(2026, 1, 15), Decimal("0.08"))
        assert res.accrued_interest == Decimal("0")
        assert abs(res.dirty_price - Decimal("100")) < Decimal("1e-12")
        assert abs(res.clean_price - Decimal("100")) < Decimal("1e-12")


def test_textbook_closed_form_semiannual_bond_parity() -> None:
    bond = _sample_fixed_bond(coupon_rate="0.08", frequency=CouponFrequency.SEMI_ANNUAL)
    res = price_from_yield(bond, date(2026, 1, 15), Decimal("0.10"))

    # Exact closed form: C=4, r=0.05, N=10, F=100
    expected = Decimal("4") * (Decimal("1") - Decimal("1.05") ** -10) / Decimal("0.05") + Decimal("100") * (
        Decimal("1.05") ** -10
    )
    assert abs(res.dirty_price - expected) < Decimal("1e-12")
    assert res.clean_price < bond.face_value  # Discount regime when ytm > coupon


def test_zero_coupon_bond_periodic_and_continuous_pricing() -> None:
    zcb = BondTermSheet(
        bond_id="ZCB-5Y",
        face_value=Decimal("1000"),
        issue_date=date(2026, 1, 1),
        maturity_date=date(2031, 1, 1),
        coupon_type=CouponType.ZERO_COUPON,
        coupon_rate=Decimal("0"),
        frequency=CouponFrequency.AT_MATURITY,
        day_count=DayCountConvention.ACT_365F,
    )
    settle = date(2026, 1, 1)
    dcf = compute_year_fraction_basic(settle, date(2031, 1, 1), DayCountConvention.ACT_365F)

    res_ann = price_from_yield(
        zcb, settle, Decimal("0.06"), compounding=CompoundingConvention.PERIODIC, compounding_frequency=1
    )
    expected_ann = Decimal("1000") * (Decimal("1.06") ** (-dcf))
    assert res_ann.accrued_interest == Decimal("0")
    assert abs(res_ann.dirty_price - expected_ann) < Decimal("1e-10")

    res_cont = price_from_yield(zcb, settle, Decimal("0.06"), compounding=CompoundingConvention.CONTINUOUS)
    expected_cont = Decimal("1000") * Decimal(str(math.exp(-0.06 * float(dcf))))
    assert abs(res_cont.dirty_price - expected_cont) < Decimal("1e-9")


def test_fractional_settlement_accrued_interest_and_clean_dirty_parity() -> None:
    bond = _sample_fixed_bond(
        coupon_rate="0.08",
        frequency=CouponFrequency.SEMI_ANNUAL,
        day_count=DayCountConvention.THIRTY_360_US,
    )
    # 90/360 = 0.25 years into first semi-annual coupon -> exact AI = 2.00
    settle = date(2026, 4, 15)
    ai = compute_accrued_interest(bond, settle)
    assert ai == Decimal("2")

    res = price_from_yield(bond, settle, Decimal("0.075"))
    assert res.accrued_interest == Decimal("2")
    assert res.dirty_price - res.clean_price == res.accrued_interest
    assert res.clean_price > bond.face_value  # Premium regime when ytm < coupon


def test_price_yield_strict_monotonicity_across_regimes() -> None:
    bond = _sample_fixed_bond()
    yields = [Decimal(x) / Decimal("100") for x in (-1, 0, 2, 5, 8, 12, 20, 50)]
    prices = [price_from_yield(bond, date(2026, 3, 1), y).dirty_price for y in yields]
    assert all(p > Decimal("0") for p in prices)
    assert all(prices[i] > prices[i + 1] for i in range(len(prices) - 1))


@pytest.mark.parametrize(
    "target_ytm",
    [
        Decimal("-0.015"),
        Decimal("0.0"),
        Decimal("0.0425"),
        Decimal("0.08"),
        Decimal("0.1475"),
        Decimal("0.45"),
    ],
)
@pytest.mark.parametrize("quote_type", [PriceQuoteType.CLEAN, PriceQuoteType.DIRTY])
@pytest.mark.parametrize("compounding", [CompoundingConvention.PERIODIC, CompoundingConvention.CONTINUOUS])
def test_ytm_solver_roundtrip_parity(
    target_ytm: Decimal,
    quote_type: PriceQuoteType,
    compounding: CompoundingConvention,
) -> None:
    bond = _sample_fixed_bond(day_count=DayCountConvention.ACT_365F)
    settle = date(2026, 5, 10)
    priced = price_from_yield(bond, settle, target_ytm, compounding=compounding)
    quote_val = priced.clean_price if quote_type == PriceQuoteType.CLEAN else priced.dirty_price

    solved = solve_ytm(
        bond,
        settle,
        quote_val,
        quote_type=quote_type,
        compounding=compounding,
    )
    assert solved.ytm is not None
    assert abs(solved.ytm - target_ytm) < Decimal("1e-11")
    assert abs(solved.dirty_price - priced.dirty_price) < Decimal("1e-10")


def test_long_30y_bond_extreme_negative_yield_no_overflow() -> None:
    bond = _sample_fixed_bond(
        bond_id="LONG-30Y",
        coupon_rate="0.06",
        issue_date=date(2026, 1, 15),
        maturity_date=date(2056, 1, 15),
    )
    # Total undiscounted CFs = 60*3 + 100 = 280; target dirty = 340 forces deep negative yield
    solved = solve_ytm(bond, date(2026, 1, 15), Decimal("340"), quote_type=PriceQuoteType.DIRTY)
    assert solved.ytm is not None
    assert solved.ytm < Decimal("0")
    assert abs(solved.dirty_price - Decimal("340")) < Decimal("1e-10")


def test_explicit_custom_schedule_valuation_and_ytm() -> None:
    bond = _sample_fixed_bond(bond_id="CUSTOM-FLOW")
    schedule = (
        CashFlow(
            accrual_start=date(2026, 1, 15),
            accrual_end=date(2026, 7, 15),
            payment_date=date(2026, 7, 15),
            coupon_rate=Decimal("0.08"),
            coupon_amount=Decimal("4"),
            principal_amount=Decimal("25"),
            total_amount=Decimal("29"),
            remaining_principal=Decimal("100"),
            is_stub=True,
        ),
        CashFlow(
            accrual_start=date(2026, 7, 15),
            accrual_end=date(2027, 1, 15),
            payment_date=date(2027, 1, 15),
            coupon_rate=Decimal("0.08"),
            coupon_amount=Decimal("3"),
            principal_amount=Decimal("75"),
            total_amount=Decimal("78"),
            remaining_principal=Decimal("75"),
            is_stub=True,
        ),
    )
    priced = price_from_yield(bond, date(2026, 3, 1), Decimal("0.09"), schedule=schedule)
    solved = solve_ytm(
        bond, date(2026, 3, 1), priced.dirty_price, quote_type=PriceQuoteType.DIRTY, schedule=schedule
    )
    assert solved.ytm is not None
    assert abs(solved.ytm - Decimal("0.09")) < Decimal("1e-11")


def test_schedule_conservation_on_stub_period() -> None:
    # Issue 2026-03-01, Maturity 2028-01-15 -> front short stub under backward generation
    bond = _sample_fixed_bond(
        issue_date=date(2026, 3, 1),
        maturity_date=date(2028, 1, 15),
        frequency=CouponFrequency.SEMI_ANNUAL,
    )
    sched = generate_basic_schedule(bond)
    assert sched[0].is_stub is True
    assert sched[0].accrual_start == date(2026, 3, 1)
    assert sched[0].accrual_end == date(2026, 7, 15)
    assert sum(cf.principal_amount for cf in sched) == bond.face_value


def test_validation_and_domain_errors_fail_explicitly() -> None:
    with pytest.raises(PydanticValidationError):
        BondTermSheet(
            bond_id="BAD-DATES",
            issue_date=date(2030, 1, 1),
            maturity_date=date(2029, 1, 1),
        )

    with pytest.raises(PydanticValidationError):
        BondTermSheet(
            bond_id="BAD-ZCB",
            issue_date=date(2026, 1, 1),
            maturity_date=date(2030, 1, 1),
            coupon_type=CouponType.ZERO_COUPON,
            coupon_rate=Decimal("0.05"),
        )

    with pytest.raises(PydanticValidationError):
        BondTermSheet(
            bond_id="BAD-AMORT",
            face_value=Decimal("100"),
            issue_date=date(2026, 1, 1),
            maturity_date=date(2030, 1, 1),
            amortization_schedule=(
                AmortizationEntry(payment_date=date(2028, 1, 1), principal_amount=Decimal("40")),
                AmortizationEntry(payment_date=date(2030, 1, 1), principal_amount=Decimal("50")),
            ),
        )

    bond = _sample_fixed_bond()
    with pytest.raises(ValidationError):
        price_from_yield(bond, date(2025, 12, 31), Decimal("0.08"))
    with pytest.raises(ValidationError):
        price_from_yield(bond, date(2031, 1, 15), Decimal("0.08"))
    with pytest.raises(ValidationError):
        price_from_yield(bond, date(2026, 1, 15), Decimal("-2.0"))
    with pytest.raises(ValidationError):
        price_from_yield(bond, date(2026, 1, 15), Decimal("NaN"))
    with pytest.raises(ValidationError):
        solve_ytm(bond, date(2026, 1, 15), Decimal("0"), quote_type=PriceQuoteType.DIRTY)
    with pytest.raises(ConvergenceError):
        solve_ytm(bond, date(2026, 1, 15), Decimal("1e200"), quote_type=PriceQuoteType.DIRTY)


def test_concurrent_pricing_and_ytm_determinism() -> None:
    bond = _sample_fixed_bond(day_count=DayCountConvention.ACT_365F)
    settle = date(2026, 6, 1)

    def task(_: int) -> tuple[Decimal, Decimal, Decimal]:
        p = price_from_yield(bond, settle, Decimal("0.08375"))
        s = solve_ytm(bond, settle, p.clean_price, quote_type=PriceQuoteType.CLEAN)
        assert s.ytm is not None
        return (p.dirty_price, p.clean_price, s.ytm)

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(task, range(32)))

    first = results[0]
    assert all(r == first for r in results)
