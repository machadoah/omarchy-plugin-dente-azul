import QtQuick
import QtQuick.Controls
import Quickshell
import Quickshell.Io
import Quickshell.Bluetooth
import Quickshell.Services.Pipewire
import qs.Ui
import qs.Commons
import qs.Commons as Commons
import "Model.js" as Model

// Dente Azul — a Bluetooth control center for the Omarchy bar.
// Everything here goes through the stock `omarchy-bluetooth` CLI so it behaves
// the same as the terminal, but unlike fire-and-forget calls the panel listens
// for the exit status and shows what failed and how to fix it.
Panel {
  id: root
  moduleName: "io.github.machadoah.omarchy-plugin-dente-azul"
  ipcTarget: "io.github.machadoah.omarchy-plugin-dente-azul"

  readonly property string pluginDir: decodeURIComponent(String(Qt.resolvedUrl(".")).replace(/^file:\/\//, "")).replace(/\/$/, "")

  Commons.Translations { id: i18n; directory: Qt.resolvedUrl("i18n") }
  readonly property var tr: i18n

  // Version shown in the panel footer, read from the plugin manifest so it
  // stays in sync with the released version.
  property string version: "1.0.0"

  FileView {
    id: manifestFile
    path: root.pluginDir + "/manifest.json"
    watchChanges: true
    printErrors: false
    onLoaded: {
      var parsedVersion = ""
      try {
        var parsed = JSON.parse(text())
        if (parsed && typeof parsed.version === "string") parsedVersion = parsed.version.trim()
      } catch (e) {
        parsedVersion = ""
      }
      if (/^[0-9A-Za-z._+-]{1,24}$/.test(parsedVersion)) root.version = parsedVersion
    }
    onFileChanged: reload()
  }

  readonly property var adapter: Bluetooth.defaultAdapter
  readonly property var devices: Bluetooth.devices ? Bluetooth.devices.values : []
  readonly property var groups: Model.deviceLists(devices)
  readonly property var connectedDevices: groups.connected || []
  readonly property var knownDevices: groups.known || []
  readonly property var discoveredDevices: groups.discovered || []

  readonly property var connectedRows: Model.rows(connectedDevices)
  readonly property var knownRows: Model.rows(knownDevices)
  readonly property var discoveredRows: Model.rows(discoveredDevices)

  readonly property var pipewireNodes: Pipewire.nodes ? Pipewire.nodes.values : []
  readonly property bool audioConnected: Model.hasConnectedAudio(connectedDevices, pipewireNodes)

  property var rssiCache: ({})

  // Address -> "connecting" | "pairing" | "disconnecting" | "forgetting".
  property var pendingActions: ({})
  // Live recovery queue shown while the adapter is being restarted and its
  // devices are reconnected one by one.
  property var recoveryItems: []

  // Flattened device order for keyboard navigation.
  readonly property var cursorKeys: {
    var keys = []
    var k, i
    for (i = 0; i < connectedRows.length; i++) keys.push(Model.rowKey(connectedRows[i]))
    for (i = 0; i < knownRows.length; i++) keys.push(Model.rowKey(knownRows[i]))
    if (adapter && adapter.discovering) {
      for (i = 0; i < discoveredRows.length; i++) keys.push(Model.rowKey(discoveredRows[i]))
    }
    return keys
  }

  property string selectedKey: ""
  property bool cursorActive: false
  // { kind: "ok" | "error" | "warn", text, hint }
  property var feedback: null
  property bool confirmPowerOff: false
  property bool confirmReset: false
  property string armedForgetKey: ""
  // Throttle automatic adapter recovery so a genuine pairing-mode failure does
  // not power-cycle the radio on every repeated click.
  property double lastRecoveryAt: 0

  // Discovery ownership: set when this panel starts discovery (or opens onto a
  // session already running) and settled once BlueZ confirms it stopped.
  property bool owesDiscoveryStop: false

  // WirePlumber default sink switch after a headset connects.
  property string pendingAudioAddress: ""
  property int pendingAudioAttempts: 0

  readonly property color hoverFill: bar
    ? Style.hoverFillFor(bar.foreground, Commons.Color.accent)
    : "transparent"
  readonly property color selectedFill: bar
    ? Style.selectedFillFor(bar.foreground, Commons.Color.accent)
    : "transparent"
  readonly property color errorColor: bar ? bar.urgent : Commons.Color.accent

  readonly property bool busy: actionProcess.running || powerProcess.running || recoverProcess.running

  readonly property string icon: {
    if (!adapter) return ""
    if (!adapter.enabled) return "󰂲"
    if (connectedDevices.length > 0) return "󰂱"
    return "󰂯"
  }

  readonly property string tooltipText: {
    if (!adapter) return root.tr.t("subtitle.noAdapter")
    if (!adapter.enabled) return root.tr.t("tooltip.off")
    if (connectedDevices.length > 0)
      return root.tr.tn("tooltip.connected", connectedDevices.length).arg(Commons.I18n.formatNumber(connectedDevices.length))
    return root.tr.t("tooltip.on")
  }

  readonly property string subtitle: {
    if (!adapter) return root.tr.t("subtitle.noAdapter")
    if (!adapter.enabled) return root.tr.t("subtitle.off")
    if (connectedDevices.length > 0)
      return root.tr.tn("subtitle.connected", connectedDevices.length).arg(Commons.I18n.formatNumber(connectedDevices.length))
    return root.tr.t("subtitle.on")
  }

  // Decorative rotating phrases under the live status, like the stock widget.
  property int phraseIndex: 0
  readonly property var phraseKeys: ["phrase.1", "phrase.2", "phrase.3", "phrase.4", "phrase.5", "phrase.6", "phrase.7", "phrase.8"]
  readonly property string activePhrase: root.tr.t(root.phraseKeys[root.phraseIndex % root.phraseKeys.length])
  readonly property bool rotatingPhrases: adapter !== null && adapter.enabled

  readonly property bool showDiscovered: discoveredRows.length > 0 && adapter !== null && adapter.discovering
  readonly property bool isEmpty: connectedRows.length === 0 && knownRows.length === 0 && !showDiscovered

  function pendingAction(address) {
    return Model.pendingAction(pendingActions, String(address || "").toLowerCase())
  }

  function findDevice(predicate) {
    for (var i = 0; i < devices.length; i++) {
      if (devices[i] && predicate(devices[i])) return devices[i]
    }
    return null
  }

  function rawDevice(address) {
    var target = String(address || "").toLowerCase()
    if (!target) return null
    return findDevice(function(d) { return String(d.address || "").toLowerCase() === target })
  }

  function rawDeviceByKey(key) {
    var target = String(key || "").toLowerCase()
    if (!target) return null
    return findDevice(function(d) {
      return Model.rowKey(d) === target || String(d.address || "").toLowerCase() === target
    })
  }

  function displayName(dev) {
    if (!dev) return ""
    return Model.deviceLabel(dev) || String(dev.address || "")
  }

  function deviceInfoText(address) {
    var dev = null
    for (var i = 0; i < connectedDevices.length; i++) {
      if (String(connectedDevices[i].address || "").toLowerCase() === String(address || "").toLowerCase()) { dev = connectedDevices[i]; break }
    }
    if (!dev) return ""
    var parts = []
    var codec = Model.audioCodecForDevice(dev, pipewireNodes)
    if (codec !== "") parts.push(root.tr.t("device.codec").arg(codec))
    var rssi = rssiCache[String(address || "").toLowerCase()]
    var signal = Model.formatSignal(rssi)
    if (signal !== "") parts.push(root.tr.t("device.signal").arg(signal))
    return parts.join(" · ")
  }

  function setFeedback(kind, text, hint) {
    feedback = { kind: kind, text: String(text || ""), hint: String(hint || "") }
    feedbackTimer.stop()
    if (kind === "ok") feedbackTimer.restart()
  }

  function successText(action, name) {
    if (action === "connect") return root.tr.t("success.connected").arg(name)
    if (action === "disconnect") return root.tr.t("success.disconnected").arg(name)
    if (action === "pair") return root.tr.t("success.paired").arg(name)
    if (action === "forget") return root.tr.t("success.forgotten").arg(name)
    return ""
  }

  function failureText(verbKey, raw) {
    var message = Model.cleanError(raw)
    var verb = root.tr.t(verbKey)
    var text = message !== ""
      ? root.tr.t("failedWith").arg(verb).arg(message)
      : root.tr.t("failed").arg(verb)
    var hintKey = Model.errorHintKey(message)
    return { text: text, hint: hintKey !== "" ? root.tr.t(hintKey) : "" }
  }

  function runDeviceAction(action, address, name) {
    if (!address || busy) return
    var key = String(address).toLowerCase()
    feedback = null
    pendingActions = Model.withPendingAction(pendingActions, key, Model.pendingKindFor(action))
    actionProcess.action = action
    actionProcess.address = key
    actionProcess.deviceName = name || address
    actionProcess.command = ["omarchy-bluetooth", action, "--", address]
    actionProcess.running = true
  }

  function activateRow(key, sectionName) {
    if (busy) return
    var dev = rawDeviceByKey(key)
    if (!dev) return
    var name = displayName(dev)
    if (dev.connected) {
      runDeviceAction("disconnect", dev.address, name)
    } else if (dev.paired || dev.bonded || dev.trusted) {
      runDeviceAction("connect", dev.address, name)
    } else {
      runDeviceAction("pair", dev.address, name)
    }
  }

  function requestForget(address) {
    if (busy) return
    var dev = rawDevice(address)
    if (!dev) return
    var key = Model.rowKey(dev)
    var name = displayName(dev)
    if (armedForgetKey !== key) {
      armedForgetKey = key
      forgetConfirmTimer.restart()
      setFeedback("warn", root.tr.t("forgetConfirm").arg(name))
      return
    }
    armedForgetKey = ""
    forgetConfirmTimer.stop()
    runDeviceAction("forget", dev.address, name)
  }

  function focusRow(key) {
    if (!key) return
    cursorActive = true
    selectedKey = key
  }

  function moveCursor(delta) {
    var keys = cursorKeys
    if (keys.length === 0) return
    cursorActive = true
    var index = keys.indexOf(selectedKey)
    if (index === -1) index = delta > 0 ? 0 : keys.length - 1
    else index = Math.max(0, Math.min(keys.length - 1, index + delta))
    selectedKey = keys[index]
  }

  function activateSelected() {
    if (!cursorActive) return
    var dev = rawDeviceByKey(selectedKey)
    if (!dev) return
    activateRow(Model.rowKey(dev), dev.connected ? "connected" : (dev.paired || dev.bonded || dev.trusted ? "known" : "discovered"))
  }

  function deleteSelected() {
    if (!cursorActive) return
    var dev = rawDeviceByKey(selectedKey)
    if (!dev) return
    if (dev.connected || dev.paired || dev.bonded || dev.trusted) requestForget(dev.address)
  }

  function startScan() {
    if (!adapter || !adapter.enabled) return
    owesDiscoveryStop = true
    adapter.discovering = true
  }

  function requestPowerToggle() {
    if (!adapter || powerProcess.running) return
    if (adapter.enabled) {
      if (!confirmPowerOff) {
        confirmPowerOff = true
        confirmPowerTimer.restart()
        setFeedback("warn", root.tr.tn("power.offConfirm", connectedDevices.length).arg(Commons.I18n.formatNumber(connectedDevices.length)))
        return
      }
      confirmPowerOff = false
      confirmPowerTimer.stop()
      runPower("off")
    } else {
      confirmPowerOff = false
      runPower("on")
    }
  }

  function runPower(direction) {
    if (!adapter || powerProcess.running) return
    feedback = null
    powerProcess.pendingDirection = direction
    powerProcess.command = ["omarchy-bluetooth", direction]
    powerProcess.running = true
  }

  function requestAdapterReset() {
    if (busy) return
    if (!confirmReset) {
      confirmReset = true
      resetConfirmTimer.restart()
      setFeedback("warn", root.tr.t("reset.confirm"))
      return
    }
    confirmReset = false
    resetConfirmTimer.stop()
    startRecovery("", "", "")
  }

  // Power-cycle the adapter, reconnect everything that was connected before
  // through a sequential queue, and optionally retry the target action once
  // the radio is clean again.
  function startRecovery(address, action, name) {
    if (recoverProcess.running) return
    lastRecoveryAt = Date.now()
    confirmReset = false
    resetConfirmTimer.stop()
    recoveryItems = []
    recoverProcess.handled = false
    recoverProcess.retryMode = false
    recoverProcess.retryLabel = ""
    recoverProcess.retryKind = ""
    feedback = { kind: "warn", text: root.tr.t("recover.starting"), hint: "" }
    if (address) {
      pendingActions = Model.withPendingAction(pendingActions, address, "recovering")
    }
    recoverProcess.targetAddress = address || ""
    recoverProcess.targetAction = action || ""
    recoverProcess.targetName = name || ""
    var args = ["python3", "-I", root.pluginDir + "/recover.py"]
    if (address && (action === "pair" || action === "connect")) {
      args.push("--target")
      args.push(String(address))
      args.push("--action")
      args.push(String(action))
    }
    recoverProcess.command = args
    recoverProcess.running = true
  }

  function retryRecoveryItem(item) {
    if (!item || recoverProcess.running) return
    recoverProcess.handled = false
    recoverProcess.retryMode = true
    recoverProcess.retryLabel = item.label || item.address
    recoverProcess.retryKind = item.kind
    updateRecoveryItem({
      id: item.id,
      state: item.kind === "target" ? (item.action === "pair" ? "pairing" : "connecting") : "connecting",
      error: "",
      attempt: 0
    })
    feedback = { kind: "warn", text: root.tr.t(item.kind === "target" ? "recover.retryingTarget" : "recover.retrying"), hint: "" }
    var args = [
      "python3", "-I", root.pluginDir + "/recover.py",
      "--retry-kind", item.kind,
      "--address", item.address,
      "--label", item.label || item.address,
      "--id", item.id
    ]
    if (item.kind === "target") {
      args.push("--action", item.action || "connect")
    }
    recoverProcess.command = args
    recoverProcess.running = true
  }

  function updateRecoveryItem(patch) {
    if (!patch || !patch.id) return
    var items = recoveryItems
    var next = []
    var found = false
    for (var i = 0; i < items.length; i++) {
      var item = items[i]
      if (item.id === patch.id) {
        found = true
        next.push(Object.assign({}, item, {
          address: patch.address ? patch.address : item.address,
          label: patch.label ? patch.label : item.label,
          kind: patch.kind ? patch.kind : item.kind,
          action: patch.action !== undefined ? patch.action : item.action,
          icon: patch.icon ? patch.icon : item.icon,
          state: patch.state ? patch.state : item.state,
          attempt: patch.attempt !== undefined ? patch.attempt : item.attempt,
          error: patch.error !== undefined ? patch.error : item.error
        }))
      } else {
        next.push(item)
      }
    }
    if (!found && patch.id !== "queue") {
      var entry = Model.sanitizeRecoveryItem(patch)
      if (entry) next.push(entry)
    }
    recoveryItems = next
  }

  function handleRecoveryEvent(line) {
    var event = Model.parseRecoveryEvent(line)
    if (!event) return
    if (event.event === "queue") {
      recoveryItems = event.items
      return
    }
    if (event.event === "item") {
      updateRecoveryItem(event)
      return
    }
    if (event.event === "reset") {
      if (event.stage === "off") {
        feedback = { kind: "warn", text: root.tr.t("recover.restarting"), hint: "" }
      } else if (event.stage === "on") {
        feedback = { kind: "warn", text: root.tr.t("recover.poweringOn"), hint: "" }
      }
      return
    }
    if (event.event === "done") {
      var result = Model.parseRecoveryResult(line)
      if (!result) return
      recoverProcess.handled = true
      if (result.retry) {
        finishRetry(result, recoverProcess.retryLabel, recoverProcess.retryKind)
      } else {
        finishRecovery(result, recoverProcess.targetName)
      }
    }
  }

  function finishRetry(result, fallbackLabel, fallbackKind) {
    if (result.target) {
      var targetName = result.target.label || fallbackLabel || result.target.address
      if (result.target.ok) {
        root.setFeedback("ok", root.successText(result.target.action, targetName), "")
      } else {
        var targetFailure = root.failureText("verb." + result.target.action, result.target.error)
        root.setFeedback("error", targetFailure.text, targetFailure.hint)
      }
      return
    }
    if (result.ok) {
      var okName = (result.reconnected.length > 0 && result.reconnected[0].label) || fallbackLabel || ""
      root.setFeedback("ok", root.tr.t("recover.retryDone").arg(okName), "")
      return
    }
    var errorText = result.failed.length > 0 && result.failed[0].error ? result.failed[0].error : result.error
    var retryFailure = root.failureText("verb.reconnect", errorText)
    root.setFeedback("error", retryFailure.text, retryFailure.hint)
  }

  function failActiveRecoveryItems(message) {
    var items = recoveryItems
    var next = []
    var changed = false
    for (var i = 0; i < items.length; i++) {
      var item = items[i]
      if (item.state === "queued" || item.state === "connecting" || item.state === "pairing") {
        changed = true
        next.push(Object.assign({}, item, { state: "failed", error: message || "" }))
      } else {
        next.push(item)
      }
    }
    if (changed) recoveryItems = next
  }

  function finishRecovery(result, fallbackName) {
    if (!result || !result.reset) {
      var errText = result && result.error ? result.error : ""
      var msg = errText !== ""
        ? root.tr.t("recover.resetFailed").arg(errText)
        : root.tr.t("recover.resetFailedNoMsg")
      root.setFeedback("error", msg, "")
      return
    }

    var reconnectedNames = []
    var failedNames = []
    var i
    for (i = 0; i < result.reconnected.length; i++) {
      reconnectedNames.push(result.reconnected[i].label || result.reconnected[i].address)
    }
    for (i = 0; i < result.failed.length; i++) {
      failedNames.push(result.failed[i].label || result.failed[i].address)
    }

    var hints = []
    if (reconnectedNames.length > 0) {
      hints.push(root.tr.tn("recover.reconnected", reconnectedNames.length).arg(reconnectedNames.join(", ")))
    }
    if (failedNames.length > 0) {
      hints.push(root.tr.tn("recover.notReconnected", failedNames.length).arg(failedNames.join(", ")))
    }
    var hint = hints.join(" · ")

    var target = result.target
    if (target) {
      var name = target.label || fallbackName || target.address
      if (target.ok) {
        root.setFeedback("ok", root.successText(target.action, name), hint)
      } else {
        var failure = root.failureText("verb." + target.action, target.error)
        var combinedHint = failure.hint !== ""
          ? (hint !== "" ? failure.hint + " · " + hint : failure.hint)
          : hint
        root.setFeedback("error", failure.text, combinedHint)
      }
      return
    }

    if (result.ok) root.setFeedback("ok", root.tr.t("recover.done"), hint)
    else root.setFeedback("error", root.tr.t("recover.resetFailedNoMsg"), hint)
  }

  function scheduleAudioSwitch(address) {
    pendingAudioAddress = String(address || "").toLowerCase()
    pendingAudioAttempts = 0
    if (pendingAudioAddress === "") return
    audioSwitchTimer.restart()
  }

  function switchPendingAudioOutput() {
    if (!pendingAudioAddress) return
    var dev = rawDevice(pendingAudioAddress) || { address: pendingAudioAddress, name: "" }
    var nodes = Pipewire.nodes ? Pipewire.nodes.values : []
    var sink = null
    for (var i = 0; i < nodes.length; i++) {
      if (nodes[i] && nodes[i].isSink && !nodes[i].isStream && Model.bluetoothSinkMatches(nodes[i], dev)) {
        sink = nodes[i]
        break
      }
    }
    if (sink) {
      Pipewire.preferredDefaultAudioSink = sink
      if (sink.id !== undefined && sink.name) {
        Quickshell.execDetached(["omarchy-audio-output-set-default", String(sink.id), String(sink.name)])
      }
      pendingAudioAddress = ""
      audioSwitchTimer.stop()
      return
    }
    pendingAudioAttempts += 1
    if (pendingAudioAttempts >= 10) {
      pendingAudioAddress = ""
      return
    }
    audioSwitchTimer.restart()
  }

  function openSibling() {
    if (!bar || typeof bar.moduleWidgets !== "function") return null
    var items = bar.moduleWidgets(moduleName)
    for (var i = 0; i < items.length; i++) {
      if (items[i] && items[i] !== root && items[i].opened === true) return items[i]
    }
    return null
  }

  onAudioConnectedChanged: {
    if (audioConnected && adapter !== null && adapter.discovering && owesDiscoveryStop) {
      adapter.discovering = false
    }
  }

  onOpenedChanged: {
    if (opened) {
      if (adapter !== null && adapter.discovering) owesDiscoveryStop = true
      selectedKey = ""
      cursorActive = false
      confirmPowerOff = false
      confirmReset = false
      armedForgetKey = ""
      feedback = null
      if (!recoverProcess.running) recoveryItems = []
    } else {
      confirmPowerOff = false
      confirmReset = false
      armedForgetKey = ""
    }
  }

  visible: adapter !== null
  implicitWidth: button.implicitWidth
  implicitHeight: button.implicitHeight

  // While the panel is open, keep an enabled adapter scanning.
  Timer {
    id: discoveryRetry
    interval: 1000
    repeat: true
    triggeredOnStart: true
    running: root.opened && root.adapter !== null && root.adapter.enabled && !root.adapter.discovering && !root.audioConnected
    onTriggered: {
      root.owesDiscoveryStop = true
      root.adapter.discovering = true
    }
  }

  // Stop discovery when the panel closes, without leaking the session.
  Timer {
    id: discoveryStop
    interval: 1000
    repeat: true
    property int attempts: 0
    running: !root.opened && root.owesDiscoveryStop && root.adapter !== null && root.adapter.discovering === true
    onRunningChanged: if (running) attempts = 0
    onTriggered: {
      var sibling = root.openSibling()
      if (sibling) {
        sibling.owesDiscoveryStop = true
        root.owesDiscoveryStop = false
        return
      }
      attempts += 1
      if (attempts > 3) { root.owesDiscoveryStop = false; return }
      root.adapter.discovering = false
    }
  }

  Connections {
    target: root.adapter
    function onDiscoveringChanged() {
      if (root.adapter && !root.adapter.discovering) root.owesDiscoveryStop = false
    }
  }

  Component.onDestruction: {
    if (!owesDiscoveryStop) return
    var items = bar && typeof bar.moduleWidgets === "function" ? bar.moduleWidgets(moduleName) : []
    for (var i = 0; i < items.length; i++) {
      if (items[i] && items[i] !== root) { items[i].owesDiscoveryStop = true; return }
    }
    if (adapter !== null && adapter.discovering) adapter.discovering = false
  }

  Timer {
    id: confirmPowerTimer
    interval: 4000
    repeat: false
    onTriggered: root.confirmPowerOff = false
  }

  Timer {
    id: forgetConfirmTimer
    interval: 3500
    repeat: false
    onTriggered: root.armedForgetKey = ""
  }

  Timer {
    id: feedbackTimer
    interval: 5000
    repeat: false
    onTriggered: if (root.feedback && root.feedback.kind === "ok") root.feedback = null
  }

  Timer {
    id: phraseTimer
    interval: 2800
    repeat: true
    running: root.opened && root.rotatingPhrases
    onTriggered: phraseSwap.restart()
  }

  SequentialAnimation {
    id: phraseSwap
    PropertyAnimation {
      target: panel.loadedContent ? panel.loadedContent.heroPhrase : null
      property: "opacity"
      to: 0.0
      duration: Style.duration(150)
      easing.type: Easing.OutCubic
    }
    ScriptAction {
      script: root.phraseIndex = (root.phraseIndex + 1) % root.phraseKeys.length
    }
    PropertyAnimation {
      target: panel.loadedContent ? panel.loadedContent.heroPhrase : null
      property: "opacity"
      to: 1.0
      duration: Style.duration(200)
      easing.type: Easing.OutCubic
    }
  }

  Connections {
    target: root
    function onRotatingPhrasesChanged() {
      if (!root.rotatingPhrases) {
        phraseSwap.stop()
        if (panel.loadedContent) panel.loadedContent.heroPhrase.opacity = 1.0
      }
    }
    function onOpenedChanged() {
      if (!root.opened) {
        phraseSwap.stop()
        if (panel.loadedContent) panel.loadedContent.heroPhrase.opacity = 1.0
      }
    }
  }

  Timer {
    id: resetConfirmTimer
    interval: 4000
    repeat: false
    onTriggered: root.confirmReset = false
  }

  Timer {
    id: audioSwitchTimer
    interval: 500
    repeat: false
    onTriggered: root.switchPendingAudioOutput()
  }

  // Runs one device action at a time and captures its diagnostics.
  Process {
    id: actionProcess
    property string action: ""
    property string address: ""
    property string deviceName: ""
    stdout: StdioCollector { id: actionStdout; waitForEnd: true }
    stderr: StdioCollector { id: actionStderr; waitForEnd: true }
    onExited: function(exitCode) {
      var action = actionProcess.action
      var address = actionProcess.address
      var name = actionProcess.deviceName || address
      var rawOut = String(actionStdout.text || "")
      var rawErr = String(actionStderr.text || "")
      actionProcess.action = ""
      actionProcess.address = ""
      actionProcess.deviceName = ""
      root.pendingActions = Model.withPendingAction(root.pendingActions, address, "")
      if (exitCode === 0) {
        if (action === "connect" || action === "pair") root.scheduleAudioSwitch(address)
        var okText = root.successText(action, name)
        if (okText !== "") root.setFeedback("ok", okText)
      } else {
        var rawMessage = rawErr || rawOut
        // Default recovery: a stale controller link surfaces as
        // AuthenticationFailed/already-connected. Reset the radio, reconnect
        // the devices that were connected, then retry this action once.
        if ((action === "pair" || action === "connect")
            && Model.shouldAutoRecover(rawMessage)
            && (Date.now() - root.lastRecoveryAt) > 30000) {
          root.startRecovery(address, action, name)
          return
        }
        var failure = root.failureText("verb." + action, rawMessage)
        root.setFeedback("error", failure.text, failure.hint)
      }
    }
  }

  Process {
    id: recoverProcess
    property string targetAddress: ""
    property string targetAction: ""
    property string targetName: ""
    property bool retryMode: false
    property string retryLabel: ""
    property string retryKind: ""
    property bool handled: false
    stdout: SplitParser {
      onRead: function(line) { root.handleRecoveryEvent(line) }
    }
    stderr: StdioCollector { id: recoverStderr; waitForEnd: true }
    onExited: function(exitCode) {
      var address = recoverProcess.targetAddress
      if (address) root.pendingActions = Model.withPendingAction(root.pendingActions, address, "")
      if (!recoverProcess.handled) {
        var err = Model.cleanError(String(recoverStderr.text || ""))
        var message = err !== "" ? err : "exit " + exitCode
        root.failActiveRecoveryItems(message)
        var failure = root.failureText(recoverProcess.retryMode ? "verb.reconnect" : "verb.recover", message)
        root.setFeedback("error", failure.text, failure.hint)
      }
      recoverProcess.targetAddress = ""
      recoverProcess.targetAction = ""
      recoverProcess.targetName = ""
      recoverProcess.retryMode = false
      recoverProcess.retryLabel = ""
      recoverProcess.retryKind = ""
      recoverProcess.handled = false
    }
  }

  Process {
    id: powerProcess
    property string pendingDirection: ""
    stdout: StdioCollector { id: powerStdout; waitForEnd: true }
    stderr: StdioCollector { id: powerStderr; waitForEnd: true }
    onExited: function(exitCode) {
      var direction = powerProcess.pendingDirection
      powerProcess.pendingDirection = ""
      if (exitCode === 0) {
        root.setFeedback("ok", direction === "off" ? root.tr.t("power.offDone") : root.tr.t("power.onDone"))
      } else {
        var failure = root.failureText("verb." + (direction === "off" ? "off" : "on"), String(powerStderr.text || powerStdout.text || ""))
        root.setFeedback("error", failure.text, failure.hint)
      }
    }
  }

  Process {
    id: rssiProcess
    property string targetAddress: ""
    stdout: StdioCollector { id: rssiStdout; waitForEnd: true }
    stderr: StdioCollector { id: rssiStderr; waitForEnd: true }
    onExited: function(exitCode) {
      var addr = rssiProcess.targetAddress
      rssiProcess.targetAddress = ""
      if (addr === "") return
      var rssi = Model.parseRssiFromBluetoothctlInfo(String(rssiStdout.text || ""))
      var next = Object.assign({}, root.rssiCache)
      next[String(addr).toLowerCase()] = rssi
      root.rssiCache = next
    }
  }

  function collectRssi(address) {
    if (!address || rssiProcess.running) return
    rssiProcess.targetAddress = address
    rssiProcess.command = ["bluetoothctl", "info", String(address)]
    rssiProcess.running = true
  }

  Timer {
    id: rssiTimer
    interval: 5000
    repeat: true
    running: root.opened
    onTriggered: {
      for (var i = 0; i < root.connectedDevices.length; i++) {
        root.collectRssi(root.connectedDevices[i].address)
      }
    }
    onRunningChanged: {
      if (running) {
        for (var j = 0; j < root.connectedDevices.length; j++) {
          root.collectRssi(root.connectedDevices[j].address)
        }
      }
    }
  }

  BarIconButton {
    id: button
    anchors.fill: parent
    bar: root.bar
    text: root.icon
    tooltipText: root.tooltipText
    onPressed: function(b) {
      root.toggle()
    }
  }

  KeyboardPanel {
    id: panel
    anchorItem: button
    owner: root
    bar: root.bar
    open: root.opened
    focusTarget: panel.loadedContent
    contentWidth: panel.fittedContentWidth(Style.space(380))
    contentHeight: panel.fittedContentHeight(panel.loadedContentHeight)

    content: PanelKeyCatcher {
      id: keyCatcher
      property alias heroPhrase: heroPhrase
      implicitHeight: column.implicitHeight
      anchors.fill: parent
      onMoveRequested: function(dx, dy) {
        if (dy !== 0) root.moveCursor(dy)
      }
      onActivateRequested: if (root.cursorActive) root.activateSelected()
      onCloseRequested: root.close()
      onTabRequested: function(direction) { root.switchPanel(direction) }
      onDeleteRequested: if (root.cursorActive) root.deleteSelected()
      onTextKey: function(t, modifiers) {
        if (t === "r") root.startScan()
        else if (t === "R") root.requestAdapterReset()
        else if (t === "b" || t === "B") root.requestPowerToggle()
      }

      Column {
        id: column
        anchors.fill: parent
        spacing: Style.space(14)

        // ---------- Hero: icon · title · status · power switch ----------
        Item {
          width: parent.width
          implicitHeight: Math.max(heroIcon.implicitHeight, heroLabels.implicitHeight, powerSwitch.implicitHeight)

          Text {
            id: heroIcon
            textFormat: Text.PlainText
            anchors.left: parent.left
            anchors.verticalCenter: parent.verticalCenter
            text: root.icon
            color: root.bar.foreground
            font.family: root.bar.fontFamily
            font.pixelSize: Style.font.display
            opacity: root.adapter && root.adapter.enabled ? 1.0 : 0.5
          }

          ToggleSwitch {
            id: powerSwitch
            visible: !!root.adapter
            checked: !!root.adapter && root.adapter.enabled
            busy: root.busy
            foreground: root.bar.foreground
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            onToggled: root.requestPowerToggle()

            PanelToolTip {
              visible: powerSwitch.containsMouse
              text: root.adapter && root.adapter.enabled
                ? root.tr.t("power.tooltip.turnOff")
                : root.tr.t("power.tooltip.turnOn")
              fontFamily: root.bar.fontFamily
            }
          }

          Column {
            id: heroLabels
            anchors.left: heroIcon.right
            anchors.leftMargin: Style.heroTitleInset(heroIcon.width)
            anchors.right: parent.right
            anchors.rightMargin: powerSwitch.visible ? powerSwitch.width + Style.space(12) : 0
            anchors.verticalCenter: parent.verticalCenter
            spacing: Style.space(2)

            Text {
              textFormat: Text.PlainText
              text: root.tr.t("title")
              color: root.bar.foreground
              font.family: root.bar.fontFamily
              font.pixelSize: Style.font.title
              font.bold: true
              elide: Text.ElideRight
              width: parent.width
            }

            Text {
              textFormat: Text.PlainText
              text: root.subtitle
              color: Qt.darker(root.bar.foreground, 1.4)
              font.family: root.bar.fontFamily
              font.pixelSize: Style.font.caption
              elide: Text.ElideRight
              width: parent.width
            }

            Text {
              id: heroPhrase
              textFormat: Text.PlainText
              visible: root.rotatingPhrases
              text: root.activePhrase
              color: Qt.darker(root.bar.foreground, 1.55)
              font.family: root.bar.fontFamily
              font.pixelSize: Style.font.caption
              elide: Text.ElideRight
              width: parent.width
            }
          }
        }

        // ---------- Feedback banner (errors, hints, confirmations) ----------
        Rectangle {
          id: feedbackBox
          visible: root.feedback !== null
          width: parent.width
          implicitHeight: feedbackColumn.implicitHeight + Style.space(16)
          radius: Style.cornerRadius
          color: root.feedback && root.feedback.kind === "error"
            ? Style.hoverFillFor(root.errorColor, root.errorColor)
            : Style.hoverFillFor(root.bar.foreground, Commons.Color.accent)

          MouseArea {
            anchors.fill: parent
            cursorShape: Qt.PointingHandCursor
            onClicked: root.feedback = null
          }

          Column {
            id: feedbackColumn
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            anchors.leftMargin: Style.space(10)
            anchors.rightMargin: Style.space(10)
            spacing: Style.space(4)

            Text {
              textFormat: Text.PlainText
              text: root.feedback ? root.feedback.text : ""
              color: root.feedback && root.feedback.kind === "error" ? root.errorColor : root.bar.foreground
              font.family: root.bar.fontFamily
              font.pixelSize: Style.font.bodySmall
              wrapMode: Text.WordWrap
              width: parent.width
            }

            Text {
              textFormat: Text.PlainText
              visible: root.feedback !== null && root.feedback.hint !== ""
              text: root.feedback ? root.feedback.hint : ""
              color: Qt.darker(root.bar.foreground, 1.35)
              font.family: root.bar.fontFamily
              font.pixelSize: Style.font.caption
              wrapMode: Text.WordWrap
              width: parent.width
            }
          }
        }

        // ---------- Recovery queue ----------
        Column {
          id: recoverySection
          visible: root.recoveryItems.length > 0
          width: parent.width
          spacing: Style.space(4)

          PanelSectionHeader {
            text: root.tr.t("section.recovering")
            foreground: root.bar.foreground
            fontFamily: root.bar.fontFamily
            bottomPadding: Style.space(6)
          }

          Repeater {
            model: root.recoveryItems
            QueueRow {
              required property var modelData
              required property int index
              width: recoverySection.width
              item: modelData
            }
          }
        }

        PanelSeparator {
          foreground: root.bar.foreground
        }

        Text {
          textFormat: Text.PlainText
          visible: root.adapter !== null && root.adapter.enabled && root.adapter.discovering
          text: root.tr.t("scanning")
          color: Qt.darker(root.bar.foreground, 1.5)
          font.family: root.bar.fontFamily
          font.pixelSize: Style.font.caption
        }

        // ---------- Device list ----------
        Flickable {
          id: deviceFlick
          visible: !root.isEmpty
          width: parent.width
          height: Math.min(listColumn.implicitHeight, Style.space(360))
          contentWidth: width
          contentHeight: listColumn.implicitHeight
          clip: true
          interactive: contentHeight > height
          boundsBehavior: Flickable.StopAtBounds

          ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

          Column {
            id: listColumn
            width: deviceFlick.width
            spacing: Style.space(4)

            Column {
              id: connectedSection
              visible: root.connectedRows.length > 0
              width: parent.width
              spacing: Style.space(4)

              PanelSectionHeader {
                text: root.tr.t("section.connected")
                foreground: root.bar.foreground
                fontFamily: root.bar.fontFamily
                bottomPadding: Style.space(6)
              }

              Repeater {
                model: root.connectedRows
                DeviceRow {
                  required property var modelData
                  required property int index
                  width: connectedSection.width
                  dev: modelData
                  sectionName: "connected"
                  rowIndex: index
                }
              }
            }

            PanelSeparator {
              visible: root.connectedRows.length > 0 && (root.knownRows.length > 0 || root.showDiscovered)
              foreground: root.bar.foreground
            }

            Column {
              id: knownSection
              visible: root.knownRows.length > 0
              width: parent.width
              spacing: Style.space(4)

              PanelSectionHeader {
                text: root.tr.t("section.paired")
                foreground: root.bar.foreground
                fontFamily: root.bar.fontFamily
                bottomPadding: Style.space(6)
              }

              Repeater {
                model: root.knownRows
                DeviceRow {
                  required property var modelData
                  required property int index
                  width: knownSection.width
                  dev: modelData
                  sectionName: "known"
                  rowIndex: index
                }
              }
            }

            PanelSeparator {
              visible: root.knownRows.length > 0 && root.showDiscovered
              foreground: root.bar.foreground
            }

            Column {
              id: discoveredSection
              visible: root.showDiscovered
              width: parent.width
              spacing: Style.space(4)

              PanelSectionHeader {
                text: root.tr.t("section.available")
                foreground: root.bar.foreground
                fontFamily: root.bar.fontFamily
                bottomPadding: Style.space(6)
              }

              Repeater {
                model: root.showDiscovered ? root.discoveredRows : []
                DeviceRow {
                  required property var modelData
                  required property int index
                  width: discoveredSection.width
                  dev: modelData
                  sectionName: "discovered"
                  rowIndex: index
                }
              }
            }
          }
        }

        Text {
          textFormat: Text.PlainText
          visible: root.isEmpty
          text: !root.adapter ? root.tr.t("noAdapter")
            : !root.adapter.enabled ? root.tr.t("turnOnToScan")
            : root.tr.t("empty")
          color: Qt.darker(root.bar.foreground, 1.5)
          font.family: root.bar.fontFamily
          font.pixelSize: Style.font.bodySmall
          wrapMode: Text.WordWrap
          width: parent.width
        }

        // ---------- Manual adapter recovery ----------
        Item {
          id: resetRow
          width: parent.width
          implicitHeight: resetContent.implicitHeight + Style.spacing.rowPaddingX

          MouseArea {
            id: resetMouse
            anchors.fill: parent
            hoverEnabled: true
            enabled: !root.busy
            cursorShape: root.busy ? Qt.ArrowCursor : Qt.PointingHandCursor
            onClicked: root.requestAdapterReset()
          }

          Row {
            id: resetContent
            anchors.left: parent.left
            anchors.leftMargin: Style.space(10)
            anchors.verticalCenter: parent.verticalCenter
            spacing: Style.space(8)

            Text {
              textFormat: Text.PlainText
              text: "󰑐"
              color: root.busy ? Qt.darker(root.bar.foreground, 1.6)
                : (resetMouse.containsMouse ? Commons.Color.accent : Qt.darker(root.bar.foreground, 1.3))
              font.family: root.bar.fontFamily
              font.pixelSize: Style.font.body
              anchors.verticalCenter: parent.verticalCenter
            }

            Text {
              textFormat: Text.PlainText
              text: root.tr.t("reset.action")
              color: root.busy ? Qt.darker(root.bar.foreground, 1.6)
                : (resetMouse.containsMouse ? Commons.Color.accent : Qt.darker(root.bar.foreground, 1.3))
              font.family: root.bar.fontFamily
              font.pixelSize: Style.font.bodySmall
              anchors.verticalCenter: parent.verticalCenter
            }
          }
        }

        Column {
          width: parent.width
          spacing: Style.space(4)

          Text {
            textFormat: Text.PlainText
            text: root.tr.t("hint.keys")
            color: Qt.darker(root.bar.foreground, 1.6)
            font.family: root.bar.fontFamily
            font.pixelSize: Style.font.caption
            wrapMode: Text.WordWrap
            width: parent.width
          }

          Text {
            textFormat: Text.PlainText
            text: root.tr.t("footer.version").arg(root.version)
            color: Qt.darker(root.bar.foreground, 1.7)
            font.family: root.bar.fontFamily
            font.pixelSize: Style.font.caption
            horizontalAlignment: Text.AlignRight
            width: parent.width
          }
        }
      }
    }
  }

  component QueueRow: CursorSurface {
    id: qrow
    required property var item

    readonly property bool failed: !!(item && item.state === "failed")
    readonly property bool clickable: failed && !root.busy && !recoverProcess.running
    readonly property string stateText: {
      if (!item) return ""
      if (item.state === "queued") return root.tr.t("queue.queued")
      if (item.state === "connecting") {
        if (item.attempt > 0) return root.tr.t("queue.connectingAttempt").arg(Commons.I18n.formatNumber(item.attempt))
        return root.tr.t("queue.connecting")
      }
      if (item.state === "pairing") return root.tr.t("queue.pairing")
      if (item.state === "done") return root.tr.t("queue.done")
      if (item.state === "failed") return item.error !== "" ? root.tr.t("queue.failedWith").arg(item.error) : root.tr.t("queue.failed")
      return ""
    }
    readonly property string iconText: {
      if (!item) return "󰂯"
      if (item.icon === "keyboard") return "󰌌"
      if (item.icon === "mouse") return "󰍽"
      if (item.icon === "headphones") return "󰋋"
      return "󰂯"
    }
    readonly property color stateColor: {
      if (qrow.failed) return root.errorColor
      if (item && item.state === "done") return Commons.Color.accent
      if (item && (item.state === "connecting" || item.state === "pairing")) return root.bar.foreground
      return Qt.darker(root.bar.foreground, 1.5)
    }

    hasCursor: false
    current: !!(item && item.state === "done")
    foreground: root.bar.foreground
    fill: root.hoverFill
    currentFill: root.selectedFill
    implicitHeight: qrowContent.implicitHeight + Style.spacing.rowPaddingX

    MouseArea {
      id: qrowMouse
      anchors.fill: parent
      hoverEnabled: true
      enabled: qrow.clickable
      acceptedButtons: Qt.LeftButton
      cursorShape: qrow.clickable ? Qt.PointingHandCursor : Qt.ArrowCursor
      onClicked: root.retryRecoveryItem(qrow.item)
    }

    PanelToolTip {
      visible: qrow.failed && qrowMouse.containsMouse && !root.busy
      text: root.tr.t("queue.retryTooltip")
      fontFamily: root.bar.fontFamily
    }

    Item {
      id: qrowContent
      anchors.left: parent.left
      anchors.right: parent.right
      anchors.verticalCenter: parent.verticalCenter
      anchors.leftMargin: Style.space(10)
      anchors.rightMargin: Style.space(10)
      implicitHeight: Math.max(qicon.implicitHeight, qinfo.implicitHeight, retryBtn.implicitHeight)

      Text {
        id: qicon
        textFormat: Text.PlainText
        anchors.left: parent.left
        anchors.verticalCenter: parent.verticalCenter
        text: qrow.iconText
        color: qrow.stateColor
        font.family: root.bar.fontFamily
        font.pixelSize: Style.font.heading
      }

      Column {
        id: qinfo
        anchors.left: qicon.right
        anchors.leftMargin: Style.space(10)
        anchors.right: retryBtn.visible ? retryBtn.left : parent.right
        anchors.rightMargin: retryBtn.visible ? Style.space(8) : 0
        anchors.verticalCenter: parent.verticalCenter
        spacing: Style.space(1)

        Text {
          textFormat: Text.PlainText
          text: qrow.item ? (qrow.item.label || qrow.item.address) : ""
          color: root.bar.foreground
          font.family: root.bar.fontFamily
          font.pixelSize: Style.font.body
          elide: Text.ElideRight
          width: parent.width
        }

        Text {
          textFormat: Text.PlainText
          visible: qrow.stateText !== ""
          text: qrow.stateText
          color: qrow.stateColor
          font.family: root.bar.fontFamily
          font.pixelSize: Style.font.caption
          elide: Text.ElideRight
          width: parent.width
        }
      }

      PanelActionButton {
        id: retryBtn
        anchors.right: parent.right
        anchors.verticalCenter: parent.verticalCenter
        visible: qrow.failed
        enabled: qrow.clickable
        iconText: "󰑐"
        tooltipText: root.tr.t("queue.retry")
        foreground: root.bar.foreground
        hoverColor: Commons.Color.accent
        fontFamily: root.bar.fontFamily
        onClicked: root.retryRecoveryItem(qrow.item)
      }
    }
  }

  component DeviceRow: CursorSurface {
    id: row
    required property var dev
    required property string sectionName
    required property int rowIndex

    readonly property string deviceKey: Model.rowKey(row.dev)
    readonly property string address: row.dev ? String(row.dev.address || "") : ""
    readonly property bool isConnected: !!(row.dev && row.dev.connected)
    readonly property string pendingKind: root.pendingAction(row.address)
    readonly property bool rowSelected: root.cursorActive && root.selectedKey === row.deviceKey && row.deviceKey !== ""
    readonly property bool showForgetButton: (row.sectionName === "connected" || row.sectionName === "known") && (rowMouse.containsMouse || rowSelected)

    readonly property string actionTooltip: {
      if (!row.dev) return ""
      if (row.isConnected) return root.tr.t("action.disconnect")
      if (row.sectionName === "discovered") return root.tr.t("action.pair")
      return root.tr.t("action.connect")
    }

    readonly property string statusText: {
      if (!row.dev) return ""
      if (row.pendingKind === "connecting") return root.tr.t("status.connecting")
      if (row.pendingKind === "pairing") return root.tr.t("status.pairing")
      if (row.pendingKind === "disconnecting") return root.tr.t("status.disconnecting")
      if (row.pendingKind === "forgetting") return root.tr.t("status.forgetting")
      if (row.pendingKind === "recovering") return root.tr.t("status.recovering")
      if (row.isConnected) {
        if (row.dev.batteryAvailable) {
          return root.tr.t("battery").arg(Commons.I18n.formatNumber(Math.round(row.dev.battery * 100)))
        }
        return root.tr.t("status.connected")
      }
      if (row.sectionName === "discovered") return root.tr.t("status.available")
      return ""
    }

    readonly property color statusColor: {
      if (row.isConnected) return root.bar.foreground
      if (row.pendingKind !== "") return root.bar.foreground
      return Qt.darker(root.bar.foreground, 1.5)
    }

    hasCursor: rowSelected
    current: isConnected
    foreground: root.bar.foreground
    fill: root.hoverFill
    currentFill: root.selectedFill

    implicitHeight: rowContent.implicitHeight + Style.spacing.rowPaddingX

    MouseArea {
      id: rowMouse
      anchors.fill: parent
      hoverEnabled: true
      acceptedButtons: Qt.LeftButton
      cursorShape: root.busy ? Qt.ArrowCursor : Qt.PointingHandCursor

      onEntered: root.focusRow(row.deviceKey)
      onPositionChanged: root.focusRow(row.deviceKey)
      onClicked: {
        root.cursorActive = true
        root.selectedKey = row.deviceKey
        root.activateRow(row.deviceKey, row.sectionName)
      }
    }

    PanelToolTip {
      visible: row.actionTooltip !== "" && rowMouse.containsMouse && !root.busy
      text: row.actionTooltip
      fontFamily: root.bar.fontFamily
    }

    Item {
      id: rowContent
      anchors.left: parent.left
      anchors.right: parent.right
      anchors.verticalCenter: parent.verticalCenter
      anchors.leftMargin: Style.space(10)
      anchors.rightMargin: Style.space(10)
      implicitHeight: Math.max(deviceIcon.implicitHeight, info.implicitHeight, forgetBtn.implicitHeight)

      Text {
        id: deviceIcon
        textFormat: Text.PlainText
        anchors.left: parent.left
        anchors.verticalCenter: parent.verticalCenter
        text: row.isConnected ? "󰂱" : "󰂯"
        color: row.statusColor
        font.family: root.bar.fontFamily
        font.pixelSize: Style.font.heading
      }

      Column {
        id: info
        anchors.left: deviceIcon.right
        anchors.leftMargin: Style.space(10)
        anchors.right: forgetBtn.visible ? forgetBtn.left : parent.right
        anchors.rightMargin: forgetBtn.visible ? Style.space(8) : 0
        anchors.verticalCenter: parent.verticalCenter
        spacing: Style.space(1)

        Text {
          textFormat: Text.PlainText
          text: root.displayName(row.dev)
          color: root.bar.foreground
          font.family: root.bar.fontFamily
          font.pixelSize: Style.font.body
          elide: Text.ElideRight
          width: parent.width
        }

        Text {
          textFormat: Text.PlainText
          visible: row.statusText !== ""
          text: row.statusText
          color: row.statusColor
          font.family: root.bar.fontFamily
          font.pixelSize: Style.font.caption
          elide: Text.ElideRight
          width: parent.width
        }

        Text {
          textFormat: Text.PlainText
          visible: row.isConnected && root.deviceInfoText(row.address) !== ""
          text: root.deviceInfoText(row.address)
          color: row.statusColor
          font.family: root.bar.fontFamily
          font.pixelSize: Style.font.caption
          elide: Text.ElideRight
          width: parent.width
        }
      }

      PanelActionButton {
        id: forgetBtn
        anchors.right: parent.right
        anchors.verticalCenter: parent.verticalCenter
        visible: row.showForgetButton
        enabled: !root.busy
        iconText: "󰅙"
        tooltipText: root.tr.t("action.forget")
        foreground: root.bar.foreground
        hoverColor: root.errorColor
        fontFamily: root.bar.fontFamily
        onClicked: root.requestForget(row.address)
      }
    }
  }
}
