# Dente Azul — Desempenho e UX para fones: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Pausar a busca Bluetooth quando há fone de áudio conectado (eliminando picote), e mostrar codec + sinal (RSSI) por fone conectado, com testes.

**Architecture:** Helpers puros em `Model.js` (testáveis em Node) para detecção de áudio, codec e RSSI; `Panel.qml` consome esses helpers via PipeWire nodes e pausa/retoma a descoberta; i18n ganha chaves novas com paridade testada.

**Tech Stack:** QML (Quickshell), JavaScript (`Model.js`), Python (`recover.py`), Node test runner, Python unittest.

**Spec:** `docs/superpowers/specs/2026-12-16-dente-azul-headphone-ux-design.md`

## Global Constraints

- `make test` deve passar ao final (Node + Python).
- Catálogos en/pt/pt-BR compartilham o mesmo conjunto de chaves (teste de paridade).
- Helpers novos são puros, sem dependência de QML, testáveis em Node.
- Fallback gracioso: quando codec/sinal indisponíveis, ocultar (nunca mostrar valor vazio/errado).
- Nenhuma regressão nos testes existentes.

## Review Focus

- Fone conectado mas sem sink PipeWire correspondente (ex.: HFP ativo, ou PipeWire ainda não vinculou): busca não deve pausar? Decisão: pausar apenas quando sink correspondente existe; caso contrário manter busca (fallback conservador).
- Codec ausente em todos os sinks (fones antigos): ocultar linha de codec, não crashar.
- RSSI não exposto pelo adaptador: polling assíncrono falha silenciosamente; não bloquear UI.
- Busca manual com fone conectado: deve funcionar mesmo com pausa automática ativa.
- Múltiplos fones/sinks: `hasConnectedAudio` deve ser true se qualquer um for áudio.

---

### Task 1: Detecção de dispositivo de áudio em Model.js

**Files:**
- Modify: `Model.js`
- Test: `tests/model.test.cjs`

**Interfaces:**
- Produces: `isAudioDevice(device, nodes)` → boolean; `hasConnectedAudio(devices, nodes)` → boolean.

- [ ] **Step 1: Write the failing tests**

Add to `tests/model.test.cjs`:
```js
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
```

- [ ] **Step 2: Run tests to verify failure**

Run: `node tests/model.test.cjs`
Expected: FAIL — functions not defined.

- [ ] **Step 3: Implement helpers in Model.js**

Add after `bluetoothSinkMatches`:
```js
function isAudioDevice(device, nodes) {
  if (!device || !device.connected) return false
  var list = toArray(nodes)
  for (var i = 0; i < list.length; i++) {
    if (Model.bluetoothSinkMatches(list[i], device)) return true
  }
  return false
}

function hasConnectedAudio(devices, nodes) {
  var list = toArray(devices)
  for (var i = 0; i < list.length; i++) {
    if (list[i] && list[i].connected && isAudioDevice(list[i], nodes)) return true
  }
  return false
}
```
Note: inside Model.js, call `bluetoothSinkMatches` directly (same module), not `Model.`. Export both.

- [ ] **Step 4: Export and run tests**

Add to `module.exports`. Run: `node tests/model.test.cjs` → PASS.

- [ ] **Step 5: Commit**

```bash
git add Model.js tests/model.test.cjs
git commit -m "feat(model): add audio device detection helpers"
```

---

### Task 2: Codec do fone via PipeWire

**Files:**
- Modify: `Model.js`
- Test: `tests/model.test.cjs`

**Interfaces:**
- Consumes: `bluetoothSinkMatches(device, nodes)` (Task 1).
- Produces: `audioCodecForDevice(device, nodes)` → string (codec ou "").

- [ ] **Step 1: Write failing tests**

```js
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
```

- [ ] **Step 2: Run tests → FAIL.**

- [ ] **Step 3: Implement**

```js
function audioCodecForDevice(device, nodes) {
  var list = toArray(nodes)
  for (var i = 0; i < list.length; i++) {
    var node = list[i]
    if (!bluetoothSinkMatches(node, device)) continue
    var props = nodeProps(node)
    var codec = props["media.codec"] || props["bluez5.codec"] || props["bluez.codec"] || ""
    codec = String(codec).trim()
    if (codec !== "") return codec
  }
  return ""
}
```

- [ ] **Step 4: Export + run tests → PASS.**

- [ ] **Step 5: Commit**

```bash
git add Model.js tests/model.test.cjs
git commit -m "feat(model): extract audio codec from pipewire sink"
```

---

### Task 3: Parse e formatação de RSSI

**Files:**
- Modify: `Model.js`
- Test: `tests/model.test.cjs`

**Interfaces:**
- Produces: `parseRssiFromBluetoothctlInfo(raw)` → number | null; `formatSignal(rssi)` → string.

- [ ] **Step 1: Write failing tests**

```js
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
```

- [ ] **Step 2: Run → FAIL.**

- [ ] **Step 3: Implement**

```js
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
```

- [ ] **Step 4: Export + run → PASS.**

- [ ] **Step 5: Commit**

```bash
git add Model.js tests/model.test.cjs
git commit -m "feat(model): parse and format bluetooth RSSI"
```

---

