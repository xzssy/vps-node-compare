# vps-node-compare

A lightweight, stdlib-only latency comparison tool for proxy nodes
(e.g. VLESS vs Hysteria2). Python 3.9+, no dependencies.

## What it measures

- **TCP latency**: time to open a TCP connection (median of 3 attempts).
- **UDP latency**: time until any response to a tiny 1-byte UDP packet
  (or an ICMP port-unreachable signal). Returns `None` if nothing
  comes back within the timeout.
- **Ping latency**: average of `ping -c 3`, when `ping` is available.

## What it does NOT measure

No bandwidth / speed test. No downloads, no multi-threaded transfers.
That is deliberate: it keeps monthly traffic use to a few kilobytes,
so it is safe to run against a VPS with a small traffic allowance.

## Usage

```bash
python node_compare.py --config nodes.example.json --out results.csv --rounds 1
```

Single probe:

```bash
python node_compare.py --host 127.0.0.1 --port 443 --protocol tcp
```

## Example output

```
NAME             PROTO      LATENCY_MS    PING_MS  STATUS
------------------------------------------------------------
vless-reality    tcp              52.3       48.1  ok
hysteria2        udp              41.7       48.1  ok
------------------------------------------------------------
Best: hysteria2 (41.7 ms)
Wrote results.csv
```

Unreachable hosts are reported, not fatal:

```
NAME             PROTO      LATENCY_MS    PING_MS  STATUS
------------------------------------------------------------
vless-reality    tcp                 -          -  timeout
hysteria2        udp                 -          -  timeout
------------------------------------------------------------
No node responded (all timeout).
Wrote results.csv
```

## Write your own nodes.json

Copy the example and replace the placeholders with your real nodes:

```bash
cp nodes.example.json nodes.json
# edit nodes.json: name, host, port, protocol ("tcp" or "udp")
python node_compare.py --config nodes.json --out results.csv
```

The addresses in `nodes.example.json` (`203.0.113.10`) are placeholders
from the TEST-NET-3 documentation range only. They are not real servers
and will time out — that is expected. Never commit real IPs, hostnames,
UUIDs, passwords or keys to a public repo.

## Limitations

- Latency is not bandwidth: a fast handshake does not mean fast downloads.
- UDP probes may return `None` behind firewalls that silently drop UDP
  or ICMP, even when the node works fine.
- Ping may be blocked or unavailable; then `ping_ms` is empty.
- Results vary with network conditions; run a few rounds for stability.
- A transparent proxy / VPN that intercepts TCP will make every TCP
  connect look instant (~0 ms) — that measures the proxy, not the node.
  Run it on the machine whose route you actually want to test.
```

## Tests

```bash
python -m unittest test_node_compare.py -v
```
