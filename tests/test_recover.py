import contextlib
import io
import json
import os
import tempfile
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

    def test_error_message_prefers_the_failure_line(self):
        raw = (
            "[CHG] Controller E8:FB:1C:5E:A6:E4 PowerState: off-enabling\n"
            "Failed to set power on: org.bluez.Error.Failed\n"
        )
        self.assertEqual(recover.error_message(raw), "Failed to set power on: org.bluez.Error.Failed")
        self.assertEqual(recover.error_message("plain text"), "plain text")


class IconAndOrderTests(unittest.TestCase):
    def test_device_icon_maps_bluez_icons(self):
        cases = [
            ("\tIcon: input-keyboard\n", "keyboard"),
            ("\tIcon: input-mouse\n", "mouse"),
            ("\tIcon: audio-headphones\n", "headphones"),
            ("\tIcon: phone\n", "bluetooth"),
            ("", "bluetooth"),
        ]
        for info, expected in cases:
            with mock.patch.object(recover, "device_info", return_value=info):
                self.assertEqual(recover.device_icon("AA:BB:CC:DD:EE:01"), expected)

    def test_queue_sort_key_puts_keyboard_then_mouse_first(self):
        items = [
            {"address": "3", "label": "Fone", "icon": "headphones"},
            {"address": "2", "label": "Mouse", "icon": "mouse"},
            {"address": "1", "label": "Teclado", "icon": "keyboard"},
            {"address": "4", "label": "TV", "icon": "bluetooth"},
        ]
        ordered = sorted(items, key=recover.queue_sort_key)
        self.assertEqual([i["label"] for i in ordered], ["Teclado", "Mouse", "Fone", "TV"])

    def test_candidate_addresses_finds_rotated_ble_address(self):
        device = {"address": "D4:B3:35:93:E2:78", "label": "Pebble K380s"}
        paired = [{"address": "D4:B3:35:93:E2:79", "label": "Pebble K380s"}]
        known = [
            {"address": "D4:B3:35:93:E2:7A", "label": "Pebble K380s"},
            {"address": "D7:B9:98:0F:8C:CC", "label": "Pebble M350s"},
        ]
        with mock.patch.object(recover, "paired_devices", return_value=paired), \
             mock.patch.object(recover, "known_devices", return_value=known):
            addresses = recover.candidate_addresses(device)
        self.assertEqual(addresses, [
            "D4:B3:35:93:E2:78",
            "D4:B3:35:93:E2:79",
            "D4:B3:35:93:E2:7A",
        ])

    def test_reconnect_timeout_prefers_keyboard(self):
        self.assertEqual(recover.reconnect_timeout_for({"icon": "keyboard"}), recover.KEYBOARD_TIMEOUT)
        self.assertEqual(recover.reconnect_timeout_for({"icon": "mouse"}), recover.RECONNECT_TIMEOUT)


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

    def test_power_cycle_emits_reset_stages(self):
        events = []
        with mock.patch.object(recover, "is_powered", side_effect=[True]), \
             mock.patch.object(recover, "bluetoothctl", return_value=mock.Mock(returncode=0, stdout="", stderr="")), \
             mock.patch.object(recover, "power_state", return_value="off"), \
             mock.patch.object(recover, "wait_powered", side_effect=[True, True]), \
             mock.patch.object(recover.time, "sleep"):
            ok, _ = recover.power_cycle(emit=events.append)
        self.assertTrue(ok)
        self.assertEqual([e["stage"] for e in events], ["off", "on", "done"])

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


