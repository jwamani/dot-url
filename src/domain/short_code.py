import re

MAX_CODE_LENGTH = 10
_VALID_CODE = re.compile(rf"[A-Za-z0-9_-]{{1,{MAX_CODE_LENGTH}}}")


def is_valid_code(code: str) -> bool:
    """Tell whether a link with this code could exist at all."""
    return _VALID_CODE.fullmatch(code) is not None
