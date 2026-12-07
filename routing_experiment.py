import json
import subprocess
import sys
import time
import csv
import re
import os
import statistics
from datetime import datetime
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
RESULTS_DIR = BASE_DIR / "results" / "routing"
BASE_CONFIG = BASE_DIR / "config_static_test.json"

ROUTERS = ["RouterA", "RouterB", "RouterC", "RouterD"]

ROUTING_MODES = [False, True]
SEEDS = [42, 43, 44]

PROBE_COUNT = 20
PROBE_INTERVAL = 0.5
RESPONSE_TIMEOUT = 1.0
FAILURE_TIME = 3.0

RESULTS_DIR.mkdir(parents=True, exist_ok=True)

def create_config(adaptive, seed, run_dir, run_id):
    with open(BASE_CONFIG, "r") as file:
        config = json.load(file)

    config["run_id"] = run_id
    config["adaptive_routing"] = adaptive
    config["probe_interval"] = PROBE_INTERVAL
    config["response_timeout"] = RESPONSE_TIMEOUT
    config["failed_links"] = []

    config["network_conditions"] = {
        "seed": seed,
        "links": []
    }

    config_path = run_dir / "config.json"

    with open(config_path, "w") as file:
        json.dump(config, file, indent=4)

    return config_path


def update_failed_links(run_dir, failed_links):
    temporary_file = run_dir / "link_failures.tmp"
    failure_file = run_dir / "link_failures.json"

    with open(temporary_file, "w") as file:
        json.dump({"failed_links": failed_links}, file)

    os.replace(temporary_file, failure_file)


def run_experiment(adaptive, seed):
    mode = "adaptive" if adaptive else "static"
    run_id = f"{mode}_seed_{seed}"

    run_dir = RESULTS_DIR / run_id
    run_dir.mkdir(parents=True, exist_ok=True)

    config_path = create_config(
        adaptive, seed, run_dir, run_id
    )

    update_failed_links(run_dir, [])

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

        sender_log = open(run_dir / "Host1.log", "w")
        log_files.append(sender_log)

        sender = subprocess.Popen(
            [
                sys.executable,
                "-u",
                str(BASE_DIR / "host.py"),
                "Host1",
                "send",
                str(PROBE_COUNT),
                str(config_path)
            ],
            stdout=sender_log,
            stderr=subprocess.STDOUT,
            cwd=run_dir
        )

        processes.append(sender)

        time.sleep(FAILURE_TIME)

        if sender.poll() is not None:
            raise RuntimeError("Sender stopped before failure injection")

        update_failed_links(
            run_dir,
            [{"from": "RouterA", "to": "RouterB"}]
        )

        failure_timestamp = datetime.now()

        with open(run_dir / "failure_event.json", "w") as file:
            json.dump(
                {
                    "failed_link": "RouterA-RouterB",
                    "failure_timestamp": failure_timestamp.isoformat()
                },
                file,
                indent=4
            )

        print("Injected failure: RouterA-RouterB")

        sender.wait(timeout=60)

        if sender.returncode != 0:
            raise RuntimeError("Sender exited unexpectedly")

        sender_log.flush()

        output = (run_dir / "Host1.log").read_text()
        router_a_output = (run_dir / "RouterA.log").read_text()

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

        alternate_ids = set()

        for line in router_a_output.splitlines():
            if (
                "event=forward" in line
                and "next_hop=RouterC" in line
                and "msg_type=1" in line
            ):
                match = re.search(r"msg_id=(\d+)", line)

                if match:
                    alternate_ids.add(int(match.group(1)))

        recovery_time = None

        for line in output.splitlines():
            if "event=success" not in line:
                continue

            timestamp_match = re.search(
                r"timestamp=([^ |]+)", line
            )
            id_match = re.search(r"msg_id=(\d+)", line)

            if timestamp_match and id_match:
                response_time = datetime.fromisoformat(
                    timestamp_match.group(1)
                )

                message_id = int(id_match.group(1))

                if (
                    response_time >= failure_timestamp
                    and message_id in alternate_ids
                ):
                    recovery_time = (
                        response_time - failure_timestamp
                    ).total_seconds() * 1000

                    break

        result = {
            "run_id": run_id,
            "routing_mode": mode,
            "seed": seed,
            "total_probes": PROBE_COUNT,
            "successful_probes": successful,
            "timeouts": timeouts,
            "success_rate": successful / PROBE_COUNT * 100,
            "average_rtt_ms": (
                statistics.mean(rtt_values)
                if rtt_values else None
            ),
            "recovery_time_ms": recovery_time
        }

        print(f"Successful probes: {successful}/{PROBE_COUNT}")
        print(f"Timeouts: {timeouts}")

        if recovery_time is not None:
            print(f"Recovery time: {recovery_time:.3f} ms")
        else:
            print("Recovery time: N/A (no alternate-path response)")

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

    for adaptive in ROUTING_MODES:
        for seed in SEEDS:
            result = run_experiment(adaptive, seed)
            results.append(result)

            csv_path = RESULTS_DIR / "routing_results.csv"

            with open(csv_path, "w", newline="") as file:
                writer = csv.DictWriter(
                    file,
                    fieldnames=results[0].keys()
                )

                writer.writeheader()
                writer.writerows(results)

    print("\n--- All Routing Experiments Completed ---")
    print(f"Total runs: {len(results)}")
    print(f"Results saved to: {csv_path}")


if __name__ == "__main__":
    main()