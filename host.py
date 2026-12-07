import json
import sys
import socket
import time
from datetime import datetime
from packet import create_packet, parse_packet, REQUEST, RESPONSE

if len(sys.argv) > 4:
    config_file = sys.argv[4]
else:
    config_file = "config.json"

with open(config_file, "r") as file:
    config = json.load(file)

if len(sys.argv) < 2:
    print("Usage: python3 host.py <device_name> <send|listen> [probe_count] [config_file]")
    sys.exit()

device_name = sys.argv[1]
mode = sys.argv[2] if len(sys.argv) > 2 else "listen"
probe_count = int(sys.argv[3]) if len(sys.argv) > 3 else 1
devices = config["devices"]
run_id = config.get("run_id", "default-run")
probe_interval = config.get("probe_interval", 0.5)
response_timeout = config.get("response_timeout", 5.0)

if device_name not in devices:
    print(f"Error: device '{device_name}' not found in config")
    sys.exit()

device = devices[device_name]

if device["type"] != "host":
    print("Error: selected device is not a host")
    sys.exit()

virtual_address = device["virtual_address"]
udp_port = device["UDP_port"]

if device_name == "Host1":
    peer_address = 2
    peer_name = "Host2"
else:
    peer_address = 1
    peer_name = "Host1"

def log_event(event, packet=None, details=None):
    timestamp = datetime.now().isoformat(timespec="milliseconds")

    parts = [
        f"run_id={run_id}",
        f"device={device_name}",
        f"timestamp={timestamp}",
        f"event={event}",
    ]

    if packet is not None:
        parts.extend([
            f"msg_id={packet['msg_id']}",
            f"msg_type={packet['msg_type']}",
            f"src={packet['src']}",
            f"dst={packet['dst']}",
            f"hop_limit={packet['hop_limit']}",
        ])

    if details is not None:
        parts.append(f"details={details}")

    print(" | ".join(parts))

neighbors = device["neighbors"]
neighbor_name = neighbors[0]
neighbor = devices[neighbor_name]

neighbor_port = neighbor["UDP_port"]
neighbor_host = neighbor.get("UDP_host", "127.0.0.1")

sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
sock.bind(("127.0.0.1", udp_port))
sock.settimeout(response_timeout)

if mode == "send":
    # The selected host sends requests to its peer.
    message = b"hello router"
    successful_probes = 0
    timeout_count = 0
    rtt_values = []

    for msg_id in range(1, probe_count + 1):
        packet_data = create_packet(
            src=virtual_address,
            dst=peer_address,
            hop_limit=16,
            msg_type=REQUEST,
            msg_id=msg_id,
            payload=message
        )

        start_time = time.monotonic()
        sock.sendto(packet_data, (neighbor_host, neighbor_port))

        log_event(
            "send",
            {
                "msg_id": msg_id,
                "msg_type": REQUEST,
                "src": virtual_address,
                "dst": peer_address,
                "hop_limit": 16,
            },
            details=f"sent request to {neighbor_name}"
        )

        deadline = start_time + response_timeout
        matched_response = False

        while time.monotonic() < deadline:
            try:
                remaining_time = deadline - time.monotonic()

                if remaining_time <= 0:
                    break

                sock.settimeout(remaining_time)
                data, address = sock.recvfrom(65535)
                receive_time = time.monotonic()
                packet = parse_packet(data)

                log_event(
                    "receive",
                    packet,
                    details=f"received from UDP endpoint {address}"
                )

                if (
                    packet["dst"] == virtual_address
                    and packet["src"] == peer_address
                    and packet["msg_type"] == RESPONSE
                    and packet["msg_id"] == msg_id
                    and packet["payload"] == message
                ):
                    rtt = (receive_time - start_time) * 1000

                    successful_probes += 1
                    rtt_values.append(rtt)
                    matched_response = True

                    log_event(
                        "success",
                        packet,
                        details=f"rtt_ms={rtt:.3f}"
                    )

                    break

            except socket.timeout:
                break

            except ValueError as error:
                log_event("drop", details=f"malformed packet: {error}")

        if not matched_response:
            timeout_count += 1

            log_event(
                "timeout",
                details=f"probe {msg_id} did not receive a matching reply within {response_timeout} seconds"
            )

        if msg_id < probe_count:
            time.sleep(max(0, probe_interval - (time.monotonic() - start_time)))

    success_rate = (successful_probes / probe_count) * 100 if probe_count > 0 else 0
    average_rtt = sum(rtt_values) / len(rtt_values) if rtt_values else None

    print("\n--- Experiment Summary ---")
    print(f"Run ID: {run_id}")
    print(f"Total probes: {probe_count}")
    print(f"Successful probes: {successful_probes}")
    print(f"Timeouts: {timeout_count}")
    print(f"Success rate: {success_rate:.2f}%")

    if rtt_values:
        print(f"Average RTT: {average_rtt:.3f} ms")
        print(f"Minimum RTT: {min(rtt_values):.3f} ms")
        print(f"Maximum RTT: {max(rtt_values):.3f} ms")
    else:
        print("RTT: N/A (no successful probes)")

elif mode == "listen":
    # The selected host waits for a request from its peer.
    print(f"{device_name}: waiting for a request")

    while True:
        try:
            data, address = sock.recvfrom(1200)
            packet = parse_packet(data)

            log_event(
                "receive",
                packet,
                details=f"received from UDP endpoint {address}"
            )

            if packet["dst"] != virtual_address:
                print(f"{device_name}: packet is not addressed to me")
                continue

            if packet["msg_type"] != REQUEST:
                print(f"{device_name}: ignoring a non-request packet")
                continue

            print(
                f"{device_name} received:",
                packet["payload"].decode("utf-8")
            )

            response_data = create_packet(
                src=virtual_address,
                dst=packet["src"],
                hop_limit=16,
                msg_type=RESPONSE,
                msg_id=packet["msg_id"],
                payload=packet["payload"]
            )

            sock.sendto(
                response_data,
                ("127.0.0.1", neighbor_port)
            )

            log_event(
                "send",
                {
                    "msg_id": packet["msg_id"],
                    "msg_type": RESPONSE,
                    "src": virtual_address,
                    "dst": packet["src"],
                    "hop_limit": 16,
                },
                details=f"sent response to {neighbor_name}"
            )

        except socket.timeout:
            print(f"{device_name}: still waiting for a request")

        except ValueError as error:
            print(f"{device_name}: discarded malformed packet: {error}")