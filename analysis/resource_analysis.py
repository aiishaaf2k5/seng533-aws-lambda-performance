import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from common import (
    load_runs,
    summarize_groups,
    require,
    RESULTS_DIR,
    FIGURES_DIR
)


METRICS = [
    "cpu_mean_percent",
    "cpu_peak_percent",
    "max_core_mean_percent",
    "max_core_peak_percent",
    "cpu_samples_above_80_percent",
    "core_samples_above_95_percent",
    "ram_mean_percent",
    "ram_peak_percent",
    "network_send_mean_kbps",
    "network_receive_mean_kbps",
    "network_send_peak_kbps",
    "network_receive_peak_kbps"
]


# analyze the resources used by the client machine to check
# if the machine could be limiting the performance of our experiments
def analyze_resources(experiment):

    runs = load_runs(experiment)
    rows = []

    for run in runs:

        metadata = run["metadata"]
        resources = run["resources"].copy()

        resources["timestamp_utc"] = pd.to_datetime(
            resources["timestamp_utc"],
            utc=True
        )

        resources = resources.sort_values(
            "timestamp_utc"
        )

        # check the time between resource samples
        # to see if there were any large gaps in the monitoring
        gaps = (
            resources["timestamp_utc"]
            .diff()
            .dt.total_seconds()
            .dropna()
        )

        start = pd.to_datetime(
            metadata["measurement_start_utc"],
            utc=True
        )

        end = pd.to_datetime(
            metadata["measurement_end_utc"],
            utc=True
        )

        # only use resource samples from the actual measurement period
        # so the warmup period doesnt affect the results
        measured = resources[
            (resources["timestamp_utc"] >= start)
            & (resources["timestamp_utc"] < end)
        ].copy()

        require(
            not measured.empty,
            f"No measurement resource samples: "
            f"{metadata['run_id']}"
        )

        percentage_columns = [
            "cpu_percent",
            "max_core_cpu_percent",
            "memory_percent"
        ]

        # cpu and ram usage should be between 0 and 100 percent
        for column in percentage_columns:

            require(
                measured[column].between(0, 100).all(),
                f"Invalid resource percentage: {column}"
            )

        network_columns = [
            "network_send_bytes_per_sec",
            "network_receive_bytes_per_sec"
        ]

        # check for missing, infinite or negative network values
        for column in network_columns:

            require(
                np.isfinite(measured[column]).all()
                and measured[column].ge(0).all(),
                f"Invalid network measurement: {column}"
            )

        # resource samples are recorded about once every second
        # use the measurement duration to estimate how many samples
        # we should have for each run
        measurement_duration = (
            end - start
        ).total_seconds()

        expected_samples = max(
            1, round(measurement_duration)
        )

        # compare the number of recorded samples with the expected number
        # to find out how much of the measurement period was monitored
        coverage_percent = min(
            100.0,
            len(measured) / expected_samples * 100
        )

        # check how much time passed before the first sample
        # and after the last sample within the measurement period
        start_gap = (
            measured["timestamp_utc"].iloc[0] - start
        ).total_seconds()

        end_gap = (
            end - measured["timestamp_utc"].iloc[-1]
        ).total_seconds()

        # also check for gaps between samples during measurement
        measurement_gaps = (
            measured["timestamp_utc"]
            .diff()
            .dt.total_seconds()
            .dropna()
        )

        max_measurement_gap = (
            measurement_gaps.max()
            if not measurement_gaps.empty
            else float("inf")
        )

        # these limits were chosen during the data review
        # to avoid using runs with incomplete resource monitoring
        # require at least 95% coverage and no gaps longer than 2 seconds
        resource_complete = (
            coverage_percent >= 95
            and start_gap <= 2
            and end_gap <= 2
            and max_measurement_gap <= 2
        )

        # show which runs have incomplete monitoring
        # and how much resource data is missing
        if not resource_complete:

            print(
                f"WARNING: Incomplete resource monitoring: "
                f"{metadata['run_id']} "
                f"({coverage_percent:.1f}% coverage)"
            )

            print(
                f"  Expected samples: {expected_samples}"
            )

            print(
                f"  Recorded samples: {len(measured)}"
            )

            print(
                f"  Start gap: {start_gap:.3f} seconds"
            )

            print(
                f"  End gap: {end_gap:.3f} seconds"
            )

            print(
                f"  Maximum measurement gap: "
                f"{max_measurement_gap:.3f} seconds"
            )

        # convert bytes per second to kilobits per second
        # since there are 8 bits in a byte and 1000 bits in a kilobit
        send_kbps = (
            measured["network_send_bytes_per_sec"]
            * 8 / 1000
        )

        receive_kbps = (
            measured["network_receive_bytes_per_sec"]
            * 8 / 1000
        )

        # calculate the resource statistics separately for each run
        rows.append({
            "experiment": experiment,
            "run_id": metadata["run_id"],
            "memory_mb": metadata["memory"],
            "clients": metadata["clients"],
            "run": metadata["run"],

            "total_resource_samples":
                len(resources),

            "measurement_resource_samples":
                len(measured),

            "expected_resource_samples":
                expected_samples,

            "resource_coverage_percent":
                coverage_percent,

            "resource_start_gap_seconds":
                start_gap,

            "resource_end_gap_seconds":
                end_gap,

            "max_measurement_gap_seconds":
                max_measurement_gap,

            "resource_complete":
                resource_complete,

            "max_sampling_gap_seconds":
                gaps.max(),

            # average and highest overall cpu usage during the run
            "cpu_mean_percent":
                measured["cpu_percent"].mean(),

            "cpu_peak_percent":
                measured["cpu_percent"].max(),

            # overall cpu usage can be low even if one core is very busy
            # so also look at the busiest core in each sample
            "max_core_mean_percent":
                measured["max_core_cpu_percent"].mean(),

            "max_core_peak_percent":
                measured["max_core_cpu_percent"].max(),

            # find the percentage of samples with high overall cpu usage
            # to see if the client machine was often under heavy load
            "cpu_samples_above_80_percent":
                (measured["cpu_percent"] > 80).mean()
                * 100,

            # check how often an individual core was close to full usage
            "core_samples_above_95_percent":
                (measured["max_core_cpu_percent"] > 95)
                .mean() * 100,

            # compare average and peak ram usage
            # to see if the client machine was running low on memory
            "ram_mean_percent":
                measured["memory_percent"].mean(),

            "ram_peak_percent":
                measured["memory_percent"].max(),

            # these values include network traffic from the whole machine
            # not just traffic from our lambda requests
            "network_send_mean_kbps":
                send_kbps.mean(),

            "network_receive_mean_kbps":
                receive_kbps.mean(),

            "network_send_peak_kbps":
                send_kbps.max(),

            "network_receive_peak_kbps":
                receive_kbps.max()
        })

    results = pd.DataFrame(rows)

    # group by memory for the memory experiment
    # and by number of clients for the concurrency experiment
    group_column = (
        "memory_mb"
        if experiment == "memory"
        else "clients"
    )

    results = results.sort_values(
        [group_column, "run"]
    )

    # keep the statistics for every run even if
    # some of the resource monitoring data is incomplete
    results.to_csv(
        RESULTS_DIR
        / f"{experiment}_resource_run_statistics.csv",
        index=False
    )

    # only exclude incomplete runs from the resource summary
    # their response time, throughput and cold start results are still valid
    valid_results = results[
        results["resource_complete"]
    ].copy()

    excluded_results = results[
        ~results["resource_complete"]
    ].copy()

    # keep a separate record of the excluded resource runs
    # so we know which runs were left out and why
    excluded_results.to_csv(
        RESULTS_DIR
        / f"{experiment}_resource_exclusions.csv",
        index=False
    )

    print(
        f"\n========== {experiment.upper()} "
        f"RESOURCE COVERAGE ==========\n"
    )

    print(f"Total runs: {len(results)}")

    print(
        f"Complete resource runs: "
        f"{len(valid_results)}"
    )

    print(
        f"Incomplete resource runs: "
        f"{len(excluded_results)}"
    )

    print("\nValid resource repetitions per configuration:")

    # check how many complete runs are left for each setting
    # after excluding incomplete resource data
    valid_counts = (
        valid_results.groupby(group_column)
        .size()
        .reindex(
            sorted(results[group_column].unique()),
            fill_value=0
        )
    )

    print(valid_counts.to_string())

    # need at least 2 complete runs per setting
    # to calculate the sample standard deviation and confidence interval
    require(
        valid_counts.ge(2).all(),
        f"Insufficient complete resource repetitions "
        f"for {experiment}"
    )

    # calculate the mean and 95% confidence intervals
    # using only the runs with complete resource monitoring
    # use the actual number of valid runs for each setting
    summary = summarize_groups(
        valid_results,
        group_column,
        METRICS
    )

    summary.to_csv(
        RESULTS_DIR
        / f"{experiment}_resource_summary.csv",
        index=False
    )

    return results, summary


