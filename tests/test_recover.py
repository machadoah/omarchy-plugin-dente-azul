import io
import json
import contextlib
import unittest
from unittest import mock

import recover


class ParseTests(unittest.TestCase):
    def test_clean_strips_ansi_controls_and_caps(self):
        raw = "\x1b[0;91mFailed\x1b[0m\nto\x07 pair"
        self.assertEqual(recover.clean(raw), "Failed to pair")
        self.assertEqual(len(recover.clean("x" * 500)), 240)

    def test_parse_connected_reads_addresses_and_labels(self):
        output = (
            "\x1b[0;92mDevice D4:B3:35:93:E2:78 Pebble K380s\x1b[0m\n"
            "Device d4:b3:35:93:e2:78 duplicate ignored\n"
            "Device 34:8E:1C:23:89:D8\n"
            "noise line\n"
        )
        devices = recover.parse_connected(output)
        self.assertEqual(devices, [
            {"address": "D4:B3:35:93:E2:78", "label": "Pebble K380s"},
            {"address": "34:8E:1C:23:89:D8", "label": "34:8E:1C:23:89:D8"},
        ])

    def test_is_connected_reads_power_state(self):
        info = "Device AA:BB:CC:DD:EE:01\n\tConnected: yes\n"
        with mock.patch.object(recover, "device_info", return_value=info):
            self.assertTrue(recover.is_connected("AA:BB:CC:DD:EE:01"))
        with mock.patch.object(recover, "device_info", return_value="\tConnected: no\n"):
            self.assertFalse(recover.is_connected("AA:BB:CC:DD:EE:01"))


class PowerCycleTests(unittest.TestCase):
    def test_power_cycle_turns_off_then_on(self):
        calls = []

        def fake_bt(*args, timeout=12):
            calls.append(args)
            return mock.Mock(returncode=0, stdout="", stderr="")

        with mock.patch.object(recover, "is_powered", side_effect=[True]), \
             mock.patch.object(recover, "bluetoothctl", side_effect=fake_bt), \
             mock.patch.object(recover, "power_state", return_value="off"), \
             mock.patch.object(recover, "wait_powered", side_effect=[True, True]), \
             mock.patch.object(recover.time, "sleep"):
            ok, error = recover.power_cycle()
        self.assertTrue(ok)
        self.assertEqual(error, "")
        self.assertEqual(calls, [("power", "off"), ("power", "on")])

    def test_power_cycle_reports_failed_power_on(self):
        waits = iter([True] + [False] * 6)

        with mock.patch.object(recover, "is_powered", return_value=True), \
             mock.patch.object(recover, "bluetoothctl", return_value=mock.Mock(returncode=1, stdout="", stderr="boom")), \
             mock.patch.object(recover, "power_state", return_value="off"), \
             mock.patch.object(recover, "wait_powered", side_effect=lambda *_: next(waits)), \
             mock.patch.object(recover.time, "sleep"):
            ok, error = recover.power_cycle()
        self.assertFalse(ok)
        self.assertIn("boom", error)

    def test_power_cycle_skips_power_off_when_already_off(self):
        calls = []

        def fake_bt(*args, timeout=12):
            calls.append(args)
            return mock.Mock(returncode=0, stdout="", stderr="")

        with mock.patch.object(recover, "is_powered", return_value=False), \
             mock.patch.object(recover, "bluetoothctl", side_effect=fake_bt), \
             mock.patch.object(recover, "power_state", return_value="off"), \
             mock.patch.object(recover, "wait_powered", return_value=True), \
             mock.patch.object(recover.time, "sleep"):
            ok, _ = recover.power_cycle()
        self.assertTrue(ok)
        self.assertEqual(calls, [("power", "on")])

    def test_power_cycle_retries_power_on_after_failed_attempt(self):
        calls = []

        def fake_bt(*args, timeout=12):
            calls.append(args)
            if args == ("power", "on") and calls.count(("power", "on")) == 1:
                return mock.Mock(
                    returncode=1,
                    stdout="[CHG] Controller E8:FB:1C:5E:A6:E4 PowerState: off-enabling\n",
                    stderr="Failed to set power on: org.bluez.Error.Failed\n",
                )
            return mock.Mock(returncode=0, stdout="", stderr="")

        waits = iter([True, False, True])
        with mock.patch.object(recover, "is_powered", side_effect=[True]), \
             mock.patch.object(recover, "bluetoothctl", side_effect=fake_bt), \
             mock.patch.object(recover, "power_state", return_value="off"), \
             mock.patch.object(recover, "wait_powered", side_effect=lambda *_: next(waits)), \
             mock.patch.object(recover.time, "sleep"):
            ok, error = recover.power_cycle()
        self.assertTrue(ok)
        self.assertEqual(error, "")
        self.assertEqual(calls.count(("power", "on")), 2)
        self.assertEqual(calls[0], ("power", "off"))

    def test_error_message_prefers_the_failure_line(self):
        raw = (
            "[CHG] Controller E8:FB:1C:5E:A6:E4 PowerState: off-enabling\n"
            "Failed to set power on: org.bluez.Error.Failed\n"
        )
        self.assertEqual(recover.error_message(raw), "Failed to set power on: org.bluez.Error.Failed")
        self.assertEqual(recover.error_message("plain text"), "plain text")


