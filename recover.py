#!/usr/bin/python3
"""Reset the Bluetooth adapter and reconnect devices through a visible queue.

Some Bluetooth controllers keep a stale ACL link after a failed pairing or
disconnect and then answer every new connection attempt with
"ACL Connection Already Exists" (0x0b). The only way to clear that controller
state is a power cycle of the adapter.

This helper snapshots the connected devices first, power-cycles the adapter,
then reconnects each snapshotted device sequentially — keyboard first, mouse
second, everything else next, and the requested target last — emitting one JSON
event per line on stdout so the QML panel can show live queue progress.
"""

import argparse
import json
import os
import re
import subprocess
import sys
import time

ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
DEVICE_RE = re.compile(r"^Device\s+([0-9A-Fa-f]{2}(?::[0-9A-Fa-f]{2}){5})\s*(.*)$")

RECONNECT_TIMEOUT = 15.0
KEYBOARD_TIMEOUT = 25.0
CONNECT_ATTEMPT_TIMEOUT = 10.0
TARGET_TIMEOUT = 45.0
MAX_RECONNECT_CANDIDATES = 8
ICON_NAMES = ("keyboard", "mouse", "headphones", "bluetooth")


def clean(text, limit=240):
    value = ANSI_RE.sub("", str(text or "")).replace("\r", "")
    value = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", " ", value)
    value = re.sub(r"\s+", " ", value).strip()
    if len(value) > limit:
        value = value[: limit - 1] + "…"
    return value


def _env():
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


def emit_event(emit, event):
    if emit is not None:
        emit(event)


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


def paired_devices():
    proc = bluetoothctl("devices", "Paired", timeout=8)
    return parse_connected((proc.stdout or "") + "\n" + (proc.stderr or ""))


def known_devices():
    proc = bluetoothctl("devices", timeout=8)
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


def device_icon(address):
    info = device_info(address)
    match = re.search(r"^\s*Icon:\s*(.+?)\s*$", info, re.MULTILINE)
    if not match:
        return "bluetooth"
    raw = match.group(1).strip().lower()
    if "keyboard" in raw:
        return "keyboard"
    if "mouse" in raw or "gaming" in raw:
        return "mouse"
    if "headset" in raw or "headphone" in raw or "audio" in raw:
        return "headphones"
    return "bluetooth"


def queue_sort_key(device):
    priority = {"keyboard": 0, "mouse": 1}.get(device.get("icon") or "bluetooth", 2)
    return (priority, str(device.get("label") or "").lower(), str(device.get("address") or ""))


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


def power_cycle(emit=None):
    if is_powered():
        emit_event(emit, {"event": "reset", "stage": "off", "error": ""})
        proc = bluetoothctl("power", "off", timeout=10)
        if not wait_powered(False, 8):
            error = error_message((proc.stdout or "") + "\n" + (proc.stderr or "")) or "adapter did not power off"
            emit_event(emit, {"event": "reset", "stage": "failed", "error": error})
            return False, error
        # Wait for the controller to finish its power-down transition before
        # asking it back on; asking during off-disabling fails with
        # org.bluez.Error.Failed.
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if power_state() in ("", "off", "off-blocked"):
                break
            time.sleep(0.25)
        time.sleep(0.6)

    emit_event(emit, {"event": "reset", "stage": "on", "error": ""})
    last_error = ""
    for _ in range(6):
        proc = bluetoothctl("power", "on", timeout=10)
        if wait_powered(True, 3):
            emit_event(emit, {"event": "reset", "stage": "done", "error": ""})
            return True, ""
        last_error = error_message((proc.stdout or "") + "\n" + (proc.stderr or "")) or "adapter did not power on"
        time.sleep(1.0)
    emit_event(emit, {"event": "reset", "stage": "failed", "error": last_error})
    return False, last_error


def scan(seconds=5):
    bluetoothctl("--timeout", str(seconds), "scan", "on", timeout=seconds + 8)


def candidate_addresses(device):
    base = str(device.get("address", "")).upper()
    addresses = [base] if base else []
    label = (device.get("label") or "").strip().lower()
    if label:
        # BLE peripherals such as the Logitech Pebble can come back under a
        # rotated address; look up every paired or known device sharing this
        # label and try those too.
        for group in (paired_devices(), known_devices()):
            for candidate in group:
                address = candidate["address"].upper()
                if address in addresses:
                    continue
                if candidate["label"].strip().lower() == label:
                    addresses.append(address)
                if len(addresses) >= MAX_RECONNECT_CANDIDATES:
                    return addresses
    return addresses


def reconnect_timeout_for(device):
    if device.get("icon") == "keyboard":
        return KEYBOARD_TIMEOUT
    return RECONNECT_TIMEOUT


