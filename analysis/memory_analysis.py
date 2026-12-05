import matplotlib.pyplot as plt
import pandas as pd

from common import (
    load_runs,
    summarize_groups,
    RESULTS_DIR,
    FIGURES_DIR
)


METRICS = [
    "client_median_ms",
    "client_p95_ms",
    "lambda_median_ms",
    "overhead_median_ms",
    "failure_rate_percent"
]


def analyze_memory():

    runs = load_runs("memory")
    rows = []

    for run in runs:

        metadata = run["metadata"]
        requests = run["requests"]

        # only look at requests that started during the measurement period
        measured = requests[
            requests["phase"] == "measurement"
        ]

        # only use successful warm requests for the latency calculations
        # so cold starts dont affect the comparison between memory settings
        warm = measured[
            measured["success"]
            & ~measured["first_in_environment"]
        ]

        # still include failed requests when calculating the failure rate
        failures = (~measured["success"]).sum()

        # calculate the performance metrics separately for each run
        rows.append({
            "run_id": metadata["run_id"],
            "memory_mb": metadata["memory"],
            "run": metadata["run"],

            "measurement_requests": len(measured),
            "successful_warm_requests": len(warm),
            "failed_requests": failures,

            # use the median to reduce the effect of unusually high response times
            "client_median_ms":
                warm["latency_ms"].median(),

            # find the 95th percentile to see how long the slower requests take
            "client_p95_ms":
                warm["latency_ms"].quantile(0.95),

            # execution time of the function itself as recorded by cloudwatch
            "lambda_median_ms":
                warm["lambda_duration_ms"].median(),

            # extra time outside the lambda function execution
            "overhead_median_ms":
                warm["additional_overhead_ms"].median(),

            # percentage of measurement requests that failed
            "failure_rate_percent":
                failures / len(measured) * 100
        })

    run_results = pd.DataFrame(rows)

    run_results = run_results.sort_values(
        ["memory_mb", "run"]
    )

    run_results.to_csv(
        RESULTS_DIR / "memory_run_statistics.csv",
        index=False
    )

    # group the results by memory setting and calculate the mean
    # and 95% confidence interval using the 5 runs for each setting
    # rather than using every individual request as a separate sample
    summary = summarize_groups(
        run_results,
        "memory_mb",
        METRICS
    )

    summary.to_csv(
        RESULTS_DIR / "memory_summary.csv",
        index=False
    )

    return run_results, summary


# used to plot individual metrics against the different memory settings
def plot_metric(summary, metric, label, filename):

    selected = summary[
        summary["metric"] == metric
    ].sort_values("memory_mb")

    fig, ax = plt.subplots(figsize=(7, 4.5))

    # plot the mean of the 5 runs with error bars
    # showing the 95% confidence intervals
    ax.errorbar(
        selected["memory_mb"],
        selected["mean"],
        yerr=selected["ci_margin"],
        marker="o",
        markersize=7,
        linewidth=2,
        capsize=5
    )

    ax.set_xlabel("Allocated memory (MB)")
    ax.set_ylabel(label)
    ax.set_xticks([256, 512, 1024])
    ax.set_ylim(bottom=0)
    ax.grid(axis="y", alpha=0.3)

    fig.tight_layout()

    fig.savefig(
        FIGURES_DIR / filename,
        dpi=300,
        bbox_inches="tight"
    )

    plt.close(fig)


