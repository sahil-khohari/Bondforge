"""Configurable Holiday Calendar and Business-Day Adjustment engine (Phase 2 Part B)."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Iterable, Mapping

from pydantic import BaseModel, ConfigDict, Field, field_validator

from bondforge.exceptions import ValidationError
from bondforge.models import BusinessDayConvention

STANDARD_WEEKENDS = frozenset({5, 6})  # Saturday (5), Sunday (6)


class HolidayCalendar(BaseModel):
    """Immutable market holiday calendar with configurable weekends and holiday dates."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    calendar_id: str = Field(min_length=1, max_length=32)
    holidays: frozenset[date] = Field(default_factory=frozenset)
    weekend_days: frozenset[int] = Field(default_factory=lambda: STANDARD_WEEKENDS)

    @field_validator("weekend_days")
    @classmethod
    def _validate_weekends(cls, value: frozenset[int]) -> frozenset[int]:
        for wd in value:
            if not (0 <= wd <= 6):
                raise ValueError(f"weekday index must be in [0..6], got {wd}")
        if len(value) >= 7:
            raise ValueError("calendar cannot mark all 7 days of the week as non-business weekends")
        return value


CALENDAR_NONE = HolidayCalendar(
    calendar_id="NONE",
    holidays=frozenset(),
    weekend_days=frozenset(),
)

CALENDAR_WEEKENDS = HolidayCalendar(
    calendar_id="WEEKENDS",
    holidays=frozenset(),
    weekend_days=STANDARD_WEEKENDS,
)

DEFAULT_CALENDARS: dict[str, HolidayCalendar] = {
    CALENDAR_NONE.calendar_id: CALENDAR_NONE,
    CALENDAR_WEEKENDS.calendar_id: CALENDAR_WEEKENDS,
}


def build_calendar(
    calendar_id: str,
    holidays: Iterable[date] = (),
    weekend_days: Iterable[int] = STANDARD_WEEKENDS,
) -> HolidayCalendar:
    """Construct a custom configurable HolidayCalendar."""
    try:
        return HolidayCalendar(
            calendar_id=calendar_id,
            holidays=frozenset(holidays),
            weekend_days=frozenset(weekend_days),
        )
    except ValueError as exc:
        raise ValidationError(str(exc)) from exc


def resolve_calendar(
    calendar_id: str,
    custom_calendars: Mapping[str, HolidayCalendar] | None = None,
) -> HolidayCalendar:
    """Resolve a calendar identifier explicitly; raise ValidationError if unknown."""
    if custom_calendars and calendar_id in custom_calendars:
        return custom_calendars[calendar_id]
    if calendar_id in DEFAULT_CALENDARS:
        return DEFAULT_CALENDARS[calendar_id]
    raise ValidationError(f"Unknown holiday calendar identifier: {calendar_id!r}")


def is_business_day(d: date, calendar: HolidayCalendar) -> bool:
    """Return True if `d` is neither a configured weekend nor a holiday."""
    return d.weekday() not in calendar.weekend_days and d not in calendar.holidays


def adjust_date(
    d: date,
    convention: BusinessDayConvention | str,
    calendar: HolidayCalendar,
) -> date:
    """Adjust a calendar date according to a BusinessDayConvention and HolidayCalendar."""
    conv = (
        convention
        if isinstance(convention, BusinessDayConvention)
        else BusinessDayConvention(convention)
    )
    if conv == BusinessDayConvention.UNADJUSTED:
        return d

    if is_business_day(d, calendar):
        return d

    if conv == BusinessDayConvention.FOLLOWING:
        return _step_until_business_day(d, step=1, calendar=calendar)

    if conv == BusinessDayConvention.PRECEDING:
        return _step_until_business_day(d, step=-1, calendar=calendar)

    if conv == BusinessDayConvention.MODIFIED_FOLLOWING:
        rolled = _step_until_business_day(d, step=1, calendar=calendar)
        if rolled.month != d.month:
            return _step_until_business_day(d, step=-1, calendar=calendar)
        return rolled

    raise ValidationError(f"Unsupported business-day convention: {convention!r}")


def shift_business_days(d: date, offset: int, calendar: HolidayCalendar) -> date:
    """Shift `d` forward (offset > 0) or backward (offset < 0) by `abs(offset)` business days."""
    if offset == 0:
        return d
    direction = 1 if offset > 0 else -1
    remaining = abs(offset)
    curr = d
    max_steps = max(366, remaining * 10 + 1000)
    steps = 0
    while remaining > 0:
        curr = curr + timedelta(days=direction)
        steps += 1
        if steps > max_steps:
            raise ValidationError(
                f"Exceeded safety limit while shifting {offset} business days on calendar {calendar.calendar_id!r}"
            )
        if is_business_day(curr, calendar):
            remaining -= 1
    return curr


def _step_until_business_day(d: date, step: int, calendar: HolidayCalendar) -> date:
    curr = d
    for _ in range(1000):
        if is_business_day(curr, calendar):
            return curr
        curr = curr + timedelta(days=step)
    raise ValidationError(
        f"No business day found within 1000 days of {d} on calendar {calendar.calendar_id!r}"
    )
