#!/usr/bin/python3
"""Reset the Bluetooth adapter and reconnect the devices that were connected.

Some Bluetooth controllers keep a stale ACL link after a failed pairing or
disconnect and then answer every new connection attempt with
"ACL Connection Already Exists" (0x0b). The only way to clear that controller
state is a power cycle of the adapter.

This helper snapshots the connected devices first, power-cycles the adapter,
then reconnects every snapshotted device in parallel while it also retries the
requested target action (pair/connect). It prints one JSON object on the last
line of stdout for the QML panel to display.
"""

import argparse
import json
import re
import subprocess
import sys
import threading
import time

ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
DEVICE_RE = re.compile(r"^Device\s+([0-9A-Fa-f]{2}(?::[0-9A-Fa-f]{2}){5})\s*(.*)$")
ADDRESS_RE = re.compile(r"^([0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}$")

RECONNECT_TIMEOUT = 35.0
CONNECT_ATTEMPT_TIMEOUT = 8.0
TARGET_TIMEOUT = 45.0


def clean(text, limit=240):
    value = ANSI_RE.sub("", str(text or "")).replace("\r", "")
    value = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", " ", value)
    value = re.sub(r"\s+", " ", value).strip()
    if len(value) > limit:
        value = value[: limit - 1] + "…"
    return value


def _env():
    import os

    env = os.environ.copy()
    env["LC_ALL"] = "C"
    return env


