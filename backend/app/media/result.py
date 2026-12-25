from dataclasses import dataclass, field


@dataclass
class CheckResult:
    rule: str
    passed: bool
    measured: str = ""
    message: str = ""  # a clear fix for the customer when it fails


@dataclass
class Outcome:
    """What the pipeline returns for one file."""
    input_checks: list[CheckResult] = field(default_factory=list)
    output_checks: list[CheckResult] = field(default_factory=list)
    output: bytes | None = None
    output_mime: str = ""
    preview: bytes | None = None
    fields: dict[str, str] = field(default_factory=dict)
    confidence: float = 1.0
    provider: str = ""
    weak: bool = False  # weak OCR: staff check after payment
    staff_reason: str = ""  # we made a file but a person must look (e.g. KB minimum not reached)
    delete_now: bool = False  # e.g. Aadhaar found: reject and delete the original at once
    # Keep the result but delete the upload at once: a payment card photo may hold the full card number
    # (PCI DSS), and only our masked copy may be kept.
    delete_original: bool = False
    # Numbers for the rulers the browser draws on the preview (plan-ui-speed phase 3): output px, and the
    # head's top and bottom as % of the photo height, measured on the final crop.
    overlay: dict = field(default_factory=dict)

    @property
    def input_ok(self) -> bool:
        return all(c.passed for c in self.input_checks)

    @property
    def output_ok(self) -> bool:
        return self.output is not None and bool(self.output_checks) and all(c.passed for c in self.output_checks)

    @property
    def customer_fix(self) -> str:
        """The first failed check's message, e.g. 'Face is too small'."""
        for c in self.input_checks:
            if not c.passed:
                return c.message
        return ""


def ok(rule: str, measured: str = "") -> CheckResult:
    return CheckResult(rule, True, measured)


def fail(rule: str, message: str, measured: str = "") -> CheckResult:
    return CheckResult(rule, False, measured, message)