### Task 4: Pausar busca automática com áudio conectado (Panel.qml)

**Files:**
- Modify: `Panel.qml`

**Interfaces:**
- Consumes: `Model.hasConnectedAudio(devices, pipewireNodes)` (Task 1).
- Produces: propriedade `audioConnected` e busca condicionada.

- [ ] **Step 1: Adicionar propriedade derivada**

Em `Panel.qml`, após `connectedRows`/`knownRows`, adicionar:
```qml
readonly property var pipewireNodes: Pipewire.nodes ? Pipewire.nodes.values : []
readonly property bool audioConnected: Model.hasConnectedAudio(connectedDevices, pipewireNodes)
```

- [ ] **Step 2: Condicionar início automático de busca**

Localizar a função `startScan()` e os pontos onde a busca é iniciada ao abrir painel. Envolver em `if (!root.audioConnected)`. Garantir que se `audioConnected` tornar-se true durante busca ativa, a busca seja parada (chamar a função de parar busca existente).

- [ ] **Step 3: Botão manual "Buscar" ignora pausa**

Garantir que o botão/ação manual de buscar chame `startScan()` diretamente, sem checar `audioConnected`.

- [ ] **Step 4: Verificar manualmente (se possível) que make test passa**

Run: `make test` → PASS (testes não tocam QML, mas garante Model).

- [ ] **Step 5: Commit**

```bash
git add Panel.qml
git commit -m "feat(panel): pause auto-discovery when audio device connected"
```

---

### Task 5: Linha de info (codec + sinal) nos dispositivos conectados

**Files:**
- Modify: `Panel.qml`
- Modify: `i18n/en.json`, `i18n/pt.json`, `i18n/pt-BR.json`

**Interfaces:**
- Consumes: `Model.audioCodecForDevice`, `Model.formatSignal`.

- [ ] **Step 1: Adicionar chaves i18n**

Em `en.json`: `"device.codec": "Codec: {codec}"`, `"device.signal": "Signal: {signal}"`. Equivalentes em pt/pt-BR. (Ajustar formato conforme catálogo existente; se usa interpolação `{}` ou `%1`, seguir padrão do arquivo.)

- [ ] **Step 2: Adicionar linha secundária na delegate de dispositivos conectados**

No delegate de `connectedRows`, abaixo do nome/bateria, adicionar um `Text` condicional:
```
visible: codecText !== "" || signalText !== ""
text: [codecText, signalText].filter(Boolean).join(" · ")
```
onde `codecText = tr.t("device.codec", {codec: Model.audioCodecForDevice(row, pipewireNodes)})` se codec não vazio, senão "".

- [ ] **Step 3: Integrar RSSI**

Usar o cache de RSSI coletado em Task 6; `signalText = tr.t("device.signal", {signal: Model.formatSignal(rssiCache[row.address])})` se presente.

- [ ] **Step 4: Run make test → PASS. Commit**

```bash
git add Panel.qml i18n/*.json
git commit -m "feat(panel): show codec and signal for connected headphones"
```

---

### Task 6: Coleta assíncrona de RSSI em Panel.qml

**Files:**
- Modify: `Panel.qml`

- [ ] **Step 1: Adicionar cache de RSSI**

Propriedade: `property var rssiCache: ({})`.

- [ ] **Step 2: Processo assíncrono para bluetoothctl info**

Criar `Process` que roda `bluetoothctl info <address>` e, no `onExited`/`onStdout`, parseia com `Model.parseRssiFromBluetoothctlInfo` e atualiza `rssiCache`.

- [ ] **Step 3: Throttle/disparo**

Disparar coleta para cada dispositivo conectado: ao abrir painel e a cada ~5s enquanto aberto (Timer). Atualizar cache. Falhas silenciosas.

- [ ] **Step 4: Run make test → PASS. Commit**

```bash
git add Panel.qml
git commit -m "feat(panel): collect RSSI asynchronously for connected devices"
```

---

### Task 7: Testes de recover.py para cenários de fone

**Files:**
- Test: `tests/test_recover.py` (possível adição)

- [ ] **Step 1: Revisar cobertura existente**

Os testes atuais cobrem fila com teclado/mouse/outros e alvo. Verificar se há lacuna para dispositivo de áudio na fila (deve ser reconectado como "outro"). Se não houver teste explícito, adicionar um caso em `RecoverFlowTests` com um item de ícone `headphones` na lista de conectados e verificar que aparece na fila e é reconectado.

- [ ] **Step 2: Adicionar teste se necessário e rodar**

Run: `python3 -m unittest discover -s tests -p 'test_*.py'` → PASS.

- [ ] **Step 3: Commit (se alterou)**

```bash
git add tests/test_recover.py
git commit -m "test(recover): cover headphone reconnect scenario"
```

---

### Task 8: Verificação final

- [ ] **Step 1: Rodar make test**

Run: `make test` → PASS.

- [ ] **Step 2: Revisar diff**

Run: `git diff main..HEAD --stat` e inspecionar.

- [ ] **Step 3: Commit de docs (se não commitado)**

O design doc e o plano já foram criados; commitá-los se ainda não estiverem.

```bash
git add docs/superpowers/
git commit -m "docs: add headphone UX design and plan"
```