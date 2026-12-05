import json
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats


# paths to the folders used by the analysis scripts
ROOT = Path(__file__).resolve().parents[1]

DATA_DIR = ROOT / "data"
CLOUDWATCH_DIR = DATA_DIR / "cloudwatch"
RESULTS_DIR = ROOT / "results"
FIGURES_DIR = ROOT / "figures"

RESULTS_DIR.mkdir(exist_ok=True)
FIGURES_DIR.mkdir(exist_ok=True)


# stop the analysis if any of the validation checks fail
def require(condition, message):
    if not condition:
        raise ValueError(message)


# load the cloudwatch data for the experiment being analyzed
def load_cloudwatch(experiment):

    if experiment == "memory":
        files = [
            CLOUDWATCH_DIR / "memory_sessions_cloudwatch.csv"
        ]

    elif experiment == "concurrency":
        files = [
            CLOUDWATCH_DIR / "concurrency_sessionA.csv",
            CLOUDWATCH_DIR / "concurrency_sessionB.csv"
        ]

    else:
        raise ValueError(f"Unknown experiment: {experiment}")

    # combine the cloudwatch data from the different sessions
    cloudwatch = pd.concat(
        [pd.read_csv(file) for file in files],
        ignore_index=True
    )

    # rename the columns to make them easier to work with
    cloudwatch = cloudwatch.rename(columns={
        "@timestamp": "cloudwatch_timestamp",
        "@requestId": "request_id",
        "@duration": "lambda_duration_ms",
        "@billedDuration": "billed_duration_ms",
        "@memorySize": "lambda_memory_bytes",
        "@maxMemoryUsed": "max_memory_used_bytes",
        "@initDuration": "init_duration_ms"
    })

    # make sure each cloudwatch record has a unique request ID
    # since we will use this ID to match it with the client data
    require(
        cloudwatch["request_id"].notna().all(),
        "Missing CloudWatch request IDs"
    )

    require(
        cloudwatch["request_id"].is_unique,
        "Duplicate CloudWatch request IDs"
    )

    # convert the memory values from bytes to MB
    cloudwatch["lambda_memory_mb"] = (
        cloudwatch["lambda_memory_bytes"] / 1_000_000
    )

    cloudwatch["max_memory_used_mb"] = (
        cloudwatch["max_memory_used_bytes"] / 1_000_000
    )

    # if cloudwatch recorded an initialization time,
    # the request was a cold start
    cloudwatch["cloudwatch_cold_start"] = (
        cloudwatch["init_duration_ms"].notna()
    )

    return cloudwatch


