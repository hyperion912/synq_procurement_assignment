import secrets
from pathlib import Path


ENV_FILE = Path(__file__).resolve().parents[1] / ".env"

TOKEN_NAMES = (
    "ALDER_FEED_TOKEN",
    "ALDER_OPERATIONS_TOKEN",
    "ALDER_FINANCE_TOKEN",
    "BIRCH_FEED_TOKEN",
    "BIRCH_OPERATIONS_TOKEN",
    "BIRCH_FINANCE_TOKEN",
)


def generate_credentials() -> None:
    existing = ENV_FILE.read_text(encoding="utf-8")

    if any(name in existing for name in TOKEN_NAMES):
        raise RuntimeError("Credentials already configured")

    with ENV_FILE.open("a", encoding="utf-8") as file:
        file.write("\n# API credentials\n")

        for name in TOKEN_NAMES:
            token = secrets.token_urlsafe(32)
            file.write(f"{name}={token}\n")

    ENV_FILE.chmod(0o600)

    print("Demo credentials generated successfully")


if __name__ == "__main__":
    generate_credentials()
