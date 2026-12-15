# Dente Azul

Centro de controle de Bluetooth para a barra do [Omarchy](https://omarchy.org/).

O plugin `dente-azul` mostra o estado do adaptador na barra e abre um painel
para gerenciar seus dispositivos, com feedback real de cada ação — quando algo
falha (pareamento recusado, dispositivo fora de alcance, conexão travada), o
painel mostra a mensagem e uma dica de como resolver.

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
- **i18n**: inglês, português (pt e pt-BR), seguindo o idioma do Omarchy.

## Instalação

Instalação direto do repositório remoto, pelo próprio CLI do Omarchy:

```bash
omarchy plugin add https://github.com/machadoah/dente-azul.git --enable
```

O plugin entra na barra; se quiser garantir a posição:

```bash
omarchy bar put dente-azul --section right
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
cd ~/Projects/dente-azul
make install
omarchy plugin enable dente-azul
omarchy bar put dente-azul --section right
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
manifest.json       manifesto do plugin (id: dente-azul)
Panel.qml           widget da barra + painel
Model.js            funções puras de classificação, erros e resultado da recuperação
recover.py          reinicia o adaptador e reconecta os dispositivos que estavam conectados
i18n/               catálogos en, pt e pt-BR
tests/              testes de Model.js, dos catálogos e do recover.py
```

## Licença

MIT. Veja [LICENSE](LICENSE).