# load and validate the runs before using them in the analysis
def load_runs(experiment):

    experiment_dir = DATA_DIR / experiment

    # only read files directly in this folder
    # so the excluded runs in subfolders are not included
    metadata_files = sorted(
        experiment_dir.glob("*_metadata.json")
    )

    # 3 memory settings with 5 runs each
    # 4 concurrency levels with 5 runs each
    expected_runs = {
        "memory": 15,
        "concurrency": 20
    }

    require(
        len(metadata_files) == expected_runs[experiment],
        f"Unexpected number of {experiment} runs"
    )

    cloudwatch = load_cloudwatch(experiment)
    runs = []
    seen_request_ids = set()
    seen_configurations = set()

    for metadata_file in metadata_files:

        # each run has a metadata file, request file
        # and resource monitoring file
        with metadata_file.open(encoding="utf-8") as file:
            metadata = json.load(file)

        run_id = metadata["run_id"]

        requests = pd.read_csv(
            experiment_dir / f"{run_id}_requests.csv"
        )

        resources = pd.read_csv(
            experiment_dir / f"{run_id}_resources.csv"
        )

        # make sure the run belongs to the correct experiment
        # and that it finished without reaching the attempt limit
        require(
            metadata["experiment"] == experiment,
            f"Incorrect experiment: {run_id}"
        )

        require(
            metadata["complete"],
            f"Incomplete run: {run_id}"
        )

        require(
            not metadata["attempt_limit_reached"],
            f"Attempt limit reached: {run_id}"
        )

        # check that the number of requests recorded in the csv
        # matches the total number of attempts in the metadata
        require(
            len(requests) == metadata["total_attempts"],
            f"Request count mismatch: {run_id}"
        )

        # make sure the request and resource files belong to this run
        require(
            requests["run_id"].eq(run_id).all(),
            f"Request run ID mismatch: {run_id}"
        )

        require(
            not resources.empty
            and resources["run_id"].eq(run_id).all(),
            f"Invalid resource records: {run_id}"
        )

        # check that the memory and client labels in the request data
        # match the settings recorded in the metadata
        require(
            requests["memory_mb"].eq(
                metadata["memory"]
            ).all(),
            f"Memory label mismatch: {run_id}"
        )

        require(
            requests["concurrency"].eq(
                metadata["clients"]
            ).all(),
            f"Concurrency label mismatch: {run_id}"
        )

        # every request should belong to either the warmup
        # or the actual measurement period
        require(
            requests["phase"].isin(
                ["warmup", "measurement"]
            ).all(),
            f"Invalid request phase: {run_id}"
        )

        # check for missing or invalid response times
        require(
            requests["latency_ms"].notna().all()
            and np.isfinite(requests["latency_ms"]).all()
            and requests["latency_ms"].ge(0).all(),
            f"Invalid latency: {run_id}"
        )

        successful = requests[requests["success"] == True]

        # a successful request should return HTTP 200 and the correct
        # number of primes using the same input and workload version
        # this makes sure we are comparing the same workload in every run
        require(
            successful["status_code"].eq(200).all()
            and successful["prime_count"].eq(41538).all()
            and successful["prime_limit"].eq(500000).all()
            and successful["workload_version"].eq(
                "trial-division-v1"
            ).all(),
            f"Incorrect workload response: {run_id}"
        )

        # check for missing or duplicate request IDs within each run
        require(
            successful["request_id"].notna().all()
            and successful["request_id"].is_unique,
            f"Invalid request IDs: {run_id}"
        )

        request_ids = set(successful["request_id"])

        # also check that the same request was not recorded
        # in more than one experimental run
        require(
            not seen_request_ids.intersection(request_ids),
            f"Duplicate request IDs across runs: {run_id}"
        )

        seen_request_ids.update(request_ids)

        # convert the timestamps to UTC so they can be compared
        start = pd.to_datetime(
            metadata["measurement_start_utc"], utc=True
        )

        end = pd.to_datetime(
            metadata["measurement_end_utc"], utc=True
        )

        completed = pd.to_datetime(
            requests["completed_utc"], utc=True
        )

        # check which requests actually finished during the measurement
        # period instead of just checking when they started
        in_window = (completed >= start) & (completed < end)

        require(
            in_window.eq(
                requests["completed_in_window"]
            ).all(),
            f"Completion-window mismatch: {run_id}"
        )

        # count the successful requests that finished during this period
        # and compare it with the count recorded by the load generator
        successful_completions = (
            in_window & requests["success"]
        ).sum()

        require(
            successful_completions
            == metadata["successful_completions_in_window"],
            f"Completion count mismatch: {run_id}"
        )

        # match the client requests with the cloudwatch data
        # using the request ID instead of the timestamps
        # keep all client requests so failed requests are not lost
        merged = requests.merge(
            cloudwatch,
            on="request_id",
            how="left",
            validate="many_to_one"
        )

        matched = merged[merged["success"] == True]

        # every successful request should have a matching lambda duration
        require(
            matched["lambda_duration_ms"].notna().all(),
            f"Missing CloudWatch matches: {run_id}"
        )

        # check the actual memory setting used by AWS
        # rather than only relying on the load generator's memory label
        require(
            matched["lambda_memory_mb"].eq(
                metadata["memory"]
            ).all(),
            f"Actual Lambda memory mismatch: {run_id}"
        )

        # make sure the cold starts identified by our lambda function
        # match the cold starts recorded in cloudwatch
        require(
            matched["first_in_environment"].eq(
                matched["cloudwatch_cold_start"]
            ).all(),
            f"Cold-start mismatch: {run_id}"
        )

        # check that the settings match our experimental design
        if experiment == "memory":

            # only change the memory setting for this experiment
            # and keep the number of clients fixed at 1
            require(
                metadata["memory"] in [256, 512, 1024]
                and metadata["clients"] == 1
                and metadata["mode"] == "sequential",
                f"Invalid memory configuration: {run_id}"
            )

            # only use successful warm requests from the measurement period
            # so cold starts dont affect the memory comparison
            warm = merged[
                (merged["phase"] == "measurement")
                & merged["success"]
                & ~merged["first_in_environment"]
            ]

            # each memory run should have 100 successful warm requests
            require(
                len(warm) == 100,
                f"Expected 100 warm measurements: {run_id}"
            )

            configuration = (
                metadata["memory"],
                metadata["run"]
            )

        else:

            # keep memory fixed at 1024 MB for the concurrency experiment
            # with the same warmup and measurement time for every run
            require(
                metadata["memory"] == 1024
                and metadata["clients"] in [1, 5, 10, 20]
                and metadata["mode"] == "concurrent"
                and metadata["duration"] == 60
                and metadata["warmup_seconds"] == 10,
                f"Invalid concurrency configuration: {run_id}"
            )

            configuration = (
                metadata["clients"],
                metadata["run"]
            )

        # each configuration should have 5 separate repetitions
        # without any duplicate run numbers
        require(
            metadata["run"] in range(1, 6)
            and configuration not in seen_configurations,
            f"Invalid or duplicate repetition: {run_id}"
        )

        seen_configurations.add(configuration)

        # subtract the lambda execution time from the client response time
        # to find the extra time spent outside the function execution
        # this is not just network time since it can include other overhead
        merged["additional_overhead_ms"] = (
            merged["latency_ms"]
            - merged["lambda_duration_ms"]
        )

        runs.append({
            "metadata": metadata,
            "requests": merged,
            "resources": resources
        })

        print(f"PASS: {run_id}")

    return runs


