
# SENG 533 - Performance Evaluation of AWS Lambda

This project evaluates the effect of memory allocation and concurrent clients on AWS Lambda performance using a CPU-bound workload that counts prime numbers below 500,000.

## Experiments

- Memory allocation: 256, 512, and 1024 MB with 100 successful warm requests per run.
- Concurrent clients: 1, 5, 10, and 20 clients at 1024 MB with a 60-second measurement period.
- Five repetitions per configuration.

## Repository Structure

- `lambda/` - AWS Lambda function
- `scripts/` - Load generator
- `data/` - Experimental measurements and CloudWatch logs
- `analysis/` - Data analysis scripts
- `results/` - Calculated statistics
- `figures/` - Performance graphs
- `report/` - System specifications and experiment logs

## Installation

```bash
python -m pip install -r requirements.txt
```

## Running the Experiments

Deploy `lambda/lambda_function.py` using Python 3.12 on AWS Lambda and configure a Function URL.

Set the `LAMBDA_URL` environment variable to your function URL.

The load generator options can be viewed using:

```bash
python scripts/load_generator.py --help
```

The experimental settings and commands are documented in the `report/` folder. Lambda memory must be configured in AWS before running each memory experiment.

## Running the Analysis

```bash
python analysis/memory_analysis.py
python analysis/concurrency_analysis.py
python analysis/cold_start_analysis.py
python analysis/resource_analysis.py
```

The analysis scripts use the existing experimental data and save their outputs in `results/` and `figures/`. No AWS connection is required to run the analysis.