class ReconnectTests(unittest.TestCase):
    def test_reconnect_device_retries_until_connected(self):
        connect_calls = []

        def fake_bt(*args, timeout=12):
            connect_calls.append(args)
            if args[:2] == ("devices", "Paired"):
                return mock.Mock(returncode=0, stdout="", stderr="")
            return mock.Mock(returncode=0, stdout="Failed to connect: le-connection-abort-by-local", stderr="")

        connected = iter([False, False, True])
        with mock.patch.object(recover, "bluetoothctl", side_effect=fake_bt), \
             mock.patch.object(recover, "is_connected", side_effect=lambda _: next(connected)), \
             mock.patch.object(recover.time, "sleep"):
            result = recover.reconnect_device({"address": "AA:BB:CC:DD:EE:01", "label": "Teclado"})
        self.assertTrue(result["connected"])
        self.assertEqual(result["label"], "Teclado")
        self.assertEqual(result["attempts"], 1)

    def test_reconnect_device_follows_rotated_address(self):
        new = "D4:B3:35:93:E2:7A"
        paired_line = "Device D4:B3:35:93:E2:79 Pebble K380s\n"

        def fake_bt(*args, timeout=12):
            if args[:2] == ("devices", "Paired"):
                return mock.Mock(returncode=0, stdout=paired_line, stderr="")
            if args == ("devices",):
                return mock.Mock(returncode=0, stdout=paired_line + "Device D4:B3:35:93:E2:7A Pebble K380s\n", stderr="")
            if "connect" in args:
                if args[-1] == new:
                    return mock.Mock(returncode=0, stdout="Connection successful", stderr="")
                return mock.Mock(returncode=0, stdout="Failed to connect: org.bluez.Error.Failed", stderr="")
            return mock.Mock(returncode=0, stdout="", stderr="")

        attempts = []
        with mock.patch.object(recover, "bluetoothctl", side_effect=fake_bt), \
             mock.patch.object(recover, "is_connected", return_value=False), \
             mock.patch.object(recover.time, "sleep"):
            result = recover.reconnect_device(
                {"address": "D4:B3:35:93:E2:78", "label": "Pebble K380s"},
                on_attempt=lambda address, attempt: attempts.append((address, attempt)),
            )
        self.assertTrue(result["connected"])
        self.assertEqual(result["address"], new)
        self.assertEqual(attempts, [
            ("D4:B3:35:93:E2:78", 1),
            ("D4:B3:35:93:E2:79", 2),
            ("D4:B3:35:93:E2:7A", 3),
        ])

    def test_reconnect_device_times_out(self):
        with mock.patch.object(recover, "is_connected", return_value=False), \
             mock.patch.object(recover, "bluetoothctl", return_value=mock.Mock(returncode=0, stdout="", stderr="")), \
             mock.patch.object(recover, "paired_devices", return_value=[]), \
             mock.patch.object(recover, "known_devices", return_value=[]):
            result = recover.reconnect_device({"address": "AA:BB:CC:DD:EE:01", "label": "Fone"}, timeout=0)
        self.assertFalse(result["connected"])
        self.assertIn("timed out", result["error"])


class RecoverFlowTests(unittest.TestCase):
    def test_recover_queues_keyboard_mouse_then_target_sequentially(self):
        snapshot = [
            {"address": "AA:BB:CC:DD:EE:03", "label": "Fone extra"},
            {"address": "AA:BB:CC:DD:EE:02", "label": "Mouse"},
            {"address": "AA:BB:CC:DD:EE:01", "label": "Teclado"},
        ]
        icons = {
            "AA:BB:CC:DD:EE:01": "keyboard",
            "AA:BB:CC:DD:EE:02": "mouse",
            "AA:BB:CC:DD:EE:03": "headphones",
            "34:8E:1C:23:89:D8": "headphones",
        }
        order = []
        events = []

        def fake_reconnect(device, timeout=recover.RECONNECT_TIMEOUT, on_attempt=None):
            order.append(device["label"])
            if on_attempt:
                on_attempt(device["address"], 1)
            return {
                "address": device["address"],
                "label": device["label"],
                "connected": True,
                "attempts": 1,
                "error": "",
            }

        def fake_target(address, action):
            order.append("target")
            return {"address": address, "action": action, "ok": True, "label": "Kuba Mali 2", "error": ""}

        with mock.patch.object(recover, "connected_devices", return_value=snapshot), \
             mock.patch.object(recover, "device_icon", side_effect=lambda addr: icons.get(addr, "bluetooth")), \
             mock.patch.object(recover, "device_label", return_value="Kuba Mali 2"), \
             mock.patch.object(recover, "power_cycle", return_value=(True, "")), \
             mock.patch.object(recover, "scan"), \
             mock.patch.object(recover, "reconnect_device", side_effect=fake_reconnect), \
             mock.patch.object(recover, "perform_target", side_effect=fake_target):
            result = recover.recover("34:8e:1c:23:89:d8", "pair", emit=events.append)

        self.assertTrue(result["ok"])
        self.assertEqual(order, ["Teclado", "Mouse", "Fone extra", "target"])
        queue_event = events[0]
        self.assertEqual(queue_event["event"], "queue")
        self.assertEqual([i["label"] for i in queue_event["items"]], ["Teclado", "Mouse", "Fone extra", "Kuba Mali 2"])
        self.assertEqual([i["icon"] for i in queue_event["items"]], ["keyboard", "mouse", "headphones", "headphones"])
        self.assertEqual(events[-1]["event"], "done")
        self.assertTrue(events[-1]["ok"])
        self.assertEqual(events[-1]["target"]["label"], "Kuba Mali 2")

    def test_recover_stops_when_reset_fails_and_marks_queue_failed(self):
        events = []
        with mock.patch.object(recover, "connected_devices", return_value=[{"address": "AA:BB:CC:DD:EE:01", "label": "Teclado"}]), \
             mock.patch.object(recover, "device_icon", return_value="keyboard"), \
             mock.patch.object(recover, "power_cycle", return_value=(False, "adapter stuck")):
            result = recover.recover(emit=events.append)
        self.assertFalse(result["ok"])
        self.assertFalse(result["reset"])
        self.assertEqual(result["error"], "adapter stuck")
        item_events = [e for e in events if e.get("event") == "item"]
        self.assertTrue(item_events)
        self.assertTrue(all(e["state"] == "failed" for e in item_events))
        self.assertEqual(events[-1]["event"], "done")
        self.assertEqual(events[-1]["error"], "adapter stuck")

    def test_recover_marks_failed_reconnect_in_queue_and_result(self):
        snapshot = [{"address": "AA:BB:CC:DD:EE:01", "label": "Mouse"}]
        events = []
        with mock.patch.object(recover, "connected_devices", return_value=snapshot), \
             mock.patch.object(recover, "device_icon", return_value="mouse"), \
             mock.patch.object(recover, "power_cycle", return_value=(True, "")), \
             mock.patch.object(recover, "scan"), \
             mock.patch.object(recover, "reconnect_device", return_value={
                 "address": "AA:BB:CC:DD:EE:01",
                 "label": "Mouse",
                 "connected": False,
                 "attempts": 3,
                 "error": "le-connection-abort-by-local",
             }):
            result = recover.recover(emit=events.append)
        self.assertFalse(result["ok"])
        self.assertEqual(len(result["failed"]), 1)
        failed_events = [e for e in events if e.get("event") == "item" and e["state"] == "failed"]
        self.assertEqual(len(failed_events), 1)
        self.assertIn("abort", failed_events[0]["error"])