def plot_cpu(summary, experiment):

    group_column = (
        "memory_mb"
        if experiment == "memory"
        else "clients"
    )

    x_label = (
        "Allocated memory (MB)"
        if experiment == "memory"
        else "Concurrent clients"
    )

    # compare average cpu usage with peak cpu and individual core usage
    # to check if the client cpu could be a bottleneck
    metrics = {
        "cpu_mean_percent": "Mean overall CPU",
        "cpu_peak_percent": "Peak overall CPU",
        "max_core_peak_percent": "Peak individual core"
    }

    fig, ax = plt.subplots(figsize=(7, 4.5))

    for metric, label in metrics.items():

        selected = summary[
            summary["metric"] == metric
        ].sort_values(group_column)

        # plot the mean of the run-level values
        # the peak lines show the average of the peaks from each run
        ax.plot(
            selected[group_column],
            selected["mean"],
            marker="o",
            linewidth=2,
            label=label
        )

    ax.set_xlabel(x_label)
    ax.set_ylabel("Mean run-level CPU utilization (%)")

    ax.set_xticks(
        sorted(summary[group_column].unique())
    )

    ax.set_ylim(0, 105)
    ax.legend()
    ax.grid(axis="y", alpha=0.3)

    fig.tight_layout()

    fig.savefig(
        FIGURES_DIR / f"{experiment}_client_cpu.png",
        dpi=300,
        bbox_inches="tight"
    )

    plt.close(fig)


