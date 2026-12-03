import os
from pathlib import Path

FEWS_API_URL = r"https://www.hydrobase.nl/fews/nzv/FewsWebServices/rest/fewspiservice/v1/"

DATA_DIR = Path(__file__).parent / "data"


def read_test_environment() -> dict[str, str]:
    """Read test configuration from the process and local dotenv files."""
    settings = dict(os.environ)
    for path in (DATA_DIR.parent.parent / ".env.development", DATA_DIR.parent.parent / ".env"):
        if not path.is_file():
            continue
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                settings.setdefault(key.strip(), value.strip().strip('"').strip("'"))
    return settings


def parse_verify_setting(raw_value: str) -> bool | str:
    if raw_value.lower() in {"1", "true", "yes", "on"}:
        return True
    if raw_value.lower() in {"0", "false", "no", "off"}:
        return False
    return raw_value