# compare the client response time and lambda execution time
# on the same graph to see how both change as memory increases
def plot_client_vs_lambda(summary):

    fig, ax = plt.subplots(figsize=(7, 4.5))

    metrics = {
        "client_median_ms": "Client response time",
        "lambda_median_ms": "Lambda execution duration"
    }

    for metric, label in metrics.items():

        selected = summary[
            summary["metric"] == metric
        ].sort_values("memory_mb")

        ax.errorbar(
            selected["memory_mb"],
            selected["mean"],
            yerr=selected["ci_margin"],
            marker="o",
            markersize=7,
            linewidth=2,
            capsize=5,
            label=label
        )

    ax.set_xlabel("Allocated memory (MB)")
    ax.set_ylabel("Mean run-level median latency (ms)")
    ax.set_xticks([256, 512, 1024])
    ax.set_ylim(bottom=0)
    ax.legend()
    ax.grid(axis="y", alpha=0.3)

    fig.tight_layout()

    fig.savefig(
        FIGURES_DIR / "memory_client_vs_lambda.png",
        dpi=300,
        bbox_inches="tight"
    )

    plt.close(fig)


def calculate_improvements(summary):

    # arrange the results so we can easily get the mean
    # of each metric for a specific memory setting
    means = summary.pivot(
        index="memory_mb",
        columns="metric",
        values="mean"
    )

    rows = []

    # compare each increase in memory and also compare
    # the lowest memory setting with the highest one
    for baseline, target in [
        (256, 512),
        (512, 1024),
        (256, 1024)
    ]:

        for metric in [
            "client_median_ms",
            "client_p95_ms",
            "lambda_median_ms"
        ]:

            old = means.loc[baseline, metric]
            new = means.loc[target, metric]

            # calculate the percentage decrease in time
            reduction = (old - new) / old * 100

            # calculate how many times faster the new setting is
            speedup = old / new

            rows.append({
                "baseline_memory_mb": baseline,
                "target_memory_mb": target,
                "metric": metric,
                "baseline_ms": old,
                "target_ms": new,
                "reduction_percent": reduction,
                "speedup": speedup
            })

    improvements = pd.DataFrame(rows)

    improvements.to_csv(
        RESULTS_DIR / "memory_improvements.csv",
        index=False
    )

    return improvements


def print_results(run_results, summary, improvements):

    print("\n========== MEMORY RUN STATISTICS ==========\n")

    print(
        run_results.drop(columns="run_id")
        .round(3)
        .to_string(index=False)
    )

    print("\n========== MEMORY SUMMARY ==========\n")

    print(
        summary.round(3).to_string(index=False)
    )

    print("\n========== PERFORMANCE IMPROVEMENTS ==========\n")

    print(
        improvements.round(3).to_string(index=False)
    )

    p95 = summary[
        summary["metric"] == "client_p95_ms"
    ].sort_values("memory_mb")

    # use the lowest mean p95 response time to find
    # the fastest memory setting out of the ones we tested
    fastest = p95["mean"].min()

    # allow up to 10% higher response time than the fastest setting
    threshold = fastest * 1.10

    fastest_memory = p95.loc[
        p95["mean"].idxmin(), "memory_mb"
    ]

    # find all the memory settings that meet the 10% requirement
    qualifying = p95[
        p95["mean"] <= threshold
    ]

    # choose the smallest memory setting that meets this requirement
    # to see if less memory can give us similar performance
    smallest_memory = qualifying["memory_mb"].min()

    print("\n========== MEMORY CONFIGURATION ==========\n")

    print(f"Fastest tested memory: {fastest_memory} MB")

    print(
        f"Smallest tested memory within 10% "
        f"of fastest mean p95: {smallest_memory} MB"
    )

    print(
        f"Total failed measurement requests: "
        f"{run_results['failed_requests'].sum()}"
    )

    print("\nMemory analysis completed successfully.")
    print(f"Results saved to: {RESULTS_DIR}")
    print(f"Figures saved to: {FIGURES_DIR}")


if __name__ == "__main__":

    run_results, summary = analyze_memory()

    improvements = calculate_improvements(summary)

    plot_client_vs_lambda(summary)

    plot_metric(
        summary,
        "client_p95_ms",
        "Mean run-level p95 response time (ms)",
        "memory_p95_latency.png"
    )

    plot_metric(
        summary,
        "overhead_median_ms",
        "Mean run-level median overhead (ms)",
        "memory_overhead.png"
    )

    print_results(
        run_results,
        summary,
        improvements
    )