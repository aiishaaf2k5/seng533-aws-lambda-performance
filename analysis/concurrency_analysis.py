import matplotlib.pyplot as plt
import pandas as pd

from common import (
    load_runs,
    summarize_groups,
    RESULTS_DIR,
    FIGURES_DIR
)


METRICS = [
    "throughput_rps",
    "client_median_ms",
    "client_p95_ms",
    "lambda_median_ms",
    "overhead_median_ms",
    "failure_rate_percent"
]


def analyze_concurrency():

    runs = load_runs("concurrency")
    rows = []

    for run in runs:

        metadata = run["metadata"]
        requests = run["requests"]

        # only look at requests that started during the measurement period
        measured = requests[
            requests["phase"] == "measurement"
        ]

        # only use successful requests for the latency calculations
        successful = measured[
            measured["success"]
        ]

        failures = (~measured["success"]).sum()

        # check how many requests were throttled by looking for HTTP 429 responses
        throttles = (
            measured["status_code"] == 429
        ).sum()

        # unlike the memory experiment, we keep cold starts
        # in the latency calculations for this experiment
        cold_starts = (
            successful["first_in_environment"]
        ).sum()

        # for throughput we need to count requests that actually finished
        # during the measurement period, regardless of when they started
        completions = requests[
            requests["success"]
            & requests["completed_in_window"]
        ]

        duration = metadata["duration"]

        # throughput = number of successful completions / measurement time
        # the measurement time is 60 seconds for each run
        throughput = len(completions) / duration

        # calculate the performance metrics for each individual run
        rows.append({
            "run_id": metadata["run_id"],
            "memory_mb": metadata["memory"],
            "clients": metadata["clients"],
            "run": metadata["run"],

            "measurement_duration_seconds": duration,

            "measurement_requests": len(measured),

            "successful_measurement_requests":
                len(successful),

            "successful_completions_in_window":
                len(completions),

            "failed_requests": failures,

            "http_429_responses": throttles,

            "measurement_cold_starts": cold_starts,

            "throughput_rps": throughput,

            # use the median to reduce the effect of unusually high response times
            "client_median_ms":
                successful["latency_ms"].median(),

            # use p95 to see if the slower requests take longer
            # as the number of clients increases
            "client_p95_ms":
                successful["latency_ms"].quantile(0.95),

            # time spent executing the function on AWS
            "lambda_median_ms":
                successful["lambda_duration_ms"].median(),

            # extra time outside the lambda function execution
            "overhead_median_ms":
                successful["additional_overhead_ms"].median(),

            # calculate the failure rate using all measurement requests
            "failure_rate_percent":
                failures / len(measured) * 100
        })

    run_results = pd.DataFrame(rows)

    run_results = run_results.sort_values(
        ["clients", "run"]
    )

    run_results.to_csv(
        RESULTS_DIR / "concurrency_run_statistics.csv",
        index=False
    )

    # group the results by number of clients and calculate the mean
    # and 95% confidence interval across the 5 runs for each client level
    summary = summarize_groups(
        run_results,
        "clients",
        METRICS
    )

    summary.to_csv(
        RESULTS_DIR / "concurrency_summary.csv",
        index=False
    )

    return run_results, summary


def calculate_scaling(summary):

    throughput = summary[
        summary["metric"] == "throughput_rps"
    ].sort_values("clients").copy()

    # use the mean throughput with 1 client as the baseline
    # for comparing the other client levels
    baseline = throughput.loc[
        throughput["clients"] == 1,
        "mean"
    ].iloc[0]

    scaling = pd.DataFrame({
        "clients": throughput["clients"],
        "observed_throughput_rps": throughput["mean"],
        "ci_margin": throughput["ci_margin"]
    })

    # if the system scaled perfectly, doubling the number
    # of clients would also double the throughput
    scaling["ideal_throughput_rps"] = (
        baseline * scaling["clients"]
    )

    # calculate how many times higher the throughput is
    # compared to the throughput with 1 client
    scaling["speedup"] = (
        scaling["observed_throughput_rps"] / baseline
    )

    # compare the actual throughput with the ideal throughput
    # an efficiency close to 100% means scaling is close to linear
    scaling["scaling_efficiency_percent"] = (
        scaling["observed_throughput_rps"]
        / scaling["ideal_throughput_rps"]
        * 100
    )

    scaling.to_csv(
        RESULTS_DIR / "concurrency_scaling.csv",
        index=False
    )

    return scaling


