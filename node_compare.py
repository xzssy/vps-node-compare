#!/usr/bin/env python3
"""vps-node-compare: lightweight latency comparison for proxy nodes.

Traffic-light by design: only tiny TCP/UDP probes, no downloads and no
multi-threaded speed tests. It measures reachability / round-trip latency,
not bandwidth.

Python 3.9+, standard library only.
"""

import argparse
import csv
import json
import re
import shutil
import socket
import statistics
import subprocess
import sys
import time
from datetime import datetime, timezone


def _median(values):
    """Median of a list of floats, or None if the list is empty."""
    if not values:
        return None
    return round(float(statistics.median(values)), 1)


def tcp_latency(host, port, timeout=3):
    """Measure TCP connect time in ms (median of 3 attempts).

    Returns a float in ms, or None if all attempts fail / time out.
    """
    samples = []
    for _ in range(3):
        start = time.perf_counter()
        try:
            sock = socket.create_connection((host, port), timeout=timeout)
        except (OSError, socket.timeout):
            continue
        elapsed_ms = (time.perf_counter() - start) * 1000.0
        try:
            sock.close()
        except OSError:
            pass
        samples.append(elapsed_ms)
    return _median(samples)


def udp_latency(host, port, timeout=3):
    """Send a tiny 1-byte UDP packet and wait for any response.

    Returns latency in ms if a response (or an ICMP port-unreachable
    signal, surfaced as ConnectionRefusedError on a connected UDP
    socket) arrives, otherwise None. Never hangs longer than
    ``timeout`` seconds.
    """
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.settimeout(timeout)
    try:
        sock.connect((host, port))
        start = time.perf_counter()
        try:
            sock.send(b"\x00")
            sock.recv(1024)
        except ConnectionRefusedError:
            # ICMP port unreachable: the host answered, the port is closed.
            return round((time.perf_counter() - start) * 1000.0, 1)
        except (socket.timeout, TimeoutError):
            return None
        except OSError:
            return None
        return round((time.perf_counter() - start) * 1000.0, 1)
    finally:
        try:
            sock.close()
        except OSError:
            pass


