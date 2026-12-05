"""Tests for node_compare.py. No network access required."""

import csv
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import node_compare


class TestTcpLatency(unittest.TestCase):
    def test_tcp_latency_with_mocked_socket(self):
        fake_sock = mock.MagicMock()
        with mock.patch(
            "node_compare.socket.create_connection", return_value=fake_sock
        ) as create:
            result = node_compare.tcp_latency("203.0.113.10", 443, timeout=3)
        self.assertEqual(create.call_count, 3)
        self.assertIsNotNone(result)
        self.assertGreaterEqual(result, 0.0)
        fake_sock.close.assert_called()

    def test_tcp_latency_all_fail_returns_none(self):
        with mock.patch(
            "node_compare.socket.create_connection",
            side_effect=OSError("connection refused"),
        ):
            result = node_compare.tcp_latency("203.0.113.10", 443, timeout=1)
        self.assertIsNone(result)


class TestUdpLatency(unittest.TestCase):
    def test_udp_timeout_returns_none(self):
        fake_sock = mock.MagicMock()
        fake_sock.recv.side_effect = TimeoutError("timed out")
        with mock.patch("node_compare.socket.socket", return_value=fake_sock):
            result = node_compare.udp_latency("203.0.113.10", 8443, timeout=1)
        self.assertIsNone(result)


class TestPingLatency(unittest.TestCase):
    def test_ping_missing_returns_none(self):
        with mock.patch("node_compare.shutil.which", return_value=None):
            self.assertIsNone(node_compare.ping_latency("203.0.113.10"))

    def test_ping_parses_avg(self):
        fake_proc = mock.MagicMock()
        fake_proc.returncode = 0
        fake_proc.stdout = (
            "rtt min/avg/max/mdev = 10.0/20.0/30.0/1.0 ms\n"
        )
        with mock.patch("node_compare.shutil.which", return_value="/bin/ping"), mock.patch(
            "node_compare.subprocess.run", return_value=fake_proc
        ):
            self.assertEqual(node_compare.ping_latency("203.0.113.10"), 20.0)


class TestCompare(unittest.TestCase):
    def test_compare_handles_timeout(self):
        nodes = [
            {"name": "vless-reality", "host": "203.0.113.10", "port": 443, "protocol": "tcp"},
            {"name": "hysteria2", "host": "203.0.113.10", "port": 8443, "protocol": "udp"},
        ]
        with mock.patch("node_compare.tcp_latency", return_value=None), mock.patch(
            "node_compare.udp_latency", return_value=None
        ), mock.patch("node_compare.ping_latency", return_value=None):
            results = node_compare.compare(nodes, rounds=1)
        self.assertEqual(len(results), 2)
        for r in results:
            self.assertEqual(r["status"], "timeout")
            self.assertIsNone(r["latency_ms"])

    def test_compare_ok_and_best(self):
        nodes = [{"name": "a", "host": "127.0.0.1", "port": 443, "protocol": "tcp"}]
        with mock.patch("node_compare.tcp_latency", return_value=12.5), mock.patch(
            "node_compare.ping_latency", return_value=10.0
        ):
            results = node_compare.compare(nodes, rounds=1)
        self.assertEqual(results[0]["status"], "ok")
        self.assertEqual(results[0]["latency_ms"], 12.5)
        self.assertEqual(results[0]["ping_ms"], 10.0)


class TestCsv(unittest.TestCase):
    def test_csv_writing(self):
        results = [
            {
                "name": "vless-reality",
                "host": "203.0.113.10",
                "port": 443,
                "protocol": "tcp",
                "latency_ms": 52.3,
                "ping_ms": 48.1,
                "status": "ok",
                "timestamp": "2026-12-06T00:00:00+00:00",
            },
            {
                "name": "hysteria2",
                "host": "203.0.113.10",
                "port": 8443,
                "protocol": "udp",
                "latency_ms": None,
                "ping_ms": None,
                "status": "timeout",
                "timestamp": "2026-12-06T00:00:00+00:00",
            },
        ]
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "results.csv")
            node_compare.write_csv(results, path)
            with open(path, newline="", encoding="utf-8") as f:
                rows = list(csv.DictReader(f))
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["name"], "vless-reality")
        self.assertEqual(rows[0]["latency_ms"], "52.3")
        self.assertEqual(rows[1]["status"], "timeout")
        self.assertEqual(rows[1]["latency_ms"], "")


class TestCli(unittest.TestCase):
    def test_cli_help(self):
        proc = subprocess.run(
            [sys.executable, "node_compare.py", "--help"],
            cwd=os.path.dirname(os.path.abspath(__file__)),
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0)
        self.assertIn("--config", proc.stdout)
        self.assertIn("--host", proc.stdout)

    def test_cli_missing_args_errors(self):
        proc = subprocess.run(
            [sys.executable, "node_compare.py"],
            cwd=os.path.dirname(os.path.abspath(__file__)),
            capture_output=True,
            text=True,
        )
        self.assertNotEqual(proc.returncode, 0)


if __name__ == "__main__":
    unittest.main()
