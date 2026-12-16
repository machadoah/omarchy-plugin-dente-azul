const test = require("node:test")
const assert = require("node:assert/strict")
const fs = require("node:fs")
const path = require("node:path")

const Model = require("../Model.js")

const root = path.join(__dirname, "..")

test("deviceLists classifies connected, paired and discovered devices", () => {
  const lists = Model.deviceLists([
    { address: "AA:BB:CC:DD:EE:01", name: "Kuba Mali 2", connected: true },
    { address: "AA:BB:CC:DD:EE:02", name: "Pebble K380s", paired: true, bonded: true, trusted: true },
    { address: "AA:BB:CC:DD:EE:03", name: "TV da sala" },
    { address: "AA:BB:CC:DD:EE:04", name: "AA-BB-CC-DD-EE-04" },
    { address: "AA:BB:CC:DD:EE:05", name: "00000000-0000-0000-0000-000000000000" }
  ])
  assert.deepEqual(lists.connected.map(Model.deviceLabel), ["Kuba Mali 2"])
  assert.deepEqual(lists.known.map(Model.deviceLabel), ["Pebble K380s"])
  assert.deepEqual(lists.discovered.map(Model.deviceLabel), ["TV da sala"])
})

test("a connected copy of a paired device wins over the known copy", () => {
  const lists = Model.deviceLists([
    { address: "AA:BB:CC:DD:EE:01", name: "Fone", paired: true, connected: false },
    { address: "aa:bb:cc:dd:ee:01", name: "Fone", paired: true, connected: true }
  ])
  assert.equal(lists.connected.length, 1)
  assert.equal(lists.known.length, 0)
})

test("deviceRow keeps only primitives", () => {
  const row = Model.deviceRow({
    address: "AA:BB:CC:DD:EE:01",
    deviceName: "Fone",
    connected: true,
    paired: true,
    batteryAvailable: true,
    battery: 0.735,
    someMethod: () => {}
  })
  assert.deepEqual(row, {
    address: "AA:BB:CC:DD:EE:01",
    name: "",
    deviceName: "Fone",
    connected: true,
    paired: true,
    bonded: false,
    trusted: false,
    state: -1,
    batteryAvailable: true,
    battery: 0.735,
    pairing: false
  })
  assert.equal(typeof row.someMethod, "undefined")
})

test("rowKey and pending maps normalize addresses", () => {
  const key = Model.rowKey({ address: "AA:BB:CC:DD:EE:01", name: "Fone" })
  assert.equal(key, "aa:bb:cc:dd:ee:01")
  const next = Model.withPendingAction({}, "AA:BB:CC:DD:EE:01", Model.pendingKindFor("connect"))
  assert.equal(Model.pendingAction(next, "aa:bb:cc:dd:ee:01"), "connecting")
  const cleared = Model.withPendingAction(next, "AA:BB:CC:DD:EE:01", "")
  assert.deepEqual(cleared, {})
})

test("cleanError strips ANSI, control bytes and caps length", () => {
  const raw = "\u001b[0;91mFailed\u001b[0m to pair:\n\tAuthenticationFailed\u0007"
  assert.equal(Model.cleanError(raw), "Failed to pair: AuthenticationFailed")
  const long = "x".repeat(400)
  const cleaned = Model.cleanError(long)
  assert.equal(cleaned.length, 240)
  assert.ok(cleaned.endsWith("…"))
  assert.equal(Model.cleanError(null), "")
})

test("cleanError keeps markup-shaped output as literal text", () => {
  const raw = "<img src=\"https://example.invalid/tracker\">"
  assert.equal(Model.cleanError(raw), raw)
})

test("errorHintKey maps common Bluetooth failures", () => {
  assert.equal(Model.errorHintKey("Failed to pair: org.bluez.Error.AuthenticationFailed"), "hint.pairingMode")
  assert.equal(Model.errorHintKey("br-connection-already-connected"), "hint.staleConnection")
  assert.equal(Model.errorHintKey("Organisation BlueZ reported: br-connection-page-timeout"), "hint.outOfRange")
  assert.equal(Model.errorHintKey("Operation already in progress (114)"), "hint.inProgress")
  assert.equal(Model.errorHintKey("Device 34:8E not found"), "hint.notFound")
  assert.equal(Model.errorHintKey("something unexpected"), "")
})