def ping_latency(host):
    """Average ping latency in ms via system ``ping -c 3``, else None.

    Returns None when ping is not installed, the host is unreachable,
    or the output cannot be parsed.
    """
    if shutil.which("ping") is None:
        return None
    try:
        proc = subprocess.run(
            ["ping", "-c", "3", "-W", "2", host],
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    # Linux/macOS summary line: rtt min/avg/max/mdev = 1.2/2.3/3.4/0.5 ms
    m = re.search(r"(?:rtt|round-trip)[^\n=]*=\s*[\d.]+/([\d.]+)/", proc.stdout)
    if m:
        try:
            return round(float(m.group(1)), 1)
        except ValueError:
            return None
    # Fallback: median of per-reply time=... values.
    times = re.findall(r"time=([\d.]+)\s*ms", proc.stdout)
    if times:
        try:
            return round(float(statistics.median([float(t) for t in times])), 1)
        except ValueError:
            return None
    return None


def _probe(node, timeout=3):
    """Probe one node once. Returns (latency_ms, ping_ms)."""
    protocol = str(node.get("protocol", "tcp")).lower()
    host = node["host"]
    port = int(node["port"])
    if protocol == "udp":
        latency = udp_latency(host, port, timeout=timeout)
    else:
        latency = tcp_latency(host, port, timeout=timeout)
    return latency, ping_latency(host)


def compare(nodes, rounds=1, timeout=3):
    """Compare a list of nodes, returning a list of result dicts.

    Each node is a dict with keys ``name``, ``host``, ``port`` and
    ``protocol`` ("tcp" or "udp"). ``rounds`` repeats the probe and
    takes the median of successful samples. Unreachable nodes get
    ``status="timeout"`` and ``latency_ms=None`` instead of raising.
    """
    results = []
    for node in nodes:
        name = node.get("name", "{}:{}".format(node.get("host"), node.get("port")))
        protocol = str(node.get("protocol", "tcp")).lower()
        samples = []
        ping_samples = []
        for _ in range(max(1, rounds)):
            try:
                latency, ping = _probe(node, timeout=timeout)
            except Exception:
                latency, ping = None, None
            if latency is not None:
                samples.append(latency)
            if ping is not None:
                ping_samples.append(ping)
        latency_ms = _median(samples)
        results.append(
            {
                "name": name,
                "host": node["host"],
                "port": int(node["port"]),
                "protocol": protocol,
                "latency_ms": latency_ms,
                "ping_ms": _median(ping_samples),
                "status": "ok" if latency_ms is not None else "timeout",
                "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            }
        )
    return results


def write_csv(results, path):
    """Write results to CSV. Returns the path written."""
    fields = [
        "name",
        "host",
        "port",
        "protocol",
        "latency_ms",
        "ping_ms",
        "status",
        "timestamp",
    ]
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        for row in results:
            writer.writerow({k: ("" if row.get(k) is None else row.get(k)) for k in fields})
    return path


def summarize(results):
    """Print a human-readable table of results."""
    print("{:<16} {:<8} {:>12} {:>10}  {}".format("NAME", "PROTO", "LATENCY_MS", "PING_MS", "STATUS"))
    print("-" * 60)
    for r in results:
        latency = "-" if r.get("latency_ms") is None else "{:.1f}".format(r["latency_ms"])
        ping = "-" if r.get("ping_ms") is None else "{:.1f}".format(r["ping_ms"])
        print(
            "{:<16} {:<8} {:>12} {:>10}  {}".format(
                str(r.get("name"))[:16], str(r.get("protocol")), latency, ping, r.get("status")
            )
        )
    ok = [r for r in results if r.get("status") == "ok"]
    print("-" * 60)
    if ok:
        best = min(ok, key=lambda r: r["latency_ms"])
        print("Best: {} ({:.1f} ms)".format(best["name"], best["latency_ms"]))
    else:
        print("No node responded (all timeout).")


def load_nodes(path):
    """Load nodes from JSON: either {"nodes": [...]} or a plain list."""
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    if isinstance(data, dict):
        nodes = data.get("nodes", [])
    else:
        nodes = data
    if not isinstance(nodes, list) or not nodes:
        raise ValueError("config must contain a non-empty list of nodes")
    for node in nodes:
        if not all(k in node for k in ("name", "host", "port")):
            raise ValueError("each node needs name, host and port: {!r}".format(node))
    return nodes


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Lightweight latency comparison for proxy nodes "
        "(tiny TCP/UDP probes only, no bandwidth test)."
    )
    parser.add_argument("--config", help="JSON config file with nodes")
    parser.add_argument("--out", default="results.csv", help="CSV output path (default: results.csv)")
    parser.add_argument("--rounds", type=int, default=1, help="probe rounds per node (default: 1)")
    parser.add_argument("--host", help="single-probe host (alternative to --config)")
    parser.add_argument("--port", type=int, help="single-probe port")
    parser.add_argument(
        "--protocol",
        choices=["tcp", "udp"],
        default="tcp",
        help="single-probe protocol (default: tcp)",
    )
    parser.add_argument("--name", default="single", help="single-probe node name (default: single)")
    parser.add_argument("--timeout", type=int, default=3, help="per-probe timeout in seconds (default: 3)")
    args = parser.parse_args(argv)

    if args.config:
        try:
            nodes = load_nodes(args.config)
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            print("Error loading config {}: {}".format(args.config, exc), file=sys.stderr)
            return 2
    elif args.host and args.port:
        nodes = [
            {
                "name": args.name,
                "host": args.host,
                "port": args.port,
                "protocol": args.protocol,
            }
        ]
    else:
        parser.error("provide --config or both --host and --port")

    results = compare(nodes, rounds=args.rounds, timeout=args.timeout)
    summarize(results)
    try:
        write_csv(results, args.out)
        print("Wrote {}".format(args.out))
    except OSError as exc:
        print("Error writing {}: {}".format(args.out, exc), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
