"""Typed domain and numerical exceptions for BONDForge."""


class BondForgeError(Exception):
    """Base exception for all BONDForge domain and engine errors."""


class ValidationError(BondForgeError, ValueError):
    """Raised when term sheets, market data, or pricing inputs violate domain invariants."""


class ConvergenceError(BondForgeError):
    """Raised when nonlinear yield or calibration solvers cannot bracket or converge."""


class CurveArbitrageError(BondForgeError):
    """Raised when yield-curve quotes or discount factors violate positivity or arbitrage bounds."""
