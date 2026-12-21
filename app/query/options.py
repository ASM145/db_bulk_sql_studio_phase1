from dataclasses import dataclass


@dataclass(frozen=True)
class ValidationPolicy:
    strict: bool = False
    strict_in_prod: bool = True
    require_verified: bool = False

    def is_strict(self, environment: str = "DEV") -> bool:
        return self.strict or (self.strict_in_prod and str(environment).upper() == "PROD")


@dataclass(frozen=True)
class GenerationOptions:
    variant: str = "bulk"
    batch_size: int = 0
    transaction: bool = False
    separate_verification: bool = False
    check_syntax: bool = True

    def __post_init__(self):
        if self.variant not in ("bulk", "individual", "both"):
            raise ValueError("SQL variant must be bulk, individual, or both.")
        if not isinstance(self.batch_size, int) or isinstance(self.batch_size, bool) or self.batch_size < 0:
            raise ValueError("Batch size must be zero (all rows) or a positive integer.")