# compare average and peak ram usage across the different settings
def plot_ram(summary, experiment):

    group_column = (
        "memory_mb"
        if experiment == "memory"
        else "clients"
    )

    x_label = (
        "Allocated memory (MB)"
        if experiment == "memory"
        else "Concurrent clients"
    )

    fig, ax = plt.subplots(figsize=(7, 4.5))

    metrics = {
        "ram_mean_percent": "Mean RAM utilization",
        "ram_peak_percent": "Peak RAM utilization"
    }

    for metric, label in metrics.items():

        selected = summary[
            summary["metric"] == metric
        ].sort_values(group_column)

        ax.plot(
            selected[group_column],
            selected["mean"],
            marker="o",
            linewidth=2,
            label=label
        )

    ax.set_xlabel(x_label)
    ax.set_ylabel("Mean run-level RAM utilization (%)")

    ax.set_xticks(
        sorted(summary[group_column].unique())
    )

    ax.set_ylim(0, 105)
    ax.legend()
    ax.grid(axis="y", alpha=0.3)

    fig.tight_layout()

    fig.savefig(
        FIGURES_DIR / f"{experiment}_client_ram.png",
        dpi=300,
        bbox_inches="tight"
    )

    plt.close(fig)


# compare how much data the client machine sends and receives
# at each memory setting or client level
def plot_network(summary, experiment):

    group_column = (
        "memory_mb"
        if experiment == "memory"
        else "clients"
    )

    x_label = (
        "Allocated memory (MB)"
        if experiment == "memory"
        else "Concurrent clients"
    )

    fig, ax = plt.subplots(figsize=(7, 4.5))

    metrics = {
        "network_send_mean_kbps": "Mean sending rate",
        "network_receive_mean_kbps": "Mean receiving rate"
    }

    for metric, label in metrics.items():

        selected = summary[
            summary["metric"] == metric
        ].sort_values(group_column)

        # include confidence intervals to show the uncertainty
        # in the mean network traffic across the runs
        ax.errorbar(
            selected[group_column],
            selected["mean"],
            yerr=selected["ci_margin"],
            marker="o",
            markersize=7,
            linewidth=2,
            capsize=5,
            label=label
        )

    ax.set_xlabel(x_label)
    ax.set_ylabel("Network traffic (kbps)")

    ax.set_xticks(
        sorted(summary[group_column].unique())
    )

    ax.legend()
    ax.grid(axis="y", alpha=0.3)

    fig.tight_layout()

    fig.savefig(
        FIGURES_DIR / f"{experiment}_client_network.png",
        dpi=300,
        bbox_inches="tight"
    )

    plt.close(fig)