def plot_throughput(scaling):

    fig, ax = plt.subplots(figsize=(7, 4.5))

    # plot the measured throughput with 95% confidence intervals
    ax.errorbar(
        scaling["clients"],
        scaling["observed_throughput_rps"],
        yerr=scaling["ci_margin"],
        marker="o",
        markersize=7,
        linewidth=2,
        capsize=5,
        label="Observed throughput"
    )

    # add the ideal throughput to see how close
    # the actual results are to linear scaling
    ax.plot(
        scaling["clients"],
        scaling["ideal_throughput_rps"],
        linestyle="--",
        linewidth=2,
        label="Ideal linear scaling"
    )

    ax.set_xlabel("Concurrent clients")
    ax.set_ylabel("Successful requests per second")
    ax.set_xticks([1, 5, 10, 20])
    ax.set_ylim(bottom=0)
    ax.legend()
    ax.grid(axis="y", alpha=0.3)

    fig.tight_layout()

    fig.savefig(
        FIGURES_DIR / "concurrency_throughput.png",
        dpi=300,
        bbox_inches="tight"
    )

    plt.close(fig)


# compare the median and p95 response times
# to see how increasing the number of clients affects latency
def plot_latency(summary):

    fig, ax = plt.subplots(figsize=(7, 4.5))

    metrics = {
        "client_median_ms": "Median client latency",
        "client_p95_ms": "p95 client latency"
    }

    for metric, label in metrics.items():

        selected = summary[
            summary["metric"] == metric
        ].sort_values("clients")

        ax.errorbar(
            selected["clients"],
            selected["mean"],
            yerr=selected["ci_margin"],
            marker="o",
            markersize=7,
            linewidth=2,
            capsize=5,
            label=label
        )

    ax.set_xlabel("Concurrent clients")
    ax.set_ylabel("Mean run-level latency (ms)")
    ax.set_xticks([1, 5, 10, 20])
    ax.set_ylim(bottom=0)
    ax.legend()
    ax.grid(axis="y", alpha=0.3)

    fig.tight_layout()

    fig.savefig(
        FIGURES_DIR / "concurrency_client_latency.png",
        dpi=300,
        bbox_inches="tight"
    )

    plt.close(fig)


# compare client response time with lambda execution time
# to see if either one increases as we add more clients
def plot_client_vs_lambda(summary):

    fig, ax = plt.subplots(figsize=(7, 4.5))

    metrics = {
        "client_median_ms": "Client response time",
        "lambda_median_ms": "Lambda execution duration"
    }

    for metric, label in metrics.items():

        selected = summary[
            summary["metric"] == metric
        ].sort_values("clients")

        ax.errorbar(
            selected["clients"],
            selected["mean"],
            yerr=selected["ci_margin"],
            marker="o",
            markersize=7,
            linewidth=2,
            capsize=5,
            label=label
        )

    ax.set_xlabel("Concurrent clients")
    ax.set_ylabel("Mean run-level median latency (ms)")
    ax.set_xticks([1, 5, 10, 20])
    ax.set_ylim(bottom=0)
    ax.legend()
    ax.grid(axis="y", alpha=0.3)

    fig.tight_layout()

    fig.savefig(
        FIGURES_DIR / "concurrency_client_vs_lambda.png",
        dpi=300,
        bbox_inches="tight"
    )

    plt.close(fig)


def print_results(run_results, summary, scaling):

    print("\n========== CONCURRENCY RUN STATISTICS ==========\n")

    print(
        run_results.drop(columns="run_id")
        .round(3)
        .to_string(index=False)
    )

    print("\n========== CONCURRENCY SUMMARY ==========\n")

    print(
        summary.round(3).to_string(index=False)
    )

    print("\n========== SCALING ANALYSIS ==========\n")

    print(
        scaling.round(3).to_string(index=False)
    )

    print("\n========== REQUEST SUMMARY ==========\n")

    columns = [
        "measurement_requests",
        "successful_measurement_requests",
        "successful_completions_in_window",
        "failed_requests",
        "http_429_responses",
        "measurement_cold_starts"
    ]

    # get the total request counts across all 5 runs for each client level
    # to check for failures, throttling and cold starts
    print(
        run_results.groupby("clients")[columns]
        .sum()
        .to_string()
    )

    print("\n========== OVERALL TOTALS ==========\n")

    for column in columns:

        print(
            f"{column}: {run_results[column].sum()}"
        )

    print("\nConcurrency analysis completed successfully.")
    print(f"Results saved to: {RESULTS_DIR}")
    print(f"Figures saved to: {FIGURES_DIR}")


if __name__ == "__main__":

    run_results, summary = analyze_concurrency()

    scaling = calculate_scaling(summary)

    plot_throughput(scaling)

    plot_latency(summary)

    plot_client_vs_lambda(summary)

    print_results(
        run_results,
        summary,
        scaling
    )