test("shouldAutoRecover matches stale-link pairing failures", () => {
  assert.equal(Model.shouldAutoRecover("Failed to pair: org.bluez.Error.AuthenticationFailed"), true)
  assert.equal(Model.shouldAutoRecover("br-connection-already-connected"), true)
  assert.equal(Model.shouldAutoRecover("ACL Connection Already Exists (0x0b)"), true)
  assert.equal(Model.shouldAutoRecover("Operation already in progress"), true)
  assert.equal(Model.shouldAutoRecover("Device not found"), false)
  assert.equal(Model.shouldAutoRecover(""), false)
})

test("parseRecoveryResult sanitizes recover.py output", () => {
  const result = Model.parseRecoveryResult(JSON.stringify({
    ok: true,
    reset: true,
    error: "",
    reconnected: [{ address: "d4:b3:35:93:e2:78", label: "Pebble K380s", error: "" }],
    failed: [{ address: "bad", label: "Mouse", error: "\u001b[0;91mtimeout\u001b[0m" }],
    target: { address: "34:8E:1C:23:89:D8", action: "pair", ok: true, label: "Kuba Mali 2", error: "" }
  }))
  assert.equal(result.ok, true)
  assert.equal(result.reset, true)
  assert.equal(result.reconnected[0].address, "D4:B3:35:93:E2:78")
  assert.equal(result.failed[0].address, "")
  assert.equal(result.failed[0].error, "timeout")
  assert.equal(result.target.action, "pair")
  assert.equal(result.target.label, "Kuba Mali 2")
})

test("parseRecoveryResult rejects malformed or non-object output", () => {
  assert.equal(Model.parseRecoveryResult("not json"), null)
  assert.equal(Model.parseRecoveryResult("[1,2,3]"), null)
  assert.equal(Model.parseRecoveryResult(""), null)
  assert.equal(Model.parseRecoveryResult('{"ok":false,"reset":false}').reset, false)
})

test("parseRecoveryResult carries the retry flag", () => {
  const result = Model.parseRecoveryResult(JSON.stringify({ event: "done", ok: true, reset: true, retry: true, target: null }))
  assert.equal(result.retry, true)
})

test("parseRecoveryEvent reads queue and item updates with sanitization", () => {
  const queue = Model.parseRecoveryEvent(JSON.stringify({
    event: "queue",
    items: [
      { id: "reconnect:AA:BB:CC:DD:EE:01", address: "aa:bb:cc:dd:ee:01", label: "Pebble K380s", kind: "reconnect", action: "", icon: "keyboard", state: "queued" },
      { id: "target", address: "34:8E:1C:23:89:D8", label: "Kuba Mali 2", kind: "target", action: "pair", icon: "headphones", state: "queued" }
    ]
  }))
  assert.equal(queue.event, "queue")
  assert.equal(queue.items[0].address, "AA:BB:CC:DD:EE:01")
  assert.equal(queue.items[0].icon, "keyboard")
  assert.equal(queue.items[1].kind, "target")

  const item = Model.parseRecoveryEvent(JSON.stringify({
    event: "item",
    id: "target",
    address: "34:8E:1C:23:89:D8",
    label: "<b>Kuba</b>",
    kind: "target",
    action: "pair",
    icon: "headphones",
    state: "connecting",
    attempt: 3,
    error: "\u001b[0;91mFailed\u001b[0m"
  }))
  assert.equal(item.event, "item")
  assert.equal(item.state, "connecting")
  assert.equal(item.attempt, 3)
  assert.equal(item.label, "<b>Kuba</b>")
  assert.equal(item.error, "Failed")

  const reset = Model.parseRecoveryEvent(JSON.stringify({ event: "reset", stage: "on", error: "" }))
  assert.deepEqual(reset, { event: "reset", stage: "on", error: "" })
  assert.deepEqual(Model.parseRecoveryEvent(JSON.stringify({ event: "done", ok: true })), { event: "done" })
})

test("parseRecoveryEvent rejects malformed input and caps queue size", () => {
  assert.equal(Model.parseRecoveryEvent("nope"), null)
  assert.equal(Model.parseRecoveryEvent(JSON.stringify({ event: "item", id: "bad id!", address: "AA:BB:CC:DD:EE:01" })), null)
  assert.equal(Model.parseRecoveryEvent(JSON.stringify({ event: "queue", items: [{ id: "bad id!", label: "x" }] })).items.length, 0)
  const many = Array.from({ length: 50 }, (_, i) => ({ id: `item-${i}`, address: "AA:BB:CC:DD:EE:01", label: "x" }))
  assert.equal(Model.parseRecoveryEvent(JSON.stringify({ event: "queue", items: many })).items.length, 32)
})