def reconnect_device(device, timeout=None, on_attempt=None):
    base_address = str(device.get("address", "")).upper()
    label = device.get("label") or base_address
    if timeout is None:
        timeout = reconnect_timeout_for(device)
    deadline = time.monotonic() + timeout
    attempts = 0
    last_error = ""
    candidates = candidate_addresses(device) or ([base_address] if base_address else [])

    while time.monotonic() < deadline:
        for address in candidates:
            if is_connected(address):
                return {
                    "address": address,
                    "label": label,
                    "connected": True,
                    "attempts": attempts,
                    "error": "",
                }
        # Refresh on every pass: after an adapter reset BlueZ may load the
        # paired list asynchronously, and a rotated BLE address can appear after
        # the first pass.
        refreshed = candidate_addresses(device)
        if refreshed:
            candidates = refreshed
        address = candidates[attempts % len(candidates)]
        attempts += 1
        if on_attempt is not None:
            on_attempt(address, attempts)
        proc = bluetoothctl("--timeout", str(int(CONNECT_ATTEMPT_TIMEOUT)), "connect", address, timeout=CONNECT_ATTEMPT_TIMEOUT + 6)
        out = output_of(proc)
        if "Connection successful" in out or is_connected(address):
            return {
                "address": address,
                "label": label,
                "connected": True,
                "attempts": attempts,
                "error": "",
            }
        message = error_message((proc.stdout or "") + "\n" + (proc.stderr or ""))
        if message:
            last_error = message
        time.sleep(0.8)

    return {
        "address": candidates[0] if candidates else base_address,
        "label": label,
        "connected": False,
        "attempts": attempts,
        "error": last_error or "timed out reconnecting",
    }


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


def queue_entry(item, state="queued", error="", attempt=0):
    return {
        "id": item["id"],
        "address": item.get("address", ""),
        "label": item.get("label", ""),
        "kind": item.get("kind", "reconnect"),
        "action": item.get("action", ""),
        "icon": item.get("icon", "bluetooth"),
        "state": state,
        "attempt": attempt,
        "error": error,
    }


def recover(target_address="", target_action="", emit=None):
    before = connected_devices()
    for device in before:
        device["icon"] = device_icon(device["address"])
        device["id"] = "reconnect:" + device["address"].upper()
        device["kind"] = "reconnect"
        device["action"] = ""
    before.sort(key=queue_sort_key)

    target_address = str(target_address or "").upper()
    target_item = None
    if target_address and target_action in ("pair", "connect"):
        before = [d for d in before if d["address"].upper() != target_address]
        target_item = {
            "id": "target",
            "address": target_address,
            "label": device_label(target_address),
            "kind": "target",
            "action": target_action,
            "icon": device_icon(target_address),
        }

    items = [queue_entry(device) for device in before]
    if target_item is not None:
        items.append(queue_entry(target_item))
    emit_event(emit, {"event": "queue", "items": items})

    def item_event(item, state, attempt=0, error="", address=None, label=None):
        event = queue_entry(item, state=state, attempt=attempt, error=error)
        if address:
            event["address"] = address
        if label:
            event["label"] = label
        event["event"] = "item"
        emit_event(emit, event)

    reset_ok, reset_error = power_cycle(emit=emit)
    result = {
        "ok": reset_ok,
        "reset": reset_ok,
        "error": "" if reset_ok else clean(reset_error),
        "reconnected": [],
        "failed": [],
        "target": None,
    }
    if not reset_ok:
        for item in items:
            item_event(item, "failed", error=result["error"])
        emit_event(emit, {"event": "done", **result})
        return result

    # A brief scan after the reset lets BlueZ refresh device objects and
    # rotated BLE addresses before the queue starts connecting.
    if any(item["kind"] == "reconnect" for item in items):
        scan(3)

    for item in items:
        if item["kind"] == "target":
            item_event(item, "pairing" if item["action"] == "pair" else "connecting")
            target_result = perform_target(item["address"], item["action"])
            result["target"] = target_result
            if target_result["ok"]:
                item_event(item, "done", address=target_result["address"], label=target_result["label"])
            else:
                item_event(item, "failed", error=target_result["error"], address=target_result["address"], label=target_result["label"])
            continue

        item_event(item, "connecting")
        rec = reconnect_device(item, on_attempt=lambda address, attempts, it=item: item_event(it, "connecting", attempt=attempts, address=address))
        entry = {"address": rec["address"], "label": rec["label"], "error": rec["error"]}
        if rec["connected"]:
            result["reconnected"].append(entry)
            item_event(item, "done", attempt=rec.get("attempts", 0), address=rec["address"], label=rec["label"])
        else:
            result["failed"].append(entry)
            item_event(item, "failed", attempt=rec.get("attempts", 0), error=rec["error"], address=rec["address"], label=rec["label"])

    if result["target"] is not None:
        result["ok"] = bool(result["target"]["ok"])
    elif result["failed"]:
        result["ok"] = False
    _emit_done(emit, result)
    return result


