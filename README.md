# SENG 533 - Performance Evaluation of AWS Lambda

## Project Overview

This project evaluates the performance of AWS Lambda using a fixed
CPU-bound workload that counts prime numbers below 500,000.

The evaluation investigates how memory allocation and concurrent
clients affect Lambda execution duration, end-to-end response time,
throughput, and request failure rates. Cold starts are recorded
when they occur during testing.

## System Configuration

- AWS Region: us-east-2 (Ohio)
- Lambda runtime: Python 3.12
- Architecture: x86_64
- Invocation method: HTTPS Lambda Function URL
- Function timeout: 30 seconds
- Workload: Trial-division prime counting
- Expected prime count: 41,538
- Workload version: trial-division-v1

## Project Structure

    seng533/
    ├── scripts/
    │   └── load_generator.py
    ├── data/
    │   ├── pilot/
    │   ├── memory/
    │   ├── concurrency/
    │   └── cloudwatch/
    ├── analysis/
    ├── figures/
    ├── report/
    ├── requirements.txt
    └── README.md

## Installation

Python 3.13 was used to develop and test the load generator.

Install the required dependencies:

    python -m pip install -r requirements.txt

## Lambda Function URL

Set the Lambda Function URL as an environment variable before
running the load generator.

Windows PowerShell:

    $env:LAMBDA_URL = ""

## Load Generator

The load generator supports two testing modes:

- Sequential mode: One client sends requests individually.
- Concurrent mode: Multiple clients send requests simultaneously.

Each client uses a persistent HTTP session. Responses are validated
against the expected prime count, prime limit, workload version,
request ID, and environment ID.

Failed requests are recorded without automatic retries.

## Pilot Testing

Example sequential pilot:

    python scripts/load_generator.py --experiment pilot --mode sequential --memory 1024 --clients 1 --requests 10 --warmup-requests 1 --max-attempts 25 --run 1 --output data/pilot

Example concurrent pilot:

    python scripts/load_generator.py --experiment pilot --mode concurrent --memory 1024 --clients 5 --duration 15 --warmup-seconds 5 --max-attempts 150 --run 2 --output data/pilot

Pilot measurements are kept separate from formal experimental data.

## Experiment 1 - Memory Allocation

The memory allocation experiment evaluates the effect of different
Lambda memory configurations on execution duration and client-side
response time.

Experimental settings:

- Memory configurations: 256 MB, 512 MB, and 1024 MB
- Number of clients: 1
- Target: 100 successful warm requests per run
- Repetitions: 5 per memory configuration
- Total target warm measurements: 1,500

Example command for a 256 MB experiment:

    python scripts/load_generator.py --experiment memory --mode sequential --memory 256 --clients 1 --requests 100 --warmup-requests 1 --max-attempts 150 --run 1 --output data/memory

The Lambda memory configuration must be changed manually in the
AWS Console before running the corresponding experiment.

The --memory argument records the configuration label. It does
not modify the actual Lambda configuration.

Warm invocations must be verified using CloudWatch execution logs.

## Experiment 2 - Concurrent Clients

The concurrency experiment evaluates how increasing the number
of concurrent clients affects throughput, response time, and
request failure rates.

Planned experimental settings:

- Lambda memory: 1024 MB
- Concurrent clients: 1, 5, 10, and 20
- Warm-up period: 10 seconds
- Measurement period: 60 seconds
- Repetitions: 5 per configuration

Example command for five concurrent clients:

    python scripts/load_generator.py --experiment concurrency --mode concurrent --memory 1024 --clients 5 --duration 60 --warmup-seconds 10 --max-attempts 1000 --run 1 --output data/concurrency

The AWS account currently has a concurrency quota of 10.
The quota must be reviewed before conducting the 20-client
experiment. Any changes to the experimental design must be
documented.

## Output Files

Each run generates three files.

### Request CSV

Contains individual request measurements, including:

- Experiment configuration
- Client ID and request number
- Request start and completion timestamps
- Client-side response time
- HTTP status code
- Response validation result
- Lambda request ID
- Execution environment ID
- Cold-start indicator
- Error information

### Resource CSV

Contains local computer resource measurements sampled
approximately once per second:

- Overall CPU utilization
- Maximum individual CPU core utilization
- Memory utilization
- Network bytes sent and received
- Network transfer rates

These measurements help identify potential load-generator
bottlenecks. They represent system-wide resource usage.

### Metadata JSON

Contains experiment parameters, measurement timestamps,
measurement duration, request counts, request limits,
and run completion status.

## CloudWatch Measurements

AWS CloudWatch Logs Insights is used to retrieve server-side
Lambda execution measurements.

Log group:

    /aws/lambda/seng533-prime-benchmark

Query:

    fields @timestamp, @requestId, @duration, @billedDuration, @memorySize, @maxMemoryUsed, @initDuration
    | filter @type = "REPORT"
    | sort @timestamp asc
    | limit 10000

Export the relevant query results as CSV and save them in
data/cloudwatch/.

Client-side measurements and CloudWatch records are matched
using the unique Lambda request ID.

## Performance Metrics

The main performance metrics include:

- Median client response time
- 95th percentile client response time
- Median Lambda execution duration
- Successful throughput
- Request failure rate
- Throttled requests
- Observed cold-start initialization duration

Successful throughput for concurrent experiments is calculated
using successful completions within the measurement window
divided by the measurement duration.

Run-level measurements will be used for statistical comparisons
and confidence intervals.

## Experimental Controls

To improve consistency:

- Use the same workload and Lambda runtime.
- Use the same AWS Region.
- Use the same load-generator computer and network where possible.
- Minimize unnecessary background applications.
- Monitor local CPU, memory, and network utilization.
- Avoid overlapping experiments between group members.
- Record all failures and incomplete runs.
- Keep pilot results separate from formal results.

## Cost and Usage Precautions

A monthly AWS budget of $10 USD has been configured.

The load generator includes a configurable maximum request limit
to prevent excessive requests during individual runs.

The AWS budget is not a hard spending limit. 