test("isAudioDevice is true when a pipewire sink matches the device", () => {
  const sink = { isSink: true, isStream: false, ready: true, name: "bluez_output.aa_bb", properties: { "api.bluez5.address": "AA:BB:CC:DD:EE:01" } }
  assert.equal(Model.isAudioDevice({ address: "AA:BB:CC:DD:EE:01", connected: true }, [sink]), true)
  assert.equal(Model.isAudioDevice({ address: "11:22:33:44:55:66", connected: true }, [sink]), false)
})

test("hasConnectedAudio is true if any connected device is audio", () => {
  const sink = { isSink: true, isStream: false, ready: true, name: "bluez_output.aa_bb", properties: { "api.bluez5.address": "AA:BB:CC:DD:EE:01" } }
  const devices = [
    { address: "AA:BB:CC:DD:EE:01", connected: true },
    { address: "99:99:99:99:99:99", connected: false }
  ]
  assert.equal(Model.hasConnectedAudio(devices, [sink]), true)
  assert.equal(Model.hasConnectedAudio([{ address: "99:99:99:99:99:99", connected: true }], [sink]), false)
})

test("audioCodecForDevice returns codec from sink properties", () => {
  const sink = { isSink: true, isStream: false, ready: true, name: "x", properties: { "api.bluez5.address": "AA:BB:CC:DD:EE:01", "media.codec": "aac" } }
  assert.equal(Model.audioCodecForDevice({ address: "AA:BB:CC:DD:EE:01" }, [sink]), "aac")
  const sink2 = { isSink: true, isStream: false, ready: true, name: "y", properties: { "api.bluez5.address": "AA:BB:CC:DD:EE:01", "bluez5.codec": "SBC" } }
  assert.equal(Model.audioCodecForDevice({ address: "AA:BB:CC:DD:EE:01" }, [sink2]), "SBC")
})

test("audioCodecForDevice returns empty when no codec property", () => {
  const sink = { isSink: true, isStream: false, ready: true, name: "x", properties: { "api.bluez5.address": "AA:BB:CC:DD:EE:01" } }
  assert.equal(Model.audioCodecForDevice({ address: "AA:BB:CC:DD:EE:01" }, [sink]), "")
  assert.equal(Model.audioCodecForDevice({ address: "11:22:33:44:55:66" }, [sink]), "")
})

test("parseRssiFromBluetoothctlInfo extracts RSSI", () => {
  const info = "Device AA:BB:CC:DD:EE:01\n\tName: Fone\n\tRSSI: -42\n\tConnected: yes\n"
  assert.equal(Model.parseRssiFromBluetoothctlInfo(info), -42)
  const info2 = "Device X\n\tRSSI: -55 dBm\n"
  assert.equal(Model.parseRssiFromBluetoothctlInfo(info2), -55)
  assert.equal(Model.parseRssiFromBluetoothctlInfo("no rssi here"), null)
  assert.equal(Model.parseRssiFromBluetoothctlInfo(null), null)
})

test("formatSignal formats rssi or returns empty", () => {
  assert.equal(Model.formatSignal(-42), "-42 dBm")
  assert.equal(Model.formatSignal(null), "")
  assert.equal(Model.formatSignal(undefined), "")
})

test("bluetoothSinkMatches finds the matching pipewire sink", () => {
  const sink = {
    isSink: true,
    isStream: false,
    ready: true,
    name: "bluez_output.34_8E_1C_23_89_D8.1",
    properties: { "api.bluez5.address": "34:8E:1C:23:89:D8" }
  }
  assert.equal(Model.bluetoothSinkMatches(sink, { address: "34:8E:1C:23:89:D8", name: "Kuba Mali 2" }), true)
  assert.equal(Model.bluetoothSinkMatches(sink, { address: "11:22:33:44:55:66", name: "Outro" }), false)
  assert.equal(Model.bluetoothSinkMatches({ ...sink, isStream: true }, { address: "34:8E:1C:23:89:D8" }), false)
})

test("all i18n catalogs share the English key set", () => {
  const en = JSON.parse(fs.readFileSync(path.join(root, "i18n/en.json"), "utf8"))
  for (const locale of ["pt-BR", "pt"]) {
    const catalog = JSON.parse(fs.readFileSync(path.join(root, `i18n/${locale}.json`), "utf8"))
    assert.deepEqual(Object.keys(catalog).sort(), Object.keys(en).sort(), `${locale} keys`)
    for (const [key, value] of Object.entries(catalog)) {
      if (typeof value === "object") {
        assert.ok(value.other, `${locale}/${key} has plural "other"`)
        assert.equal(typeof value.other, "string")
      } else {
        assert.equal(typeof value, "string", `${locale}/${key}`)
      }
    }
  }
})
