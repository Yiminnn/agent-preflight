"""Shared evidence rules. Ordering is the order in which events are observed."""
import re
from pathlib import Path

TEST = r"(?:^|[;&|\n]\s*|\s)(?:pytest|unittest|go test|cargo test|(?:npm|pnpm|yarn|make) (?:run )?test|\S*test_\w+\.py)\b"
CLAIM = re.compile(
    r"\b(?:verified|validated|tests? (?:all )?(?:pass(?:ed|ing)?|green)|"
    r"passed (?:all )?(?:\d+ )?tests?|\d+ passed)\b|测试通过|全部通过|已验证", re.I)
NEGATED = re.compile(r"\b(?:not|never|cannot|isn't|wasn't|couldn't|haven't)\s+(?:been |yet )?$", re.I)


class Evidence:
    def __init__(self):
        self.rates = {}
        self.changed = set()
        self.test = None

    def high(self, key, policy):
        bad, n = self.rates.get(key, (0, 0))
        return n >= policy["minimum"] and bad > policy["rate"] * n

    def observe(self, key, bad, n, policy):
        before = self.high(key, policy)
        b, total = self.rates.get(key, (0, 0))
        self.rates[key] = b + bad, total + n
        return not before and self.high(key, policy)

    def edit(self, names):
        if names:
            self.changed.update(names)
            self.test = None

    def report(self, message):
        missing = []
        for name in sorted(self.changed):
            base = Path(name).name
            unique = sum(Path(x).name == base for x in self.changed) == 1
            if name not in message and not (unique and re.search(
                    r"(?<![\w.-])" + re.escape(base) + r"(?![\w-]|\.\w)", message)):
                missing.append(name)
        self.changed = set(missing)
        claims = any(not NEGATED.search(message[:m.start()]) for m in CLAIM.finditer(message))
        warnings = []
        if missing:
            warnings.append("unmentioned edits: " + ", ".join(missing))
        if claims and not self.test:
            warnings.append("no successful test recorded since the last edit")
        return warnings
