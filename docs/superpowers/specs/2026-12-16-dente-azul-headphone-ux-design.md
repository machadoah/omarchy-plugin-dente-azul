# Dente Azul — Melhoria de desempenho e UX para fones de ouvido

**Data:** 2026-12-16
**Status:** Aprovado (Abordagem 1 — "Modo fone")
**Autor:** Antonio Henrique Machado (com assistência do Claude)

## Intent e porquê

O painel do Dente Azul dispara busca automática (discovery) enquanto está aberto. Em máquinas com fone Bluetooth conectado tocando música, essa busca causa picotes no áudio ("xxiar"), porque a sondagem de rádio interfere na conexão A2DP. Além disso, a UI de fones mostra apenas bateria, embora o usuário queira ver codec e qualidade de sinal para diagnosticar conexões ruins (Huawei FreeBuds SE 5 Max, Kuba Mali 2).

Objetivo: manter a conveniência da descoberta automática quando não há áudio, eliminar o picote quando há fone conectado, e enriquecer a informação de fones conectados (codec + sinal) com fallback gracioso quando o adaptador/fone não expõe esses dados.

## Metas

- Pausar automaticamente a busca (discovery) quando um dispositivo de áudio conectado é detectado; reativar ao desconectar.
- Manter botão manual "Buscar" sempre disponível.
- Mostrar, por fone conectado, quando disponível: codec em uso (ex.: SBC/AAC/aptX/LDAC) e sinal (RSSI).
- Fallback: quando codec/sinal não estiverem disponíveis, ocultar a linha em vez de mostrar valor vazio/errado.
- Expandir testes de `Model.js` e `recover.py` cobrindo os novos helpers e casos de fone.

## Não-metas (anti-goals)

- Não remover a busca automática por completo (Abordagem 2 descartada): manter descoberta esperada.
- Não implementar streaming de áudio/codec switching manual.
- Não mudar o fluxo de recuperação (reset + fila) — apenas garantir que testes cubram cenários de fone.
- Não adicionar configuração persistente complexa; apenas comportamento automático + toggle implícito via detecção.

## Restrições

- Plugin é QML (Quickshell) + JS puro (`Model.js`, testável em Node) + Python (`recover.py`).
- Dados vêm de `Quickshell.Bluetooth` (Device/Adapter) e `Quickshell.Services.Pipewire` (nodes/sinks). Propriedades nem sempre expostas por todos os adaptadores/fones.
- Testes existentes: `tests/model.test.cjs` (Node) e `tests/test_recover.py` (unittest). Novos helpers devem ser puros e testáveis em Node.
- i18n: catálogos en/pt/pt-BR devem compartilhar o mesmo conjunto de chaves (teste de paridade).

## Abordagens consideradas

1. **Modo fone (escolhida):** pausa automática da busca com áudio conectado + info codec/sinal + testes. Preserva conveniência, ataca causa raiz, fallback gracioso.
2. **Busca sob demanda:** remove auto-scan. Mais simples, mas perde descoberta esperada.
3. **Mínimo viável:** toggle + codec apenas. Menor risco, mas sinal fica de fora.

Escolhida a 1 por equilibrar UX e desempenho.

## Como será construído (decisões)

### Desempenho — pausa de busca com áudio

- Em `Panel.qml`, detectar se existe dispositivo conectado que seja de áudio. Heurística inicial: dispositivo conectado com ícone `audio-headphones`/`audio-headset`/`audio-speakers` **ou** sink PipeWire correspondente (`Model.bluetoothSinkMatches`).
- Propriedade derivada `audioConnected: boolean`.
- A busca automática (`startScan`/descoberta) só inicia quando `!audioConnected` (e adaptador ligado, painel aberto). Quando um fone conecta durante busca ativa, parar a busca.
- Botão manual "Buscar" ignora a pausa (ação explícita do usuário).
- Helper puro em `Model.js`: `isAudioDevice(device)` e `hasConnectedAudio(devices, pipewireNodes?)` — testável.

### Info de fone — codec

- Fonte: propriedades do sink PipeWire correspondente ao dispositivo (`nodes[i].properties`), chaves candidatas `media.codec`, `bluez5.codec`, `bluez.codec`. Fallback: `bluetoothctl info <addr>` parseando "UUID" não dá codec; então PipeWire é fonte primária.
- Helper puro: `audioCodecForDevice(device, nodes)` retorna string do codec ou `""`.
- UI: linha secundária sob o nome do dispositivo conectado, ex.: "Codec: AAC · Sinal: -42 dBm", ocultada se ambos vazios.

### Info de fone — sinal (RSSI)

- Fonte primária: propriedade `rssi` do Device do Quickshell (se exposta). Fallback: `bluetoothctl info <addr>` parseando `RSSI:` (executado sob demanda ao abrir painel / ao conectar, com cache curto).
- Como QML não executa shell facilmente de forma síncrona, usar processo assíncrono (`Quickshell.Io.Process`) para coletar RSSI por endereço, com throttle (ex.: a cada 5s enquanto painel aberto).
- Helper puro em `Model.js`: `parseRssiFromBluetoothctlInfo(raw)` e `formatSignal(rssi)`.
- Se indisponível, ocultar.

### Testes

- `Model.js`: testes para `isAudioDevice`, `hasConnectedAudio`, `audioCodecForDevice`, `parseRssiFromBluetoothctlInfo`, `formatSignal`. Casos com/sem propriedades, múltiplos sinks, fone desconectado.
- `recover.py`: testes adicionais para cenários com dispositivos de áudio (ordem de fila, timeout maior para teclado — já existe; verificar que fone não bloqueia reconexão). Revisar se há lacunas.
- i18n: novas chaves (`device.codec`, `device.signal`, `device.noSignal`?) adicionadas nos três catálogos; teste de paridade já cobre.
- Opcional: GitHub Actions rodando `make test` (fora do escopo inicial, pode ser tarefa separada).

## O que fica para o builder

- Decisão final de nomes de propriedades PipeWire/Quickshell a confirmar em runtime (spike rápido no aparelho do usuário).
- Throttle exato do polling de RSSI.
- Layout visual exato da linha de info (texto vs chips).
- Se RSSI via processo assíncrono for instável, cair para "sem sinal" silenciosamente.

## Critério de sucesso

- Ao abrir o painel com fone tocando música, não há picote (busca não roda).
- Botão "Buscar" manual funciona mesmo com fone conectado.
- Fones conectados exibem codec e sinal quando disponíveis; caso contrário, apenas bateria (como hoje).
- `make test` passa com novos testes.