// Pure helpers behind the Dente Azul Bluetooth panel.
// Kept free of QML types so they can be tested with Node (tests/model.test.cjs).

function toArray(values) {
  if (!values) return []
  if (Array.isArray(values)) return values.slice()

  var length = Number(values.length || 0)
  if (!isFinite(length) || length <= 0) return []

  var list = []
  for (var i = 0; i < length; i++) list.push(values[i])
  return list
}

function deviceLabel(device) {
  if (!device) return ""
  return String(device.deviceName || device.name || "").trim()
}

function isUuidLike(value) {
  var text = String(value || "").trim()
  if (text === "") return false
  return /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(text)
    || /^[0-9a-f]{32}$/i.test(text)
    || /^0x[0-9a-f]{4,32}$/i.test(text)
}

function isAddressLike(value) {
  var text = String(value || "").trim()
  return /^([0-9a-f]{2}[:-]){5}[0-9a-f]{2}$/i.test(text)
}

function normalizedAddress(value) {
  return String(value || "").trim().toLowerCase().replace(/[^0-9a-f]/g, "")
}

function hasHumanName(device) {
  var label = deviceLabel(device)
  return label !== "" && !isUuidLike(label) && !isAddressLike(label)
}

function rowKey(device) {
  if (!device) return ""
  var address = String(device.address || "").trim().toLowerCase()
  return address !== "" ? address : deviceLabel(device).toLowerCase()
}

// Primitives-only projection of a BlueZ device. Delegates must not hold live
// Device wrapper objects: BlueZ churn can destroy them while a delegate is
// still incubating. Actions resolve the fresh device from root by address.
function deviceRow(d) {
  if (!d) return null
  return {
    address: d.address || "",
    name: d.name || "",
    deviceName: d.deviceName || "",
    connected: !!d.connected,
    paired: !!d.paired,
    bonded: !!d.bonded,
    trusted: !!d.trusted,
    state: d.state !== undefined ? d.state : -1,
    batteryAvailable: !!d.batteryAvailable,
    battery: d.battery !== undefined ? d.battery : 0,
    pairing: !!d.pairing
  }
}

function rows(devices) {
  var list = toArray(devices)
  var out = []
  for (var i = 0; i < list.length; i++) {
    var row = deviceRow(list[i])
    if (row) out.push(row)
  }
  return out
}

function deviceLists(devices) {
  var values = toArray(devices)
  var connected = []
  var known = []
  var discovered = []

  var unique = new Map()
  for (var i = 0; i < values.length; i++) {
    var d = values[i]
    if (!d || !hasHumanName(d)) continue
    var key = rowKey(d) || d
    var priority = d.connected ? 2 : d.paired || d.bonded || d.trusted ? 1 : 0
    var previous = unique.get(key)
    if (!previous || priority > previous.priority) unique.set(key, { device: d, priority: priority })
  }

  unique.forEach(function (entry) {
    if (entry.priority === 2) connected.push(entry.device)
    else if (entry.priority === 1) known.push(entry.device)
    else discovered.push(entry.device)
  })

  return {
    connected: sortedByLabel(connected),
    known: sortedByLabel(known),
    discovered: sortedByLabel(discovered)
  }
}

function sortedByLabel(devices) {
  var list = toArray(devices)
  list.sort(function (a, b) { return deviceLabel(a).localeCompare(deviceLabel(b)) })
  return list
}

function cloneMap(map) {
  var next = ({})
  for (var key in map || {}) next[key] = map[key]
  return next
}

function pendingAction(actions, address) {
  return address && actions && actions[address] ? actions[address] : ""
}

function pendingKindFor(action) {
  if (action === "connect") return "connecting"
  if (action === "pair") return "pairing"
  if (action === "disconnect") return "disconnecting"
  if (action === "forget") return "forgetting"
  return ""
}

function withPendingAction(actions, address, kind) {
  var next = cloneMap(actions)
  var key = String(address || "").toLowerCase()
  if (!key) return next
  if (kind) next[key] = kind
  else delete next[key]
  return next
}

