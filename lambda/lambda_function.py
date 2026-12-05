"""SENG 533 fixed CPU workload. Recompute on every invocation."""
import json
import math
import uuid

PRIME_LIMIT = 500_000
WORKLOAD_VERSION = "trial-division-v1"
ENVIRONMENT_ID = str(uuid.uuid4())
_first_in_environment = True


def count_primes_below(limit):
    count = int(limit > 2)
    for candidate in range(3, limit, 2):
        for divisor in range(3, math.isqrt(candidate) + 1, 2):
            if candidate % divisor == 0:
                break
        else:
            count += 1
    return count


def lambda_handler(event, context):
    global _first_in_environment
    first = _first_in_environment
    _first_in_environment = False
    result = {
        "prime_limit": PRIME_LIMIT,
        "prime_count": count_primes_below(PRIME_LIMIT),
        "request_id": context.aws_request_id,
        "environment_id": ENVIRONMENT_ID,
        "first_in_environment": first,
        "workload_version": WORKLOAD_VERSION,
    }
    print(json.dumps(result, separators=(",", ":")))
    return {
        "statusCode": 200,
        "headers": {"Content-Type": "application/json", "Cache-Control": "no-store"},
        "body": json.dumps(result, separators=(",", ":")),
    }
