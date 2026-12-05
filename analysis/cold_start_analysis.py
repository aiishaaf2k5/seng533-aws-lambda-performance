import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from common import (
    load_runs,
    RESULTS_DIR,
    FIGURES_DIR
)


def collect_requests():

    frames = []

    # collect requests from both experiments since we are
    # looking at cold starts across all the formal runs
    for experiment in ["memory", "concurrency"]:

        runs = load_runs(experiment)

        for run in runs:

            requests = run["requests"].copy()

            # only use successful requests for the latency comparison
            requests = requests[
                requests["success"]
            ].copy()

            requests["experiment"] = experiment

            # the first request in a new lambda environment is a cold start
            # this was also checked against the cloudwatch data in common.py
            requests["start_type"] = np.where(
                requests["first_in_environment"],
                "cold",
                "warm"
            )

            frames.append(requests)

    return pd.concat(
        frames,
        ignore_index=True
    )


def summarize_cold_starts(requests):

    rows = []

    # group the requests by experiment, memory and number of clients
    # so we can compare cold and warm requests under the same settings
    groups = requests.groupby([
        "experiment",
        "memory_mb",
        "concurrency"
    ])

    for configuration, group in groups:

        experiment, memory, clients = configuration

        # include cold starts from both the warmup and measurement periods
        # since most of our cold starts happened during warmup
        cold = group[
            group["first_in_environment"]
        ]

        # use warm requests from the measurement period for comparison
        warm = group[
            ~group["first_in_environment"]
            & (group["phase"] == "measurement")
        ]

        # calculate the median using all the requests in each group
        # this is different from taking the mean of the individual run medians
        cold_median = cold["latency_ms"].median()
        warm_median = warm["latency_ms"].median()

        rows.append({
            "experiment": experiment,
            "memory_mb": memory,
            "clients": clients,

            "total_successful_requests": len(group),

            "cold_requests": len(cold),

            # count cold starts in each phase separately to see
            # how many still happened after the warmup period
            "cold_warmup_requests":
                (cold["phase"] == "warmup").sum(),

            "cold_measurement_requests":
                (cold["phase"] == "measurement").sum(),

            "warm_measurement_requests": len(warm),

            "cold_median_client_ms": cold_median,

            "warm_median_client_ms": warm_median,

            # compare the median response times of cold and warm requests
            # this difference can also include connection and network overhead
            "observed_latency_difference_ms":
                cold_median - warm_median,

            "cold_median_lambda_ms":
                cold["lambda_duration_ms"].median(),

            "warm_median_lambda_ms":
                warm["lambda_duration_ms"].median(),

            # use the initialization time from cloudwatch to see
            # how long lambda took to initialize a new environment
            "median_init_duration_ms":
                cold["init_duration_ms"].median(),

            "min_init_duration_ms":
                cold["init_duration_ms"].min(),

            "max_init_duration_ms":
                cold["init_duration_ms"].max()
        })

    summary = pd.DataFrame(rows)

    summary.to_csv(
        RESULTS_DIR / "cold_start_summary.csv",
        index=False
    )

    return summary


def save_cold_requests(requests):

    # keep a separate record of all the cold starts
    # so we can look at individual requests if needed
    cold = requests[
        requests["first_in_environment"]
    ].copy()

    columns = [
        "experiment",
        "run_id",
        "memory_mb",
        "concurrency",
        "phase",
        "request_id",
        "environment_id",
        "latency_ms",
        "lambda_duration_ms",
        "init_duration_ms",
        "additional_overhead_ms"
    ]

    cold[columns].to_csv(
        RESULTS_DIR / "cold_start_requests.csv",
        index=False
    )

    return cold


# compare cold and warm response times at each memory setting
def plot_memory_cold_vs_warm(summary):

    memory = summary[
        summary["experiment"] == "memory"
    ].sort_values("memory_mb")

    positions = np.arange(len(memory))
    width = 0.35

    fig, ax = plt.subplots(figsize=(7, 4.5))

    # place the cold and warm bars next to each other
    # to make the difference easier to see
    ax.bar(
        positions - width / 2,
        memory["warm_median_client_ms"],
        width,
        label="Warm measurement requests"
    )

    ax.bar(
        positions + width / 2,
        memory["cold_median_client_ms"],
        width,
        label="Cold requests"
    )

    ax.set_xticks(
        positions,
        memory["memory_mb"].astype(str)
    )

    ax.set_xlabel("Allocated memory (MB)")
    ax.set_ylabel("Pooled median client latency (ms)")
    ax.legend()
    ax.grid(axis="y", alpha=0.3)

    fig.tight_layout()

    fig.savefig(
        FIGURES_DIR / "memory_cold_vs_warm.png",
        dpi=300,
        bbox_inches="tight"
    )

    plt.close(fig)


def plot_init_duration(cold):

    memory = cold[
        cold["experiment"] == "memory"
    ]

    settings = [256, 512, 1024]

    # get the initialization times separately for each memory setting
    # and remove any missing initialization values
    values = [
        memory.loc[
            memory["memory_mb"] == setting,
            "init_duration_ms"
        ].dropna().to_numpy()
        for setting in settings
    ]

    fig, ax = plt.subplots(figsize=(7, 4.5))

    # use a boxplot to compare the median and spread
    # of the initialization times at each memory setting
    # we only have 5 cold starts per memory setting
    ax.boxplot(
        values,
        tick_labels=[str(s) for s in settings]
    )

    ax.set_xlabel("Allocated memory (MB)")
    ax.set_ylabel("CloudWatch initialization duration (ms)")
    ax.grid(axis="y", alpha=0.3)

    fig.tight_layout()

    fig.savefig(
        FIGURES_DIR / "memory_init_duration.png",
        dpi=300,
        bbox_inches="tight"
    )

    plt.close(fig)


if __name__ == "__main__":

    requests = collect_requests()

    summary = summarize_cold_starts(requests)

    cold = save_cold_requests(requests)

    plot_memory_cold_vs_warm(summary)

    plot_init_duration(cold)

    print("\n========== COLD START SUMMARY ==========\n")

    print(
        summary.round(3).to_string(index=False)
    )

    print("\n========== COLD START COUNTS ==========\n")

    # check how many cold starts happened during warmup
    # and how many happened during actual measurement
    print(
        cold.groupby(
            ["experiment", "phase"]
        ).size().to_string()
    )

    print(f"\nTotal cold starts: {len(cold)}")

    print("\n========== INITIALIZATION DURATION ==========\n")

    # get the overall statistics for the initialization times
    # including the mean, standard deviation and quartiles
    print(
        cold["init_duration_ms"]
        .describe()
        .round(3)
        .to_string()
    )

    print("\nCold-start analysis completed successfully.")
    print(f"Results saved to: {RESULTS_DIR}")
    print(f"Figures saved to: {FIGURES_DIR}")