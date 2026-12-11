# PUKEY GODDESS SHOT TRICK — Trainer (FLiNG-style)

Trainer offline para **PUKEY GODDESS SHOT TRICK** (Steam AppID **4150720**, também listado como *Drunken Goddess Reflux*).
Unreal Engine 5.8, módulo nativo `Bacchus`.

Interface no estilo FLiNG: capa do jogo à esquerda, processo/ID ao vivo, hotkeys `Ctrl+Num` / `Alt+Num`, toggles e botões APPLY.
`Ctrl+Shift+Home` liga/desliga o sistema de hotkeys.

## Funções

### Aplicadas direto no save (com backup automático `.bak`)
| Hotkey | Função | O que faz |
|---|---|---|
| `Alt+Num 1` | **Edit Money 999999** | `Coins = 999999` no `GameData.sav` |
| `Alt+Num 5` | **Unlock All Endings** | `AchievedEndingIDs = 1..9` (editável no Save Editor) |
| `Alt+Num 4` | **Unlock All Cards** | `SkillItemRanks`/`SeenSkillRanks` para os 18 IDs dos assets |
| `Ctrl+Num 6` | **Instant Round Win** | Avança `ClearRoundIndex`, `LevelWinCount` e `EachRoundWinCounts` |
| `Alt+Num 7` | **Instant Make Her Spill** | `bHasWonAgainstFam = True` |

> Feche o jogo antes de usar qualquer função de save (o jogo sobrescreve o save ao sair).

### Guiadas pelo Scanner de memória (badge `!`)
| Hotkey | Função | Variável real no exe |
|---|---|---|
| `Ctrl+Num 1` | No Soul Loss (Infinite Soul) | Soul exibido na UI |
| `Ctrl+Num 2` | Freeze Your Intoxication | `CurrentAlcohol` |
| `Ctrl+Num 3` | Reveal All Drink Proofs | prova/conteúdo do drink |
| `Ctrl+Num 4` | Unlimited Drunken Tricks | usos de Trick restantes |
| `Ctrl+Num 5` | No Trick Cooldown | cooldown do Trick |
| `Ctrl+Num 7` | Rig the Roulette (Safe Pick) | resultado da roleta |
| `Ctrl+Num 8` | Set Game Speed `< 2.5 >` | float de velocidade (time dilation) |
| `Alt+Num 2` | Edit Soul 9999 | Soul exibido na UI |
| `Alt+Num 3` | Infinite Card Draws | compras/cartas restantes |
| `Alt+Num 6` | Max Femme Intoxication | `FamCurrentAlcohol` |
| `Alt+Num 8` | Luck Multiplier `< 2.0 >` | float de sorte/multiplicador |

Ao ligar um toggle `!`, o trainer abre a aba **Scanner** com o passo a passo daquela variável:
**First Scan** com o valor do HUD → mude o valor no jogo → **Next Increased/Decreased/Unchanged** → **Congelar único resultado**.
Endereços mudam a cada execução do jogo (objetos UE/GC), por isso não há offset fixo — é o mesmo princípio de um Cheat Engine table, com guia por função.

### Extras
- **Save Editor** completo: coins, level/XP, AlcoholMax, bebidas desbloqueadas, souls, chaves, backups (`.bak` + ZIP)
- **Config do jogo**: efeito de tela de embriaguez, volumes, FPS, resolução/janela — via `GameUserSettings.ini`
- **Scanner**: int/float, exact/increased/decreased/unchanged, freeze list (rodar como Administrador)

## Uso

1. Baixe `PUKEYTrainer.exe` na aba **Releases** (offline, sem instalador nenhum).
2. Rode como Administrador.
3. Hotkeys `Ctrl+Num` / `Alt+Num` (teclado numérico) ou clique nos toggles.
4. Para funções de save: feche o jogo antes.

## Arquivos do jogo editados

- Save: `%LOCALAPPDATA%\LocalLow\AllianceArts\PUKEY_GODDESS_SHOT_TRICK\GameData.sav` (`GVAS` UE5.8, classe `Bacchus.BCS_SaveGame`)
- Config: `%LOCALAPPDATA%\PUKEY_GODDESS_SHOT_TRICK\Saved\Config\Windows\GameUserSettings.ini`

## Build (do código-fonte)

Requisitos: Python 3.12+, Windows.

```bash
pip install pillow numpy pyinstaller
pyinstaller --onefile --windowed --name PUKEYTrainer trainer.py
```

CLI útil:

```bash
python trainer.py --dump-save     # despeja o GameData.sav/SystemData.sav como JSON
python trainer.py --selftest      # testa parser/edições numa cópia em memória (não toca no save real)
python trainer.py --set-int Coins=999999
```

A capa (`cover.png`) é opcional: o trainer funciona sem ela. Para incluí-la no exe,
converta o `library_header.jpg` (460×215) do cache da Steam (`appcache\librarycache\4150720\...\library_header.jpg`) para PNG e use `--add-data "cover.png;."`.

## Aviso

Trainer gratuito feito pela comunidade, **sem afiliação** com a Alliance Arts, WHO YOU ou FLiNG.
Use por sua conta e risco; backups automáticos são criados antes de qualquer edição de save.

Maintainer: @JHONSMAR