class ReconnectTests(unittest.TestCase):
    def test_reconnect_device_retries_until_connected(self):
        connect_calls = []

        def fake_bt(*args, timeout=12):
            connect_calls.append(args)
            return mock.Mock(returncode=0, stdout="Failed to connect: le-connection-abort-by-local", stderr="")

        connected = iter([False, False, True])
        with mock.patch.object(recover, "bluetoothctl", side_effect=fake_bt), \
             mock.patch.object(recover, "is_connected", side_effect=lambda _: next(connected)), \
             mock.patch.object(recover.time, "sleep"):
            result = recover.reconnect_device({"address": "AA:BB:CC:DD:EE:01", "label": "Teclado"})
        self.assertTrue(result["connected"])
        self.assertEqual(result["label"], "Teclado")
        self.assertEqual(result["attempts"], 1)

    def test_reconnect_device_times_out(self):
        with mock.patch.object(recover, "is_connected", return_value=False), \
             mock.patch.object(recover, "bluetoothctl", return_value=mock.Mock(returncode=0, stdout="", stderr="")), \
             mock.patch.object(recover, "RECONNECT_TIMEOUT", 0):
            result = recover.reconnect_device({"address": "AA:BB:CC:DD:EE:01", "label": "Fone"}, timeout=0)
        self.assertFalse(result["connected"])
        self.assertIn("timed out", result["error"])

    def test_reconnect_all_skips_excluded_target(self):
        seen = []

        def fake_reconnect(device, timeout=recover.RECONNECT_TIMEOUT):
            seen.append(device["address"])
            return {
                "address": device["address"],
                "label": device["label"],
                "connected": True,
                "attempts": 1,
                "error": "",
            }

        devices = [
            {"address": "AA:BB:CC:DD:EE:01", "label": "Teclado"},
            {"address": "AA:BB:CC:DD:EE:02", "label": "Fone"},
        ]
        with mock.patch.object(recover, "reconnect_device", side_effect=fake_reconnect):
            results = recover.reconnect_all(devices, exclude=["aa:bb:cc:dd:ee:02"])
        self.assertEqual(seen, ["AA:BB:CC:DD:EE:01"])
        self.assertEqual(len(results), 1)
        self.assertTrue(results[0]["connected"])


class RecoverFlowTests(unittest.TestCase):
    def test_recover_reconnects_snapshot_and_runs_target(self):
        snapshot = [{"address": "AA:BB:CC:DD:EE:01", "label": "Teclado"}]
        seen_exclude = []

        def fake_reconnect_all(devices, exclude=()):
            seen_exclude.extend(exclude)
            return [{
                "address": "AA:BB:CC:DD:EE:01",
                "label": "Teclado",
                "connected": True,
                "attempts": 2,
                "error": "",
            }]

        def fake_target(address, action):
            return {
                "address": address,
                "action": action,
                "ok": True,
                "label": "Kuba Mali 2",
                "error": "",
            }

        with mock.patch.object(recover, "connected_devices", return_value=snapshot), \
             mock.patch.object(recover, "power_cycle", return_value=(True, "")), \
             mock.patch.object(recover, "reconnect_all", side_effect=fake_reconnect_all), \
             mock.patch.object(recover, "perform_target", side_effect=fake_target):
            result = recover.recover("34:8e:1c:23:89:d8", "pair")

        self.assertTrue(result["ok"])
        self.assertEqual(seen_exclude, ["34:8E:1C:23:89:D8"])
        self.assertEqual(result["reconnected"][0]["label"], "Teclado")
        self.assertTrue(result["target"]["ok"])
        self.assertEqual(result["target"]["label"], "Kuba Mali 2")

    def test_recover_stops_when_reset_fails(self):
        with mock.patch.object(recover, "connected_devices", return_value=[]), \
             mock.patch.object(recover, "power_cycle", return_value=(False, "adapter stuck")):
            result = recover.recover()
        self.assertFalse(result["ok"])
        self.assertFalse(result["reset"])
        self.assertEqual(result["error"], "adapter stuck")
        self.assertIsNone(result["target"])

    def test_recover_reports_failed_reconnects(self):
        snapshot = [{"address": "AA:BB:CC:DD:EE:01", "label": "Mouse"}]
        with mock.patch.object(recover, "connected_devices", return_value=snapshot), \
             mock.patch.object(recover, "power_cycle", return_value=(True, "")), \
             mock.patch.object(recover, "reconnect_all", return_value=[{
                 "address": "AA:BB:CC:DD:EE:01",
                 "label": "Mouse",
                 "connected": False,
                 "attempts": 9,
                 "error": "le-connection-abort-by-local",
             }]):
            result = recover.recover()
        self.assertFalse(result["ok"])
        self.assertEqual(len(result["failed"]), 1)
        self.assertIn("abort", result["failed"][0]["error"])

    def test_main_prints_json_result(self):
        fake = {"ok": True, "reset": True, "error": "", "reconnected": [], "failed": [], "target": None}
        buf = io.StringIO()
        with mock.patch.object(recover, "recover", return_value=fake), contextlib.redirect_stdout(buf):
            code = recover.main([])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(buf.getvalue()), fake)


if __name__ == "__main__":
    unittest.main()