def print_results(results, summary, experiment):

    group_column = (
        "memory_mb"
        if experiment == "memory"
        else "clients"
    )

    valid_results = results[
        results["resource_complete"]
    ].copy()

    excluded_results = results[
        ~results["resource_complete"]
    ].copy()

    print(
        f"\n========== {experiment.upper()} "
        f"RESOURCE RUN STATISTICS ==========\n"
    )

    print(
        results.drop(columns=["run_id", "experiment"])
        .round(3)
        .to_string(index=False)
    )

    print(
        f"\n========== {experiment.upper()} "
        f"RESOURCE SUMMARY ==========\n"
    )

    # arrange the mean values in a table
    # to make it easier to compare the different settings
    table = summary.pivot(
        index=group_column,
        columns="metric",
        values="mean"
    )

    print(
        table.round(3).to_string()
    )

    print(
        "\n========== RESOURCE PEAKS "
        "(COMPLETE RUNS ONLY) ==========\n"
    )

    columns = [
        "cpu_peak_percent",
        "max_core_peak_percent",
        "ram_peak_percent",
        "network_send_peak_kbps",
        "network_receive_peak_kbps",
        "max_sampling_gap_seconds"
    ]

    # find the highest recorded values across the complete runs
    # this is different from taking the average of the run peaks
    print(
        valid_results.groupby(group_column)[columns]
        .max()
        .round(3)
        .to_string()
    )

    print(
        "\n========== RESOURCE CONFIDENCE "
        "INTERVALS ==========\n"
    )

    print(
        summary.round(3).to_string(index=False)
    )

    print(
        "\n========== EXCLUDED RESOURCE RUNS ==========\n"
    )

    if excluded_results.empty:

        print("No incomplete resource runs.")

    else:

        # show the missing samples and time gaps for each excluded run
        exclusion_columns = [
            "run_id",
            "measurement_resource_samples",
            "expected_resource_samples",
            "resource_coverage_percent",
            "resource_start_gap_seconds",
            "resource_end_gap_seconds",
            "max_measurement_gap_seconds"
        ]

        print(
            excluded_results[exclusion_columns]
            .round(3)
            .to_string(index=False)
        )

    print(
        "\n========== RESOURCE SAMPLE TOTALS ==========\n"
    )

    print(
        f"Total recorded measurement resource samples: "
        f"{results['measurement_resource_samples'].sum()}"
    )

    print(
        f"Measurement resource samples included in analysis: "
        f"{valid_results['measurement_resource_samples'].sum()}"
    )

    print(
        f"Measurement resource samples excluded from analysis: "
        f"{excluded_results['measurement_resource_samples'].sum()}"
    )

    print(f"Total resource runs: {len(results)}")

    print(
        f"Included resource runs: "
        f"{len(valid_results)}"
    )

    print(
        f"Excluded resource runs: "
        f"{len(excluded_results)}"
    )


if __name__ == "__main__":

    for experiment in ["memory", "concurrency"]:

        results, summary = analyze_resources(experiment)

        plot_cpu(summary, experiment)
        plot_ram(summary, experiment)
        plot_network(summary, experiment)

        print_results(
            results,
            summary,
            experiment
        )

    print("\nResource analysis completed successfully.")
    print(f"Results saved to: {RESULTS_DIR}")
    print(f"Figures saved to: {FIGURES_DIR}")