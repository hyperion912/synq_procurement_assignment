import argparse
import json
from collections import Counter
from pathlib import Path

import httpx

from app.config import AuthSettings


SUCCESS_STATUSES = {
    "applied",
    "stale",
    "retry",
    "duplicate_revision",
}


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument("fixture", type=Path)

    parser.add_argument(
        "--base-url",
        default="http://127.0.0.1:8000",
    )

    args = parser.parse_args()

    settings = AuthSettings()

    tokens = {
        "alder_feed": settings.alder_feed_token.get_secret_value(),
        "birch_feed": settings.birch_feed_token.get_secret_value(),
    }

    counts = Counter()
    unexpected = 0

    with httpx.Client(
        base_url=args.base_url,
        timeout=15.0,
    ) as client:
        with args.fixture.open(encoding="utf-8") as file:
            for line_number, line in enumerate(file, start=1):
                if not line.strip():
                    continue

                record = json.loads(line)

                feed = record["feed"].strip().casefold()
                event = record["event"]

                if feed not in tokens:
                    raise SystemExit(f"Unknown feed at line {line_number}")

                try:
                    response = client.post(
                        "/events",
                        json=event,
                        headers={"Authorization": f"Bearer {tokens[feed]}"},
                    )

                except httpx.RequestError:
                    print(f"Line {line_number}: request failed")
                    counts["request_failed"] += 1
                    unexpected += 1
                    continue

                if response.status_code == 409:
                    status = "conflict"

                elif response.is_success:
                    status = response.json().get("status")

                    if status not in SUCCESS_STATUSES:
                        status = "unexpected_response"
                        unexpected += 1

                else:
                    status = f"http_{response.status_code}"
                    unexpected += 1

                counts[status] += 1

                print(f"Line {line_number}: {feed} -> {status}")

    print("\nReplay summary")

    for status, count in sorted(counts.items()):
        print(f"{status}: {count}")

    if unexpected:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