// Command output is untrusted text: strip terminal colour sequences and
// control bytes, collapse whitespace, and cap the length before showing it.
function cleanError(raw) {
  var text = String(raw || "")
  text = text.replace(/\x1b\[[0-9;?]*[ -/]*[@-~]/g, "")
  text = text.replace(/[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]/g, " ")
  text = text.replace(/\s+/g, " ").trim()
  if (text.length > 240) text = text.slice(0, 239) + "…"
  return text
}

function errorHintKey(message) {
  var text = String(message || "")
  if (/AuthenticationFailed|Authentication failed|Auth failed/i.test(text)) {
    return "hint.pairingMode"
  }
  if (/already-connected|Already Connected|ACL Connection Already Exists/i.test(text)) {
    return "hint.staleConnection"
  }
  if (/not available|Page Timeout|Connection timed out|Host is down|page-timeout/i.test(text)) {
    return "hint.outOfRange"
  }
  if (/Operation already in progress|In Progress/i.test(text)) {
    return "hint.inProgress"
  }
  if (/not found|No such device/i.test(text)) {
    return "hint.notFound"
  }
  if (/Blocked|blocked/i.test(text)) {
    return "hint.blocked"
  }
  return ""
}

// Connection failures that usually mean a stale controller link rather than a
// user mistake: retrying after an adapter reset is the automatic default.
function shouldAutoRecover(message) {
  var text = String(message || "")
  return /AuthenticationFailed|Authentication failed|already-connected|Already Connected|ACL Connection Already Exists|Operation already in progress/i.test(text)
}

function recoveryEntries(items) {
  if (!Array.isArray(items)) return []
  var out = []
  for (var i = 0; i < items.length && i < 64; i++) {
    var item = items[i]
    if (!item || typeof item !== "object") continue
    var address = isAddressLike(item.address) ? String(item.address).toUpperCase() : ""
    var label = cleanError(item.label || "") || address
    if (!address && !label) continue
    out.push({ address: address, label: label, error: cleanError(item.error || "") })
  }
  return out
}

// Parse and sanitize the JSON line printed by recover.py.
function parseRecoveryResult(raw) {
  var lines = String(raw || "").trim().split("\n")
  if (lines.length === 0) return null
  var last = lines[lines.length - 1].trim()
  if (last === "") return null
  var data
  try {
    data = JSON.parse(last)
  } catch (e) {
    return null
  }
  if (!data || typeof data !== "object" || Array.isArray(data)) return null

  var target = null
  if (data.target && typeof data.target === "object" && !Array.isArray(data.target)) {
    var action = data.target.action === "pair" ? "pair" : (data.target.action === "connect" ? "connect" : "")
    target = {
      address: isAddressLike(data.target.address) ? String(data.target.address).toUpperCase() : "",
      action: action,
      ok: data.target.ok === true,
      label: cleanError(data.target.label || ""),
      error: cleanError(data.target.error || "")
    }
  }

  return {
    ok: data.ok === true,
    reset: data.reset === true,
    retry: data.retry === true,
    error: cleanError(data.error || ""),
    reconnected: recoveryEntries(data.reconnected),
    failed: recoveryEntries(data.failed),
    target: target
  }
}

function sanitizeRecoveryItem(item) {
  if (!item || typeof item !== "object" || Array.isArray(item)) return null
  var id = String(item.id || "").trim()
  if (!/^[A-Za-z0-9:._-]{1,80}$/.test(id)) return null
  var address = isAddressLike(item.address) ? String(item.address).toUpperCase() : ""
  var label = cleanError(item.label || "") || address
  if (!address && !label) return null
  var kind = item.kind === "target" ? "target" : "reconnect"
  var action = item.action === "pair" || item.action === "connect" ? item.action : ""
  var icon = ["keyboard", "mouse", "headphones", "bluetooth"].indexOf(item.icon) >= 0 ? item.icon : "bluetooth"
  var state = ["queued", "connecting", "pairing", "done", "failed"].indexOf(item.state) >= 0 ? item.state : "queued"
  var attempt = Number(item.attempt)
  if (!isFinite(attempt) || attempt < 0 || attempt > 9999) attempt = 0
  return {
    id: id,
    address: address,
    label: label,
    kind: kind,
    action: action,
    icon: icon,
    state: state,
    attempt: Math.floor(attempt),
    error: cleanError(item.error || "")
  }
}

// Parse one newline-delimited JSON event printed by recover.py.
function parseRecoveryEvent(raw) {
  var line = String(raw || "").trim()
  if (!line) return null
  var data
  try {
    data = JSON.parse(line)
  } catch (e) {
    return null
  }
  if (!data || typeof data !== "object" || Array.isArray(data)) return null
  var event = String(data.event || "")

  if (event === "queue") {
    var items = []
    if (Array.isArray(data.items)) {
      for (var i = 0; i < data.items.length && i < 32; i++) {
        var entry = sanitizeRecoveryItem(data.items[i])
        if (entry) items.push(entry)
      }
    }
    return { event: "queue", items: items }
  }
  if (event === "item") {
    var item = sanitizeRecoveryItem(data)
    if (!item) return null
    item.event = "item"
    return item
  }
  if (event === "reset") {
    var stage = ["off", "on", "done", "failed"].indexOf(data.stage) >= 0 ? data.stage : ""
    return { event: "reset", stage: stage, error: cleanError(data.error || "") }
  }
  if (event === "done") return { event: "done" }
  return null
}

function nodeProps(node) {
  return node && node.ready && node.properties ? node.properties : {}
}

function nodeText(node) {
  var props = nodeProps(node)
  return [
    node ? node.name : "",
    node ? node.description : "",
    node ? node.nickname : "",
    node ? node.nick : "",
    props["node.name"],
    props["node.description"],
    props["node.nick"],
    props["device.name"],
    props["device.description"],
    props["device.product.name"],
    props["device.alias"],
    props["device.string"],
    props["api.bluez5.address"],
    props["bluez5.address"],
    props["media.name"]
  ].join(" ").toLowerCase()
}

function parseRssiFromBluetoothctlInfo(raw) {
  var text = String(raw || "")
  var m = text.match(/RSSI:\s*(-?\d+)/i)
  if (!m) return null
  var n = Number(m[1])
  return isFinite(n) ? n : null
}

function formatSignal(rssi) {
  if (rssi === null || rssi === undefined) return ""
  var n = Number(rssi)
  if (!isFinite(n)) return ""
  return Math.round(n) + " dBm"
}

function bluetoothSinkMatches(node, device) {
  if (!node || !node.isSink || node.isStream || !device) return false

  var address = normalizedAddress(device.address)
  var text = nodeText(node)
  if (address !== "" && normalizedAddress(text).indexOf(address) !== -1) return true

  var label = deviceLabel(device).toLowerCase()
  return label !== "" && text.indexOf(label) !== -1
}

function audioCodecForDevice(device, nodes) {
  var list = toArray(nodes)
  for (var i = 0; i < list.length; i++) {
    var node = list[i]
    if (!bluetoothSinkMatches(node, device)) continue
    var props = nodeProps(node)
    var codec = props["api.bluez5.codec"] || props["media.codec"] || props["bluez5.codec"] || props["bluez.codec"] || ""
    codec = String(codec).trim()
    if (codec !== "") return codec
  }
  return ""
}

function isAudioDevice(device, nodes) {
  if (!device || !device.connected) return false
  var list = toArray(nodes)
  for (var i = 0; i < list.length; i++) {
    if (bluetoothSinkMatches(list[i], device)) return true
  }
  return false
}

function hasConnectedAudio(devices, nodes) {
  var list = toArray(devices)
  for (var i = 0; i < list.length; i++) {
    var d = list[i]
    if (d && d.connected && isAudioDevice(d, nodes)) return true
  }
  return false
}

if (typeof module !== "undefined") {
  module.exports = {
    toArray: toArray,
    deviceLabel: deviceLabel,
    isUuidLike: isUuidLike,
    isAddressLike: isAddressLike,
    normalizedAddress: normalizedAddress,
    hasHumanName: hasHumanName,
    rowKey: rowKey,
    deviceRow: deviceRow,
    rows: rows,
    deviceLists: deviceLists,
    sortedByLabel: sortedByLabel,
    cloneMap: cloneMap,
    pendingAction: pendingAction,
    pendingKindFor: pendingKindFor,
    withPendingAction: withPendingAction,
    cleanError: cleanError,
    errorHintKey: errorHintKey,
    shouldAutoRecover: shouldAutoRecover,
    parseRecoveryResult: parseRecoveryResult,
    sanitizeRecoveryItem: sanitizeRecoveryItem,
    parseRecoveryEvent: parseRecoveryEvent,
    nodeProps: nodeProps,
    nodeText: nodeText,
    bluetoothSinkMatches: bluetoothSinkMatches,
    isAudioDevice: isAudioDevice,
    hasConnectedAudio: hasConnectedAudio,
    audioCodecForDevice: audioCodecForDevice,
    parseRssiFromBluetoothctlInfo: parseRssiFromBluetoothctlInfo,
    formatSignal: formatSignal
  }
}
