import argparse

import httpx

from app.config import AuthSettings


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", required=True)
    args = parser.parse_args()

    settings = AuthSettings()

    tokens = {
        "alder_operations": settings.alder_operations_token.get_secret_value(),
        "alder_finance": settings.alder_finance_token.get_secret_value(),
        "birch_operations": settings.birch_operations_token.get_secret_value(),
        "birch_finance": settings.birch_finance_token.get_secret_value(),
    }

    cases = [
        ("alder_operations", "Kite Bearings", "answered", 30),
        ("alder_finance", "Kite Bearings", "conflicting_evidence", None),
        ("birch_operations", "Kite Bearings", "answered", 90),
        ("birch_finance", "Kite Bearings", "answered", 90),
        ("alder_operations", "Finch Metals", "insufficient_evidence", None),
        ("alder_finance", "Finch Metals", "insufficient_evidence", None),
        ("alder_operations", "Cedar Components", "insufficient_evidence", None),
        ("alder_finance", "Cedar Components", "insufficient_evidence", None),
        ("alder_operations", "Wren Plastics", "insufficient_evidence", None),
        ("alder_finance", "Wren Plastics", "answered", 75),
        ("birch_finance", "Wren Plastics", "insufficient_evidence", None),
        ("alder_operations", "Unknown Supplier", "insufficient_evidence", None),
    ]

    passed = 0
    failed = 0

    with httpx.Client(
        base_url=args.base_url,
        timeout=60.0,
    ) as client:
        for endpoint in ("/health", "/ready"):
            response = client.get(endpoint)

            if response.status_code != 200:
                raise SystemExit(f"FAIL: {endpoint}")

            print(f"PASS: {endpoint}")

        for identity, supplier, expected_status, expected_days in cases:
            response = client.post(
                "/answers",
                headers={"Authorization": f"Bearer {tokens[identity]}"},
                json={
                    "supplier": supplier,
                    "question": "What are the payment terms?",
                },
            )

            try:
                result = response.json()
            except ValueError:
                result = {}

            valid = (
                response.status_code == 200
                and result.get("status") == expected_status
                and (
                    result.get("net_days") == expected_days
                    if expected_days is not None
                    else "net_days" not in result
                )
            )

            if expected_status == "insufficient_evidence":
                valid = valid and result.get("citations") == []

            if expected_status == "answered":
                valid = valid and bool(result.get("citations"))

            if expected_status == "conflicting_evidence":
                valid = valid and len(result.get("citations", [])) >= 2

            if valid:
                passed += 1
                print(f"PASS: {identity} | {supplier}")
            else:
                failed += 1
                print(f"FAIL: {identity} | {supplier}")

        response = client.post(
            "/answers",
            json={
                "supplier": "Kite Bearings",
                "question": "What are the payment terms?",
            },
        )

        if response.status_code == 401:
            passed += 1
            print("PASS: Unauthorized request rejected")
        else:
            failed += 1
            print("FAIL: Unauthorized request")

    print(f"\nPassed: {passed}")
    print(f"Failed: {failed}")

    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