def _emit_done(emit, result):
    event = {"event": "done"}
    event.update(result)
    emit_event(emit, event)


def retry_reconnect(address, label="", item_id="", timeout=None, emit=None):
    address = str(address or "").upper()
    item_id = item_id or ("reconnect:" + address)
    label = label or device_label(address)
    item = {
        "id": item_id,
        "address": address,
        "label": label,
        "kind": "reconnect",
        "action": "",
        "icon": device_icon(address),
    }

    def item_event(state, attempt=0, error="", addr=None, lbl=None):
        event = queue_entry(item, state=state, attempt=attempt, error=error)
        if addr:
            event["address"] = addr
        if lbl:
            event["label"] = lbl
        event["event"] = "item"
        emit_event(emit, event)

    item_event("connecting")
    rec = reconnect_device(item, timeout=timeout, on_attempt=lambda addr, attempts: item_event("connecting", attempt=attempts, addr=addr))
    entry = {"address": rec["address"], "label": rec["label"], "error": rec["error"]}
    if rec["connected"]:
        item_event("done", attempt=rec.get("attempts", 0), addr=rec["address"], lbl=rec["label"])
        result = {"ok": True, "reset": True, "retry": True, "error": "", "reconnected": [entry], "failed": [], "target": None}
    else:
        item_event("failed", attempt=rec.get("attempts", 0), error=rec["error"], addr=rec["address"], lbl=rec["label"])
        result = {"ok": False, "reset": True, "retry": True, "error": rec["error"], "reconnected": [], "failed": [entry], "target": None}
    _emit_done(emit, result)
    return result


def retry_target(address, action, label="", item_id="", emit=None):
    address = str(address or "").upper()
    item_id = item_id or "target"
    action = action if action in ("pair", "connect") else "connect"
    label = label or device_label(address)
    item = {
        "id": item_id,
        "address": address,
        "label": label,
        "kind": "target",
        "action": action,
        "icon": device_icon(address),
    }

    def item_event(state, error="", lbl=None):
        event = queue_entry(item, state=state, error=error)
        if lbl:
            event["label"] = lbl
        event["event"] = "item"
        emit_event(emit, event)

    item_event("pairing" if action == "pair" else "connecting")
    target_result = perform_target(address, action)
    if target_result["ok"]:
        item_event("done", lbl=target_result["label"])
    else:
        item_event("failed", error=target_result["error"], lbl=target_result["label"])
    result = {
        "ok": bool(target_result["ok"]),
        "reset": True,
        "retry": True,
        "error": "" if target_result["ok"] else target_result["error"],
        "reconnected": [],
        "failed": [],
        "target": target_result,
    }
    _emit_done(emit, result)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description="Reset the Bluetooth adapter and reconnect devices")
    parser.add_argument("--target", default="", help="device address for the follow-up action")
    parser.add_argument("--action", default="", choices=["", "pair", "connect"])
    parser.add_argument("--retry-kind", default="", choices=["", "reconnect", "target"])
    parser.add_argument("--address", default="")
    parser.add_argument("--label", default="")
    parser.add_argument("--id", default="")
    parser.add_argument("--timeout", type=float, default=None)
    args = parser.parse_args(argv)

    log_handle = None
    try:
        state_dir = os.path.join(os.environ.get("XDG_STATE_HOME") or os.path.join(os.path.expanduser("~"), ".local", "state"), "dente-azul")
        os.makedirs(state_dir, exist_ok=True)
        log_handle = open(os.path.join(state_dir, "recovery.log"), "w", encoding="utf-8")
    except OSError:
        log_handle = None

    def emit(event):
        line = json.dumps(event, ensure_ascii=False)
        print(line, flush=True)
        if log_handle is not None:
            try:
                log_handle.write(line + "\n")
                log_handle.flush()
            except OSError:
                pass

    if args.retry_kind == "reconnect":
        if not args.address:
            parser.error("--retry-kind reconnect requires --address")
        result = retry_reconnect(args.address, args.label, args.id, timeout=args.timeout, emit=emit)
    elif args.retry_kind == "target":
        if not args.address:
            parser.error("--retry-kind target requires --address")
        result = retry_target(args.address, args.action or "connect", args.label, args.id, emit=emit)
    else:
        target = args.target if args.action else ""
        result = recover(target, args.action if target else "", emit=emit)
    if log_handle is not None:
        try:
            log_handle.close()
        except OSError:
            pass
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
