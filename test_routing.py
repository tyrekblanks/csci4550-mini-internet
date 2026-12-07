import json
from routing import build_graph, dijkstra, build_routing_table

with open("config_static_test.json", "r") as file:
    config = json.load(file)

topology = config["topology"]


def verify_route(label, expected_cost, expected_next_hop):
    graph = build_graph(topology)
    distances, previous = dijkstra(graph, "RouterA")
    table = build_routing_table(graph, "RouterA")

    actual_cost = distances["RouterD"]
    actual_next_hop = table["RouterD"]

    print(f"\n--- {label} ---")
    print(f"Expected cost: {expected_cost}")
    print(f"Actual cost: {actual_cost}")
    print(f"Expected next hop: {expected_next_hop}")
    print(f"Actual next hop: {actual_next_hop}")

    assert actual_cost == expected_cost
    assert actual_next_hop == expected_next_hop

    print("Result: PASS")


# Configuration 1: equal-cost paths
verify_route("Equal-cost paths", 2, "RouterB")


# Configuration 2: increase the cost of A-B
for link in topology["links"]:
    if link["node1"] == "RouterA" and link["node2"] == "RouterB":
        link["cost"] = 5

verify_route("Lower-cost alternate path", 2, "RouterC")


print("\nAll routing verification tests passed.")