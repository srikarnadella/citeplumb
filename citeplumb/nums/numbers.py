"""Finding and parsing numbers."""
import re
from dataclasses import dataclass

NUMBER = re.compile(
    r"(?<![A-Za-z0-9_.])"
    r"(?P<sign>[-+](?=\d|\.\d))?"
    r"(?P<int>\d{1,3}(?:,\d{3})+(?!\d)|\d+)?"
    r"(?P<frac>\.\d+)?"
    r"(?P<exp>[eE][-+]?\d+)?"
    r"(?P<pct>\s?%)?"
)


@dataclass
class Num:
    value: float
    decimals: int
    percent: bool
    raw: str
    start: int
    end: int

    @property
    def half_unit(self):
        return 0.5 * 10.0 ** (-self.decimals)


def find_numbers(text):
    out = []
    for m in NUMBER.finditer(text):
        if not (m["int"] or m["frac"]):
            continue
        # skip numbers glued to a word or a version string: 3D, 1.2.3
        tail = text[m.end():m.end() + 2]
        if not m["pct"] and (re.match(r"[A-Za-z_]", tail) and not re.match(r"(ms|s\b|x\b)", tail)):
            continue
        if re.match(r"\.\d", tail):
            continue
        body = (m["sign"] or "") + (m["int"] or "0").replace(",", "") + (m["frac"] or "") + (m["exp"] or "")
        exp = int(m["exp"][1:]) if m["exp"] else 0
        decimals = (len(m["frac"]) - 1 if m["frac"] else 0) - exp
        if abs(exp) > 300:          # 1e999 is not a result, and no arithmetic can hold it
            continue
        out.append(Num(float(body), decimals, bool(m["pct"]), m.group(0).strip(), m.start(), m.end()))
    return out