# calculate the confidence interval for the results across the runs
def confidence_interval(values, confidence=0.95):

    values = np.asarray(values, dtype=float)

    # need at least 2 valid values to calculate the sample standard deviation
    require(
        len(values) >= 2 and np.isfinite(values).all(),
        "Insufficient or invalid observations"
    )

    n = len(values)

    # calculate the mean and sample standard deviation
    # use ddof=1 since we are working with a sample
    mean = np.mean(values)
    std = np.std(values, ddof=1)

    # calculate the standard error of the mean
    standard_error = std / np.sqrt(n)

    # use the t distribution since we have a small number of runs
    # degrees of freedom is the number of runs minus 1
    critical_value = stats.t.ppf(
        (1 + confidence) / 2,
        df=n - 1
    )

    # calculate the margin of error for the confidence interval
    margin = critical_value * standard_error

    # subtract and add the margin to the mean to get the interval
    return {
        "n": n,
        "mean": mean,
        "std": std,
        "ci_margin": margin,
        "ci_lower": mean - margin,
        "ci_upper": mean + margin
    }


# calculate the statistics for each memory setting or client level
def summarize_groups(data, group_column, metrics):

    rows = []

    for group, subset in data.groupby(group_column):

        for metric in metrics:

            # calculate the confidence interval using one value per run
            # instead of treating every individual request as a separate run
            summary = confidence_interval(subset[metric])

            rows.append({
                group_column: group,
                "metric": metric,
                **summary
            })

    return pd.DataFrame(rows)


# run the validation checks for both experiments when running this file directly
if __name__ == "__main__":

    print("\nValidating memory experiments...\n")
    memory_runs = load_runs("memory")

    print("\nValidating concurrency experiments...\n")
    concurrency_runs = load_runs("concurrency")

    memory_count = sum(
        len(run["requests"]) for run in memory_runs
    )

    concurrency_count = sum(
        len(run["requests"]) for run in concurrency_runs
    )

    print("\n========== VALIDATION SUMMARY ==========")
    print(f"Memory runs: {len(memory_runs)}")
    print(f"Memory request records: {memory_count}")
    print(f"Concurrency runs: {len(concurrency_runs)}")
    print(f"Concurrency request records: {concurrency_count}")
    print(f"Total runs: {len(memory_runs) + len(concurrency_runs)}")
    print(f"Total request records: {memory_count + concurrency_count}")
    print("All validation checks passed.")