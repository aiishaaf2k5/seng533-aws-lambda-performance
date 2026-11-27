import argparse
import csv
import json
import os
import time
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

import requests
import psutil
from requests.adapters import HTTPAdapter


EXPECTED_PRIME_COUNT = 41538
EXPECTED_PRIME_LIMIT = 500000
EXPECTED_WORKLOAD = "trial-division-v1"
REQUEST_TIMEOUT = 60

REQUEST_FIELDS = [
    "run_id",
    "experiment",
    "memory_mb",
    "concurrency",
    "client_id",
    "request_number",
    "phase",
    "timestamp_utc",
    "latency_ms",
    "completed_utc",
    "completed_in_window",
    "status_code",
    "success",
    "prime_count",
    "prime_limit",
    "request_id",
    "environment_id",
    "first_in_environment",
    "workload_version",
    "error",
]

RESOURCE_FIELDS = [
    "run_id",
    "timestamp_utc",
    "cpu_percent",
    "max_core_cpu_percent",
    "memory_percent",
    "memory_used_mb",
    "network_sent_bytes",
    "network_received_bytes",
    "network_send_bytes_per_sec",
    "network_receive_bytes_per_sec",
]


def utc_timestamp():
    return datetime.now(timezone.utc).isoformat()


def create_session():
    session = requests.Session()

    adapter = HTTPAdapter(
        pool_connections=1,
        pool_maxsize=1,
        max_retries=0
    )

    session.mount("https://", adapter)
    return session


def send_request(session, url, client_id, request_number,
                 phase, args, run_id):

    row = {
        "run_id": run_id,
        "experiment": args.experiment,
        "memory_mb": args.memory,
        "concurrency": args.clients,
        "client_id": client_id,
        "request_number": request_number,
        "phase": phase,
        "timestamp_utc": utc_timestamp(),
        "latency_ms": "",
        "completed_utc": "",
        "completed_in_window": False,
        "status_code": "",
        "success": False,
        "prime_count": "",
        "prime_limit": "",
        "request_id": "",
        "environment_id": "",
        "first_in_environment": "",
        "workload_version": "",
        "error": "",
    }

    start = time.perf_counter()

    try:
        response = session.get(
            url,
            timeout=REQUEST_TIMEOUT,
            allow_redirects=False
        )

        row["latency_ms"] = round(
            (time.perf_counter() - start) * 1000, 3
        )

        row["status_code"] = response.status_code

        if response.status_code != 200:
            row["error"] = f"HTTP {response.status_code}"
            return row

        data = response.json()
        if not isinstance(data, dict):
            raise ValueError("Expected JSON object")

        for field in [
            "prime_count",
            "prime_limit",
            "request_id",
            "environment_id",
            "first_in_environment",
            "workload_version"
        ]:
            row[field] = data.get(field, "")

        row["success"] = (
            row["prime_count"] == EXPECTED_PRIME_COUNT
            and row["prime_limit"] == EXPECTED_PRIME_LIMIT
            and row["workload_version"] == EXPECTED_WORKLOAD
            and bool(row["request_id"])
            and bool(row["environment_id"])
            and isinstance(row["first_in_environment"], bool)
        )

        if not row["success"]:
            row["error"] = "Unexpected or incomplete response"

    except requests.exceptions.Timeout:
        row["error"] = "Request timeout"

    except requests.exceptions.RequestException as exc:
        row["error"] = type(exc).__name__

    except ValueError:
        row["error"] = "Invalid JSON response"

    finally:
        row["completed_utc"] = utc_timestamp()
        if row["latency_ms"] == "":
            row["latency_ms"] = round(
                (time.perf_counter() - start) * 1000, 3
            )

    return row


def monitor_resources(stop_event, resource_rows, run_id):

    psutil.cpu_percent(interval=None)
    psutil.cpu_percent(interval=None, percpu=True)

    previous_network = psutil.net_io_counters()
    previous_time = time.perf_counter()

    while not stop_event.wait(1):

        current_time = time.perf_counter()
        current_network = psutil.net_io_counters()
        elapsed = current_time - previous_time

        memory = psutil.virtual_memory()

        cpu = psutil.cpu_percent(interval=None)
        core_usage = psutil.cpu_percent(
            interval=None,
            percpu=True
        )

        resource_rows.append({
            "run_id": run_id,
            "timestamp_utc": utc_timestamp(),
            "cpu_percent": cpu,
            "max_core_cpu_percent": max(core_usage),
            "memory_percent": memory.percent,
            "memory_used_mb": round(
                memory.used / (1024 ** 2), 2
            ),
            "network_sent_bytes":
                current_network.bytes_sent,
            "network_received_bytes":
                current_network.bytes_recv,
            "network_send_bytes_per_sec": round(
                (current_network.bytes_sent -
                 previous_network.bytes_sent) / elapsed, 2
            ),
            "network_receive_bytes_per_sec": round(
                (current_network.bytes_recv -
                 previous_network.bytes_recv) / elapsed, 2
            ),
        })

        previous_network = current_network
        previous_time = current_time


