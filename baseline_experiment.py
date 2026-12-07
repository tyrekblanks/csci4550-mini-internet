import json
import subprocess
import sys
import time
import csv
import re
import statistics
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
RESULTS_DIR = BASE_DIR / "results" / "baseline"
BASE_CONFIG = BASE_DIR / "config_static_test.json"

ROUTERS = ["RouterA", "RouterB", "RouterC", "RouterD"]

LOSS_SETTINGS = [0.0, 0.05]
DELAY_SETTINGS = [0, 100]
SEEDS = [42, 43, 44]

PROBE_COUNT = 20
PROBE_INTERVAL = 0.5
RESPONSE_TIMEOUT = 1.0

RESULTS_DIR.mkdir(parents=True, exist_ok=True)

def create_config(loss, delay, seed, run_dir, run_id):
    with open(BASE_CONFIG, "r") as file:
        config = json.load(file)

    config["run_id"] = run_id
    config["adaptive_routing"] = False
    config["probe_interval"] = PROBE_INTERVAL
    config["response_timeout"] = RESPONSE_TIMEOUT
    config["failed_links"] = []

    config["network_conditions"] = {
        "seed": seed,
        "links": [
            {
                "from": "RouterA",
                "to": "RouterB",
                "loss_probability": loss,
                "delay_ms": delay
            }
        ]
    }

    config_path = run_dir / "config.json"

    with open(config_path, "w") as file:
        json.dump(config, file, indent=4)

    return config_path


def run_experiment(loss, delay, seed):
    run_id = f"loss_{int(loss * 100)}_delay_{delay}_seed_{seed}"

    run_dir = RESULTS_DIR / run_id
    run_dir.mkdir(parents=True, exist_ok=True)

    config_path = create_config(
        loss, delay, seed, run_dir, run_id
    )

    with open(run_dir / "link_failures.json", "w") as file:
        json.dump({"failed_links": []}, file)

    processes = []
    log_files = []

    print(f"\nRunning: {run_id}")

    try:
        for router in ROUTERS:
            log_file = open(run_dir / f"{router}.log", "w")
            log_files.append(log_file)

            process = subprocess.Popen(
                [
                    sys.executable,
                    "-u",
                    str(BASE_DIR / "router.py"),
                    router,
                    str(config_path)
                ],
                stdout=log_file,
                stderr=subprocess.STDOUT,
                cwd=run_dir
            )

            processes.append(process)

        listener_log = open(run_dir / "Host2.log", "w")
        log_files.append(listener_log)

        listener = subprocess.Popen(
            [
                sys.executable,
                "-u",
                str(BASE_DIR / "host.py"),
                "Host2",
                "listen",
                "1",
                str(config_path)
            ],
            stdout=listener_log,
            stderr=subprocess.STDOUT,
            cwd=run_dir
        )

        processes.append(listener)

        time.sleep(1)

        if any(process.poll() is not None for process in processes):
            raise RuntimeError(
                f"Network startup failed. Check logs in {run_dir}"
            )

        sender = subprocess.run(
            [
                sys.executable,
                "-u",
                str(BASE_DIR / "host.py"),
                "Host1",
                "send",
                str(PROBE_COUNT),
                str(config_path)
            ],
            capture_output=True,
            text=True,
            cwd=run_dir,
            timeout=60,
            check=True
        )

        output = sender.stdout

        with open(run_dir / "Host1.log", "w") as file:
            file.write(output)

        rtt_values = [
            float(value)
            for value in re.findall(
                r"rtt_ms=([0-9.]+)", output
            )
        ]

        successful = len(rtt_values)
        timeouts = output.count("event=timeout")

        if successful + timeouts != PROBE_COUNT:
            raise RuntimeError(
                f"Incomplete probe results in {run_id}"
            )

        average_rtt = (
            statistics.mean(rtt_values)
            if rtt_values else None
        )

        result = {
            "run_id": run_id,
            "loss_percent": loss * 100,
            "delay_ms": delay,
            "seed": seed,
            "total_probes": PROBE_COUNT,
            "successful_probes": successful,
            "timeouts": timeouts,
            "success_rate": successful / PROBE_COUNT * 100,
            "average_rtt_ms": average_rtt,
            "minimum_rtt_ms": min(rtt_values) if rtt_values else None,
            "maximum_rtt_ms": max(rtt_values) if rtt_values else None
        }

        print(f"Successful probes: {successful}/{PROBE_COUNT}")
        print(f"Timeouts: {timeouts}")
        print(f"Average RTT: {average_rtt} ms")

        return result

    finally:
        for process in processes:
            if process.poll() is None:
                process.terminate()

        for process in processes:
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()

        for log_file in log_files:
            log_file.close()

def main():
    results = []

    for loss in LOSS_SETTINGS:
        for delay in DELAY_SETTINGS:
            for seed in SEEDS:
                result = run_experiment(loss, delay, seed)
                results.append(result)

                csv_path = RESULTS_DIR / "baseline_results.csv"

                with open(csv_path, "w", newline="") as file:
                    writer = csv.DictWriter(
                        file,
                        fieldnames=results[0].keys()
                    )

                    writer.writeheader()
                    writer.writerows(results)

    print("\n--- All Baseline Experiments Completed ---")
    print(f"Total runs: {len(results)}")
    print(f"Results saved to: {csv_path}")


if __name__ == "__main__":
    main()