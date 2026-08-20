"""Error taxonomy for VIGIL."""


class VigilError(Exception):
    """Base class for all VIGIL errors."""


class ConfigRefusedError(VigilError):
    """A configuration that would violate governance (Section 0.1) was refused."""


class GovernanceViolationError(VigilError):
    """An attempt to mutate provider/model state without a consent channel."""


class ConsentRequiredError(VigilError):
    """An operation requires explicit operator consent before it may proceed."""


class ToolDisabledError(VigilError):
    """An act type is refused because the operator disabled that tool capability."""


class AppendOnlyViolationError(VigilError):
    """An attempt to mutate an append-only sacred structure."""


class ContextKeyError(VigilError, ValueError):
    """A context key is malformed or references an unknown channel/scope."""


class SecretDetectionError(VigilError):
    """A secret escaped a writer despite the redaction choke point."""


class GrudgeCloseError(VigilError):
    """A grudge closure was missing required artifacts."""


class RestraintError(VigilError):
    """The Threshold refused an outbound letter."""


class TemplateRequiredError(RestraintError):
    """WhatsApp out-of-window delivery requires a template message."""


class DistillateRejectedError(VigilError):
    """A savant returned a transcript-shaped payload instead of a distillate."""


class BraneError(VigilError):
    """A forge brane operation failed."""


class ReceiptError(VigilError):
    """An execution receipt could not be produced or persisted."""


class TickSkippedError(VigilError):
    """A tick was skipped because its quota could not be satisfied."""


class ProviderError(VigilError):
    """Provider registry or fetch failure."""


class KeyringUnavailableError(VigilError):
    """No usable secrets backend and no permitted fallback."""


class SetupError(VigilError):
    """A bootstrap setup step failed."""

    def __init__(self, message: str, *, receipts: list | None = None, exit_code: int = 1) -> None:
        super().__init__(message)
        self.receipts = receipts or []
        self.exit_code = exit_code


class ConsentRequired(VigilError, Exception):
    """Operator consent is required before proceeding."""


class SetupConsentError(SetupError):
    pass