class RetryTests(unittest.TestCase):
    def test_retry_reconnect_emits_item_and_done_events(self):
        events = []
        with mock.patch.object(recover, "device_icon", return_value="keyboard"), \
             mock.patch.object(recover, "reconnect_device", return_value={
                 "address": "D4:B3:35:93:E2:79",
                 "label": "Pebble K380s",
                 "connected": True,
                 "attempts": 2,
                 "error": "",
             }):
            result = recover.retry_reconnect(
                "D4:B3:35:93:E2:78", "Pebble K380s", "reconnect:D4:B3:35:93:E2:78", emit=events.append
            )
        self.assertTrue(result["ok"])
        self.assertTrue(result["retry"])
        self.assertEqual(events[0]["event"], "item")
        self.assertEqual(events[0]["id"], "reconnect:D4:B3:35:93:E2:78")
        self.assertEqual(events[-2]["state"], "done")
        self.assertEqual(events[-2]["address"], "D4:B3:35:93:E2:79")
        self.assertEqual(events[-1]["event"], "done")
        self.assertTrue(events[-1]["retry"])

    def test_retry_target_reports_failure(self):
        events = []
        with mock.patch.object(recover, "device_icon", return_value="headphones"), \
             mock.patch.object(recover, "perform_target", return_value={
                 "address": "34:8E:1C:23:89:D8",
                 "action": "pair",
                 "ok": False,
                 "label": "Kuba Mali 2",
                 "error": "Failed to pair: org.bluez.Error.AuthenticationFailed",
             }):
            result = recover.retry_target("34:8E:1C:23:89:D8", "pair", "Kuba Mali 2", "target", emit=events.append)
        self.assertFalse(result["ok"])
        self.assertTrue(result["retry"])
        self.assertFalse(result["target"]["ok"])
        item_events = [e for e in events if e.get("event") == "item"]
        self.assertEqual(item_events[0]["state"], "pairing")
        self.assertEqual(item_events[-1]["state"], "failed")


class MainTests(unittest.TestCase):
    def test_main_prints_events_and_done_json(self):
        events = [
            {"event": "queue", "items": []},
            {"event": "done", "ok": True, "reset": True, "error": "", "reconnected": [], "failed": [], "target": None},
        ]

        def fake_recover(target, action, emit=None):
            for event in events:
                emit(event)
            return events[-1]

        buf = io.StringIO()
        with tempfile.TemporaryDirectory() as state_dir, \
             mock.patch.dict(os.environ, {"XDG_STATE_HOME": state_dir}), \
             mock.patch.object(recover, "recover", side_effect=fake_recover), contextlib.redirect_stdout(buf):
            code = recover.main([])
        self.assertEqual(code, 0)
        lines = [json.loads(line) for line in buf.getvalue().splitlines()]
        self.assertEqual([line["event"] for line in lines], ["queue", "done"])
        self.assertTrue(lines[-1]["ok"])

    def test_main_retry_flags_dispatch_to_retry_helpers(self):
        buf = io.StringIO()
        with tempfile.TemporaryDirectory() as state_dir, \
             mock.patch.dict(os.environ, {"XDG_STATE_HOME": state_dir}), \
             mock.patch.object(recover, "retry_target", return_value={"ok": True}) as retry_target, \
             contextlib.redirect_stdout(buf):
            code = recover.main(["--retry-kind", "target", "--address", "34:8E:1C:23:89:D8", "--action", "pair", "--label", "Kuba"])
        self.assertEqual(code, 0)
        retry_target.assert_called_once()
        args, kwargs = retry_target.call_args
        self.assertEqual(args[0], "34:8E:1C:23:89:D8")
        self.assertEqual(args[1], "pair")


if __name__ == "__main__":
    unittest.main()