def run(args, timeout=15):
    try:
        return subprocess.run(
            args,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=_env(),
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        class TimedOut:
            returncode = 124
            stdout = ""
            stderr = "command timed out: " + " ".join(args)

        return TimedOut()
    except OSError as exc:
        class Failed:
            returncode = 127
            stdout = ""
            stderr = str(exc)

        return Failed()


def bluetoothctl(*args, timeout=12):
    return run(["bluetoothctl", *args], timeout=timeout)


def output_of(proc):
    return clean((proc.stdout or "") + " " + (proc.stderr or ""))


def error_message(raw):
    text = ANSI_RE.sub("", str(raw or "")).replace("\r", "")
    lines = [clean(line) for line in text.splitlines() if clean(line)]
    for line in reversed(lines):
        if re.search(r"Failed|Error|timed out|not available|Authentication|not found", line, re.I):
            return line[:240]
    return clean(raw)


def parse_connected(output):
    devices = []
    seen = set()
    for line in ANSI_RE.sub("", str(output or "")).splitlines():
        match = DEVICE_RE.match(line.strip())
        if not match:
            continue
        address = match.group(1).upper()
        if address in seen:
            continue
        seen.add(address)
        label = clean(match.group(2)) or address
        devices.append({"address": address, "label": label})
    return devices


def connected_devices():
    proc = bluetoothctl("devices", "Connected", timeout=8)
    return parse_connected((proc.stdout or "") + "\n" + (proc.stderr or ""))


def device_info(address):
    proc = bluetoothctl("info", address, timeout=6)
    return ANSI_RE.sub("", (proc.stdout or "") + "\n" + (proc.stderr or ""))


def is_connected(address):
    info = device_info(address)
    return bool(re.search(r"^\s*Connected:\s*yes\s*$", info, re.MULTILINE))


def device_label(address):
    info = device_info(address)
    for line in info.splitlines():
        if line.strip().startswith("Name:"):
            label = clean(line.split(":", 1)[1])
            if label:
                return label
    return address


def is_powered():
    proc = bluetoothctl("show", timeout=6)
    text = ANSI_RE.sub("", (proc.stdout or "") + "\n" + (proc.stderr or ""))
    return bool(re.search(r"^\s*Powered:\s*yes\s*$", text, re.MULTILINE))


def power_state():
    proc = bluetoothctl("show", timeout=6)
    text = ANSI_RE.sub("", (proc.stdout or "") + "\n" + (proc.stderr or ""))
    match = re.search(r"^\s*PowerState:\s*(\S+)\s*$", text, re.MULTILINE)
    return match.group(1) if match else ""


def wait_powered(target, seconds):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if is_powered() is target:
            return True
        time.sleep(0.25)
    return is_powered() is target


def power_cycle():
    if is_powered():
        proc = bluetoothctl("power", "off", timeout=10)
        if not wait_powered(False, 8):
            return False, error_message((proc.stdout or "") + "\n" + (proc.stderr or "")) or "adapter did not power off"
        # Wait for the controller to finish its power-down transition before
        # asking it back on; asking during off-disabling fails with
        # org.bluez.Error.Failed.
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if power_state() in ("", "off", "off-blocked"):
                break
            time.sleep(0.25)
        time.sleep(0.6)

    last_error = ""
    for _ in range(6):
        proc = bluetoothctl("power", "on", timeout=10)
        if wait_powered(True, 3):
            return True, ""
        last_error = error_message((proc.stdout or "") + "\n" + (proc.stderr or "")) or "adapter did not power on"
        time.sleep(1.0)
    return False, last_error


def scan(seconds=5):
    bluetoothctl("--timeout", str(seconds), "scan", "on", timeout=seconds + 8)


def reconnect_device(device, timeout=RECONNECT_TIMEOUT):
    address = device["address"]
    deadline = time.monotonic() + timeout
    attempts = 0
    last_error = ""
    while time.monotonic() < deadline:
        if is_connected(address):
            return {
                "address": address,
                "label": device.get("label") or address,
                "connected": True,
                "attempts": attempts,
                "error": "",
            }
        attempts += 1
        proc = bluetoothctl("--timeout", str(int(CONNECT_ATTEMPT_TIMEOUT)), "connect", address, timeout=CONNECT_ATTEMPT_TIMEOUT + 6)
        out = output_of(proc)
        if "Connection successful" in out or is_connected(address):
            return {
                "address": address,
                "label": device.get("label") or address,
                "connected": True,
                "attempts": attempts,
                "error": "",
            }
        message = error_message((proc.stdout or "") + "\n" + (proc.stderr or ""))
        if message:
            last_error = message
        time.sleep(1.0)
    return {
        "address": address,
        "label": device.get("label") or address,
        "connected": False,
        "attempts": attempts,
        "error": last_error or "timed out reconnecting",
    }


def reconnect_all(devices, exclude=()):
    excluded = {a.upper() for a in exclude}
    results = []
    lock = threading.Lock()
    threads = []

    def worker(device):
        result = reconnect_device(device)
        with lock:
            results.append(result)

    for device in devices:
        if device["address"].upper() in excluded:
            continue
        thread = threading.Thread(target=worker, args=(device,), daemon=True)
        thread.start()
        threads.append(thread)

    for thread in threads:
        thread.join()

    return results


def perform_target(address, action):
    address = address.upper()
    scan_seconds = 5 if action == "pair" else 3
    scan(scan_seconds)
    proc = run(["omarchy-bluetooth", action, "--", address], timeout=TARGET_TIMEOUT)
    err = error_message((proc.stderr or "") + "\n" + (proc.stdout or ""))
    if proc.returncode != 0 and re.search(r"not available|not found|timed out pairing", err, re.I):
        scan(4)
        proc = run(["omarchy-bluetooth", action, "--", address], timeout=TARGET_TIMEOUT)
        err = error_message((proc.stderr or "") + "\n" + (proc.stdout or ""))
    ok = proc.returncode == 0
    return {
        "address": address,
        "action": action,
        "ok": ok,
        "label": device_label(address),
        "error": "" if ok else (err or f"omarchy-bluetooth exited with status {proc.returncode}"),
    }


def recover(target_address="", target_action=""):
    before = connected_devices()
    reset_ok, reset_error = power_cycle()
    result = {
        "ok": reset_ok,
        "reset": reset_ok,
        "error": "" if reset_ok else clean(reset_error),
        "reconnected": [],
        "failed": [],
        "target": None,
    }
    if not reset_ok:
        return result

    target_address = target_address.upper()
    exclude = [target_address] if target_address and target_action else []

    # Start reconnecting the snapshotted devices while the target action runs.
    # The helper runs reconnect_all synchronously, so run the target in a
    # thread and the reconnect pool in the main thread to overlap both waits.
    target_result = {}
    target_thread = None
    if target_address and target_action in ("pair", "connect"):
        def target_worker():
            target_result["value"] = perform_target(target_address, target_action)

        target_thread = threading.Thread(target=target_worker, daemon=True)
        target_thread.start()

    reconnect_results = reconnect_all(before, exclude=exclude)

    if target_thread is not None:
        target_thread.join()
        result["target"] = target_result.get("value")

    for item in reconnect_results:
        entry = {
            "address": item["address"],
            "label": item["label"],
            "error": item["error"],
        }
        if item["connected"]:
            result["reconnected"].append(entry)
        else:
            result["failed"].append(entry)

    if result["target"] is not None and result["target"]["ok"]:
        result["ok"] = True
    elif result["target"] is not None:
        result["ok"] = False
    elif result["failed"]:
        result["ok"] = False
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description="Reset the Bluetooth adapter and reconnect devices")
    parser.add_argument("--target", default="", help="device address for the follow-up action")
    parser.add_argument("--action", default="", choices=["", "pair", "connect"])
    args = parser.parse_args(argv)
    target = args.target if args.action else ""
    result = recover(target, args.action if target else "")
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