def run_sequential(url, args, run_id):
    results = []
    warm = 0
    with create_session() as session:
        for _ in range(args.warmup_requests):
            results.append(send_request(session, url, 1, len(results)+1,
                                        "warmup", args, run_id))
        start_utc = utc_timestamp()
        start = time.perf_counter()
        while warm < args.requests and len(results) < args.max_attempts:
            row = send_request(session, url, 1, len(results)+1,
                               "measurement", args, run_id)
            row["completed_in_window"] = True
            results.append(row)
            if row["success"] and row["first_in_environment"] is False:
                warm += 1
            print(f"Warm successes: {warm}/{args.requests} | "
                  f"{row['latency_ms']} ms | Status: {row['status_code']}")
        elapsed = time.perf_counter() - start
    return results, elapsed, {
        "measurement_start_utc": start_utc,
        "measurement_end_utc": utc_timestamp(),
        "warm_successes": warm,
        "complete": warm == args.requests,
        "attempt_limit_reached": len(results) >= args.max_attempts,
    }


def run_concurrent(url, args, run_id):
    from datetime import timedelta
    timing = {}
    lock = threading.Lock()
    attempts = 0
    capped = False

    def initialize_timing():
        start = time.perf_counter()
        wall = datetime.now(timezone.utc)
        timing["warmup_end"] = start + args.warmup_seconds
        timing["test_end"] = timing["warmup_end"] + args.duration
        timing["start_utc"] = (wall + timedelta(seconds=args.warmup_seconds)).isoformat()
        timing["end_utc"] = (wall + timedelta(seconds=args.warmup_seconds + args.duration)).isoformat()

    barrier = threading.Barrier(args.clients, action=initialize_timing)

    def worker(client_id):
        nonlocal attempts, capped
        rows = []
        with create_session() as session:
            barrier.wait(timeout=30)
            while True:
                with lock:
                    now = time.perf_counter()
                    if now >= timing["test_end"]:
                        break
                    if attempts >= args.max_attempts:
                        capped = True
                        break
                    attempts += 1
                    phase = "warmup" if now < timing["warmup_end"] else "measurement"
                row = send_request(session, url, client_id, len(rows)+1,
                                   phase, args, run_id)
                completed = time.perf_counter()
                row["completed_in_window"] = timing["warmup_end"] <= completed < timing["test_end"]
                rows.append(row)
        return rows

    with ThreadPoolExecutor(max_workers=args.clients) as executor:
        futures = [executor.submit(worker, i) for i in range(1, args.clients+1)]
        results = [row for future in futures for row in future.result()]
    results.sort(key=lambda row: row["timestamp_utc"])
    return results, args.duration, {
        "measurement_start_utc": timing["start_utc"],
        "measurement_end_utc": timing["end_utc"],
        "complete": not capped,
        "attempt_limit_reached": capped,
    }


def save_csv(path, rows, fieldnames):

    path.parent.mkdir(parents=True, exist_ok=True)

    with open(
        path, "w", newline="", encoding="utf-8"
    ) as file:

        writer = csv.DictWriter(
            file,
            fieldnames=fieldnames
        )

        writer.writeheader()
        writer.writerows(rows)


