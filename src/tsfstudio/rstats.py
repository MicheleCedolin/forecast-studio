"""R's numerics reproduced exactly in plain Python, for the series features (features.py, tsfeat.py).

- mean() / colMeans() / sd() with R's long double (x87, 64-bit significand) accumulation, emulated exactly;
- optimize() (Brent_fmin) and forecast::BoxCox.lambda("guerrero").

The C++ engine has the same ports (cpp/src/rstats.hpp). These functions were part of the Python engine's bagged-ETS
module (engines/r_boot.py, kept with the rest of the Python engine in the `python-edition` branch).
"""
from __future__ import annotations

import math
from fractions import Fraction


# ---------------------------------------------------------------- long double (x87) arithmetic, exact emulation
def _ld(f: Fraction) -> Fraction:
    """Round an exact value to the nearest x87 long double (64-bit significand, ties to even)."""
    if f == 0:
        return Fraction(0)
    a = abs(f)
    e = a.numerator.bit_length() - a.denominator.bit_length()
    if Fraction(2) ** e > a:
        e -= 1
    elif Fraction(2) ** (e + 1) <= a:
        e += 1
    scale = Fraction(2) ** (63 - e)
    m = a * scale
    q, r = divmod(m.numerator, m.denominator)
    if 2 * r > m.denominator or (2 * r == m.denominator and q % 2 == 1):
        q += 1
    out = Fraction(q) / scale
    return out if f > 0 else -out


def _ld_sum(v) -> Fraction:
    s = Fraction(0)
    for x in v:
        s = _ld(s + Fraction(float(x)))
    return s


def r_mean(v) -> float:
    """mean(): long double sum / n, then s += sum(x - s) / n (in long double), cast to double."""
    n = len(v)
    s = _ld(_ld_sum(v) / n)
    if math.isfinite(float(s)):
        t = Fraction(0)
        for x in v:
            t = _ld(t + _ld(Fraction(float(x)) - s))
        s = _ld(s + _ld(t / n))
    return float(s)


def r_col_mean(v) -> float:
    """colMeans(): one long double pass."""
    return float(_ld(_ld_sum(v) / len(v)))


def r_sd(v) -> float:
    n = len(v)
    if n < 2:
        return float("nan")
    m = Fraction(r_mean(v))                                 # cov.c: xm[] double, xxm long double
    s = Fraction(0)
    for x in v:
        d = _ld(Fraction(float(x)) - m)                     # (xx[k] - xxm) * (xx[k] - xxm) in long double
        s = _ld(s + _ld(d * d))
    return math.sqrt(float(_ld(s / (n - 1))))



# ---------------------------------------------------------------- optimize(), Box-Cox
def brent_fmin(ax: float, bx: float, f, tol: float = 1.220703125e-04) -> float:
    c = (3.0 - math.sqrt(5.0)) * 0.5
    eps = math.sqrt(2.220446049250313e-16)
    a, b = ax, bx
    v = a + c * (b - a)
    w = x = v
    d = e = 0.0
    fx = f(x)
    fv = fw = fx
    tol3 = tol / 3.0
    while True:
        xm = (a + b) * 0.5
        tol1 = eps * abs(x) + tol3
        t2 = tol1 * 2.0
        if abs(x - xm) <= t2 - (b - a) * 0.5:
            break
        p = q = r = 0.0
        if abs(e) > tol1:
            r = (x - w) * (fx - fv)
            q = (x - v) * (fx - fw)
            p = (x - v) * q - (x - w) * r
            q = (q - r) * 2.0
            if q > 0.0:
                p = -p
            else:
                q = -q
            r = e
            e = d
        if abs(p) >= abs(q * 0.5 * r) or p <= q * (a - x) or p >= q * (b - x):
            e = (b - x) if x < xm else (a - x)
            d = c * e
        else:
            d = p / q
            u = x + d
            if u - a < t2 or b - u < t2:
                d = tol1 if x < xm else -tol1
        if abs(d) >= tol1:
            u = x + d
        elif d > 0.0:
            u = x + tol1
        else:
            u = x - tol1
        fu = f(u)
        if fu <= fx:
            if u < x:
                b = x
            else:
                a = x
            v, w, x = w, x, u
            fv, fw, fx = fw, fx, fu
        else:
            if u < x:
                a = u
            else:
                b = u
            if fu <= fw or w == x:
                v, fv, w, fw = w, fw, u, fu
            elif fu <= fv or v == x or v == w:
                v, fv = u, fu
    return x


def box_cox_lambda(x, lower: float, upper: float, freq: float) -> float:
    """forecast::BoxCox.lambda(x, "guerrero", lower, upper) for a ts of frequency freq."""
    x = [float(v) for v in x]
    if any(v <= 0 for v in x):
        lower = max(lower, 0.0)
    n = len(x)
    if n <= 2 * freq:
        return 1.0
    period = int(round(max(2.0, freq)))
    nyr = n // period
    nobst = nyr * period
    cols = [x[(n - nobst) + j * period:(n - nobst) + (j + 1) * period] for j in range(nyr)]
    mu = [r_col_mean(c) for c in cols]
    sdv = [r_sd(c) for c in cols]

    def cv(lam: float) -> float:
        rat = [sdv[j] / math.pow(mu[j], 1 - lam) for j in range(nyr)]
        return r_sd(rat) / r_mean(rat)

    return brent_fmin(lower, upper, cv)
