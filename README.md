# Dente Azul

**Centro de controle de Bluetooth para a barra do [Omarchy](https://omarchy.org/).**

O Dente Azul vai além de conectar e desconectar: quando algo falha — pareamento
recusado, dispositivo fora de alcance ou conexão travada no controlador
Bluetooth — ele mostra o erro de verdade, explica como resolver e, por padrão,
reinicia o adaptador e reconecta seus dispositivos em fila.

### Por que usar o Dente Azul?

- **Diagnóstico de verdade**: o widget padrão dispara os comandos sem ouvir a
  resposta; o Dente Azul captura a saída e o código de saída do
  `omarchy-bluetooth`, limpa a mensagem e mostra uma dica traduzida para os
  erros mais comuns (`AuthenticationFailed`, `already-connected`, fora de
  alcance, dispositivo bloqueado etc.).
- **Recuperação automática de conexão travada**: erros típicos de link fantasma
  no controlador disparam o reset do adaptador e a reconexão automática.
- **Fila de reconexão visível**: os dispositivos voltam um por vez, com
  prioridade para teclado e mouse, com estado ao vivo e botão de tentar de novo
  por item.
- **Segurança nas ações destrutivas**: desligar o Bluetooth com dispositivos
  conectados e esquecer um pareamento pedem confirmação em dois cliques.
- **Endereços BLE rotacionados**: depois de um reset, o teclado/mouse que troca
  de endereço é encontrado de novo pelo nome entre os dispositivos
  pareados/conhecidos.

### Dente Azul vs widget padrão (`omarchy.bluetooth`)

| Recurso | `omarchy.bluetooth` (padrão) | Dente Azul |
|---|:---:|:---:|
| Ícone de estado na barra (desligado / ligado / conectado) | ✅ | ✅ |
| Ligar/desligar Bluetooth | ✅ | ✅ (confirma se há conectados) |
| Lista de conectados, pareados e disponíveis | ✅ | ✅ |
| Conectar, desconectar e parear pelo painel | ✅ | ✅ |
| Bateria dos dispositivos conectados | ✅ | ✅ |
| Busca automática enquanto o painel está aberto | ✅ | ✅ |
| Troca automática da saída de áudio ao conectar | ✅ | ✅ |
| Navegação por teclado | ✅ | ✅ (Enter, ↑/↓ ou j/k, x, r, b, R, Esc) |
| Esquecer dispositivo | ✅ (imediato) | ✅ (confirmação em 2 cliques) |
| **Feedback do erro com dica de solução** | ❌ | ✅ |
| **Reinício automático do adaptador em conexão travada** | ❌ | ✅ |
| **Fila de reconexão ao vivo (teclado → mouse → outros → alvo)** | ❌ | ✅ |
| **Tentar de novo por item da fila** | ❌ | ✅ |
| **Segue endereços BLE rotacionados pelo nome** | ❌ | ✅ |
| **Reiniciar adaptador e reconectar (manual, tecla R)** | ❌ | ✅ |
| **Confirmação antes de desligar com dispositivos conectados** | ❌ | ✅ |
| Clique direito no ícone liga/desliga direto | ✅ | ❌ (abre o painel; desligar pede confirmação) |
| Frases rotativas decorativas abaixo do status | ✅ | ✅ |
| Traduções | ✅ (catálogo do Omarchy) | ✅ (en, pt e pt-BR) |

> O Dente Azul usa o mesmo `omarchy-bluetooth` por baixo. Desative o widget
> padrão (`omarchy plugin disable omarchy.bluetooth`) para não ficar com dois
> ícones na barra.

## Recursos

- **Ícone na barra** com estado do Bluetooth (desligado, ligado, conectado).
- **Painel com teclado e mouse**:
  - ligar/desligar Bluetooth com confirmação em dois cliques se houver
    dispositivos conectados (evita derrubar teclado/mouse por acidente);
  - lista de **conectados**, **pareados** e **disponíveis** (durante a busca);
  - bateria dos dispositivos conectados quando o BlueZ expõe;
  - clique numa linha para conectar/desconectar/parear;
  - botão de esquecer com confirmação em dois cliques;
  - busca automática enquanto o painel está aberto, e desligada ao fechar;
  - troca automática da saída de áudio para o fone ao conectar.
- **Diagnóstico de falhas**: executa `omarchy-bluetooth` e captura a saída,
  mostrando o erro limpo e uma dica traduzida para os casos comuns.
- **Recuperação automática do adaptador com fila**: quando conectar/parear falha
  com `AuthenticationFailed`, `already-connected` ou `ACL Connection Already
  Exists` (link fantasma no controlador Bluetooth), o plugin, por padrão,
  reinicia o adaptador (`power off`/`on`), reconecta os dispositivos que
  estavam conectados antes do reset **um por vez**, em ordem de prioridade
  (teclado → mouse → outros → alvo), e repete a ação original. Uma seção
  **Reconectando** mostra a fila ao vivo (aguardando, conectando com número de
  tentativas, pareando, conectado, falhou com o erro) e permite clicar em um
  item que falhou para tentar de novo. Após o reset há um scan curto e, a cada
  tentativa, os candidatos são atualizados pelo nome entre todos os
  dispositivos pareados/conhecidos — então endereços BLE rotacionados (como os
  do Pebble K380s) são seguidos, com janela maior para o teclado acordar.
  O último ciclo fica registrado em `~/.local/state/dente-azul/recovery.log`.
  Também há a ação manual **Reiniciar adaptador e reconectar** (confirmação em
  dois cliques ou tecla `R`).
- **Frases rotativas**: abaixo do status aparece uma frase decorativa que troca
  a cada ~2,8s com fade (como no widget padrão), só enquanto o Bluetooth está
  ligado e o painel aberto.
- **i18n**: inglês, português (pt e pt-BR), seguindo o idioma do Omarchy.

## Instalação

Instalação direto do repositório remoto, pelo próprio CLI do Omarchy:

```bash
omarchy plugin add https://github.com/machadoah/omarchy-plugin-dente-azul.git --enable
```

O plugin entra na barra; se quiser garantir a posição:

```bash
omarchy bar put io.github.machadoah.omarchy-plugin-dente-azul --section right
```

O Omarchy já traz um widget de Bluetooth padrão (`omarchy.bluetooth`). Para
ficar só com o Dente Azul e evitar dois ícones na barra, desative o padrão:

```bash
omarchy plugin disable omarchy.bluetooth
```

(Para voltar ao widget padrão depois: `omarchy plugin enable omarchy.bluetooth`.)

Para instalar a partir deste repositório local (o validador do Omarchy recusa
symlinks dentro da pasta de plugins, então o `make install` copia os arquivos):

```bash
cd ~/Projects/omarchy-plugin-dente-azul
make install
omarchy plugin enable io.github.machadoah.omarchy-plugin-dente-azul
omarchy bar put io.github.machadoah.omarchy-plugin-dente-azul --section right
```

Se o plugin não aparecer, recarregue os plugins:

```bash
omarchy-shell shell reloadPlugins
```

Em atualizações de código do `Panel.qml`, se o painel continuar mostrando a
versão antiga (o hot reload pode manter o QML em cache), reinicie o shell:

```bash
omarchy restart shell
```

## Dependências

- **Omarchy Quattro** (shell Quickshell e módulos `qs.Ui` / `qs.Commons`, já incluídos).
- `omarchy-bluetooth` (CLI do Omarchy) e `bluetoothctl` (pacote `bluez-utils`).
- `python3` com apenas a biblioteca padrão (usado por `recover.py`).
- `omarchy-audio-output-set-default` (incluído no Omarchy) para a troca automática
  da saída de áudio ao conectar um fone.

O plugin não instala pacotes, não baixa código remoto e não usa `sudo`/`pkexec`.

## Remoção

```bash
omarchy plugin remove io.github.machadoah.omarchy-plugin-dente-azul --yes
```

Se o plugin foi instalado localmente via `make install`, a cópia em
`~/.config/omarchy/plugins/io.github.machadoah.omarchy-plugin-dente-azul` é removida pelo comando acima. Para
apagar também o log da última recuperação e voltar ao widget Bluetooth padrão:

```bash
rm -rf ~/.local/state/dente-azul
omarchy plugin enable omarchy.bluetooth
```

## Uso

- Clique esquerdo no ícone da barra: abre/fecha o painel.
- **Enter/Espaço**: conectar, desconectar ou parear a linha selecionada.
- **↑/↓** ou **j/k**: move a seleção.
- **x/Delete**: esquece o dispositivo (pede confirmação).
- **r**: reinicia a busca.
- **b**: liga/desliga o Bluetooth (pede confirmação se houver conectados).
- **R**: reinicia o adaptador e reconecta os dispositivos (pede confirmação).
- **Esc**: fecha o painel.

## Testes

```bash
make test
```

## Estrutura

```
manifest.json       manifesto do plugin (id: io.github.machadoah.omarchy-plugin-dente-azul)
Panel.qml           widget da barra + painel
Model.js            funções puras de classificação, erros e resultado da recuperação
recover.py          reinicia o adaptador e reconecta os dispositivos que estavam conectados
i18n/               catálogos en, pt e pt-BR
tests/              testes de Model.js, dos catálogos e do recover.py
```

## Licença

MIT. Veja [LICENSE](LICENSE).