def print_summary(results, elapsed, metadata):

    measured = [
        row for row in results
        if row["phase"] == "measurement"
    ]

    successful = [
        row for row in measured
        if row["success"]
    ]

    failures = len(measured) - len(successful)

    throttled = sum(
        row["status_code"] == 429
        for row in measured
    )

    cold_observations = sum(
        row["first_in_environment"] is True
        for row in measured
    )

    print("\n========== RUN SUMMARY ==========")
    print(f"Measurement requests: {len(measured)}")
    print(f"Successful requests: {len(successful)}")
    print(f"Failed requests: {failures}")
    print(f"HTTP 429 responses: {throttled}")
    print(f"Cold-start indicators: {cold_observations}")
    print(f"Measurement duration: {elapsed:.2f} seconds")

    if measured:

        failure_rate = failures / len(measured) * 100

        print(f"Failure rate: {failure_rate:.2f}%")

    if elapsed > 0 and metadata["complete"]:

        throughput = sum(row["success"] and row["completed_in_window"] for row in results) / elapsed

        print(
            f"Successful throughput: "
            f"{throughput:.3f} requests/sec"
        )

    print(f"Run complete: {metadata['complete']}")
    print("=================================")


def main():

    parser = argparse.ArgumentParser(
        description="SENG 533 AWS Lambda Load Generator"
    )

    parser.add_argument(
        "--experiment",
        choices=["pilot", "memory", "concurrency"],
        required=True
    )

    parser.add_argument(
        "--mode",
        choices=["sequential", "concurrent"],
        required=True
    )

    parser.add_argument("--memory", type=int, required=True)
    parser.add_argument("--clients", type=int, default=1)
    parser.add_argument("--requests", type=int, default=100)
    parser.add_argument("--duration", type=int, default=60)

    parser.add_argument(
        "--warmup-requests",
        type=int,
        default=1
    )

    parser.add_argument(
        "--warmup-seconds",
        type=int,
        default=10
    )

    parser.add_argument("--run", type=int, default=1)
    parser.add_argument("--output", required=True)

    parser.add_argument("--max-attempts", type=int, default=1000)
    args = parser.parse_args()
    if not 1 <= args.max_attempts <= 5000:
        parser.error("Max attempts must be between 1 and 5000.")
    if args.clients > 20 or args.memory < 1:
        parser.error("Use at most 20 clients and a positive memory label.")
    if args.mode == "sequential" and args.max_attempts < args.requests + args.warmup_requests:
        parser.error("Attempt limit is too small for the requested run.")

    if args.clients < 1 or args.requests < 1:
        parser.error("Clients and requests must be positive.")

    if args.duration < 1:
        parser.error("Duration must be positive.")

    if args.warmup_requests < 0 or args.warmup_seconds < 0:
        parser.error("Warm-up values cannot be negative.")

    if args.mode == "sequential" and args.clients != 1:
        parser.error("Sequential mode requires one client.")

    url = os.environ.get("LAMBDA_URL")

    if not url:
        parser.error(
            "Set the LAMBDA_URL environment variable first."
        )

    run_id = (
        f"{args.experiment}_{args.memory}mb_"
        f"{args.clients}clients_run{args.run:02d}_"
        f"{uuid.uuid4().hex[:8]}"
    )

    resource_rows = []
    stop_event = threading.Event()

    monitor = threading.Thread(
        target=monitor_resources,
        args=(stop_event, resource_rows, run_id),
        daemon=True
    )

    print(f"Run ID: {run_id}")
    print(f"Experiment: {args.experiment}")
    print(f"Mode: {args.mode}")
    print(f"Memory label: {args.memory} MB")
    print(f"Clients: {args.clients}")

    monitor.start()

    try:

        if args.mode == "sequential":
            results, elapsed, metadata = run_sequential(
                url, args, run_id
            )

        else:
            results, elapsed, metadata = run_concurrent(
                url, args, run_id
            )

    finally:
        stop_event.set()
        monitor.join()

    output_folder = Path(args.output)

    request_file = (
        output_folder / f"{run_id}_requests.csv"
    )

    resource_file = (
        output_folder / f"{run_id}_resources.csv"
    )

    save_csv(request_file, results, REQUEST_FIELDS)

    save_csv(
        resource_file,
        resource_rows,
        RESOURCE_FIELDS
    )

    metadata.update(vars(args))
    metadata.update({"run_id": run_id, "measurement_duration_seconds": elapsed,
                     "total_attempts": len(results),
                     "successful_completions_in_window": sum(r["success"] and r["completed_in_window"] for r in results)})
    metadata_file = output_folder / f"{run_id}_metadata.json"
    metadata_file.write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    print_summary(results, elapsed, metadata)
    print(f"Metadata saved to: {metadata_file}")

    print(f"\nRequest data saved to: {request_file}")
    print(f"Resource data saved to: {resource_file}")


if __name__ == "__main__":
    main()
