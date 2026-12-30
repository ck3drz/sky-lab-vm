# sky-lab-vm

**Изолированная Linux-виртуальная машина для AI-агента — аналог «Sky»/Skydive, но в песочнице на вашем компьютере.**

Агент выполняет задачи в отдельной ВМ на QEMU (свой экран, свой рабочий стол, свой SSH), пока вы продолжаете работать на хосте. Работает на **Windows**, **Linux** и **macOS**; X11 на хосте не нужен — X11 (Xvfb + Openbox) живёт только внутри ВМ.

> Проект не связан с OpenAI. «Sky» — продукт компании Software Applications, купленной OpenAI; здесь — независимая open-source реализация идеи «агент в отдельной ВМ».

## Что внутри

- `scripts/vm_use.py` — один CLI на Python 3 (только стандартная библиотека): `setup`, `start/stop`, `exec`, `launch`, `screenshot`, `active`, `click`, `type`, `key`, `clipboard`, `snapshot/restore`.
- `skills/vm-use/SKILL.md` — навык для AI-ассистентов (Мультитул, Claude Code, Codex и совместимых): учит агента работать с ВМ, проверять результат скриншотами и не трогать хост.
- `scripts/install.py` — устанавливает навык и скрипт в `~/.config/gigatool/skills/vm-use/`.
- `tests/` — юнит-тесты логики QEMU-аргументов, cloud-config и seed-сервера.

## Как это работает

1. `setup` скачивает официальный **Debian 12 genericcloud** образ (~330 МБ), создаёт SSH-ключ `~/.ssh/sky-lab_ed25519` и qcow2-диск на 23 ГБ.
2. При первом запуске cloud-init получает `user-data`/`meta-data` по HTTP через SMBIOS (`ds=nocloud-net;s=http://10.0.2.2:PORT/`) — **без seed.iso и без genisoimage**, одинаково на Windows и Linux. После установки пакетов создаётся маркер `.provisioned`.
3. В ВМ поднимаются `Xvfb :99` (1280×800) и `openbox`; `xdotool`, `scrot`, `xterm`, `xclip` уже установлены. SSH — `127.0.0.1:2222`, пользователь `agent` с беспарольным sudo.
4. Агент управляет ВМ через SSH: `screenshot` возвращает PNG, `click/type/key` используют `xdotool`, `exec` — обычный shell. Снапшоты холодные (`qemu-img snapshot`): ВМ останавливается, снимается/откатывается состояние, запускается снова.

## Требования

- **Python 3.9+** (стандартная библиотека, pip не нужен).
- **QEMU** (8+): `qemu-system-x86_64` и `qemu-img`.
- **OpenSSH Client** (`ssh`, `ssh-keygen`):
  - Windows 10/11: компонент «Клиент OpenSSH» (обычно уже установлен);
  - Linux: пакет `openssh-client`.
- **Виртуализация:**
  - **Windows:** включите компонент «Платформа гипервизора Windows» (Windows Hypervisor Platform) в «Компоненты Windows» или в PowerShell от администратора:
    ```powershell
    Enable-WindowsOptionalFeature -Online -FeatureName HypervisorPlatform -All
    ```
    после чего перезагрузитесь. Без WHPX скрипт упадёт на медленный TCG-режим (работает, но очень медленно).
  - **Linux:** KVM и доступ к `/dev/kvm` (обычно добавьте пользователя в группу `kvm` или `input`).
  - **macOS:** QEMU с HVF (обычно работает из коробки).
- **Ресурсы:** ~25 ГБ свободного диска (qcow2 растёт по мере использования), 1,5–2 ГБ RAM для ВМ. На слабой машине оставьте хосту запас RAM; при необходимости уменьшите `SKY_LAB_MEM`.
- Windows: QEMU ставится с [qemu.weilnetz.de](https://qemu.weilnetz.de/w64/) или [qemu.org/download](https://www.qemu.org/download/#windows). Если `qemu-system-x86_64.exe` не в PATH — задайте `QEMU_BIN` (см. ниже).

## Быстрый старт

### Windows (PowerShell)

```powershell
git clone <URL-репозитория> sky-lab-vm
cd sky-lab-vm
py -3 scripts\vm_use.py setup
py -3 scripts\install.py
```

`setup` скачает образ и один раз настроит ВМ (первый запуск может занять несколько минут: cloud-init ставит пакеты). После `install.py` перезапустите Мультитул/другой агент, чтобы навык `vm-use` появился в списке.

### Linux / macOS

```bash
git clone <URL-репозитория> sky-lab-vm
cd sky-lab-vm
python3 scripts/vm_use.py setup
python3 scripts/install.py
```

Проверка: `python3 scripts/vm_use.py status`.

## Использование

Пусть `V=~/.config/gigatool/skills/vm-use/scripts/vm_use.py` (Windows: `py -3 $env:USERPROFILE\.config\gigatool\skills\vm-use\scripts\vm_use.py`).

```bash
python3 $V status
python3 $V start
python3 $V exec "uname -a; free -m"
python3 $V launch "xterm -geometry 80x24+40+40"
python3 $V active
python3 $V screenshot
python3 $V type "привет"
python3 $V key Return
python3 $V click --at 640 400
python3 $V clipboard set "текст"
python3 $V snapshot base-clean
python3 $V restore base-clean
python3 $V snapshots
python3 $V stop
```

Примеры для агента:

- «Сделай скриншот окна в ВМ и опиши, что видно».
- «Открой xterm в ВМ, выполни `python3 --version` и покажи вывод».
- «Сделай снапшот before-task, выполни задачу, откатись при ошибке».

### Переменные окружения

| Переменная | По умолчанию | Назначение |
|---|---|---|
| `SKY_LAB_DIR` | `~/vms/sky-lab` | папка ВМ (диск, логи, pid) |
| `SKY_LAB_KEY` | `~/.ssh/sky-lab_ed25519` | SSH-ключ ВМ |
| `SKY_LAB_SSH_PORT` | `2222` | локальный порт SSH (проброс на 22 ВМ) |
| `SKY_LAB_MEM` | `1536` | RAM ВМ, МБ |
| `SKY_LAB_SMP` | `2` | vCPU ВМ |
| `SKY_LAB_ACCEL` | авто | список ускорений через запятую, например `whpx,tcg` или `kvm` |
| `SKY_LAB_CLOUD_INIT_TIMEOUT` | `1800` | ожидание cloud-init при первом запуске, с |
| `SKY_LAB_IMAGE_URL` | Debian 12 cloud | URL базового образа |
| `QEMU_BIN` | автопоиск | путь к `qemu-system-x86_64(.exe)` или папке QEMU |
| `QEMU_IMG` | автопоиск | путь к `qemu-img(.exe)` или папке QEMU |

Пример для Windows, если QEMU установлен в нестандартное место:

```powershell
$env:QEMU_BIN = "C:\Program Files\qemu\qemu-system-x86_64.exe"
py -3 scripts\vm_use.py setup
```

## Windows: подводные камни

- Без WHPX ВМ запустится на TCG и будет очень медленной; включите `HypervisorPlatform` и перезагрузитесь.
- QEMU на Windows запускается скриптом как отдельный процесс без `-daemonize`; пути к диску и логам относительные (рабочая папка — папка ВМ), чтобы не ломаться на `C:\`.
- Если `ssh`/`ssh-keygen` не найдены, включите компонент «Клиент OpenSSH».
- Скрипт не использует ISO/genisoimage и не требует WSL2.
- Если ВМ не стартует, посмотрите `%USERPROFILE%\vms\sky-lab\qemu.log` и `serial.log`; для диагностики можно задать `SKY_LAB_ACCEL=tcg`.

## Ограничения и безопасность

- ВМ не имеет доступа к файлам хоста (нет общих папок и проброса дисков).
- Экран ВМ виртуальный (Xvfb `:99`), не отображается на рабочем столе хоста; смотреть — через `screenshot`.
- Снапшоты холодные: `snapshot`/`restore` перезапускают ВМ, это занимает десятки секунд.
- По умолчанию в ВМ нет браузера; при необходимости поставьте его командой `exec` (например, `sudo apt-get update && sudo apt-get install -y firefox-esr`) и учитывайте ограничение RAM.
- Не храните в ВМ секреты без необходимости; не отключайте изоляцию сети без понимания последствий.
- Навык `vm-use` не заменяет встроенный Computer Use Multitool и не даёт агенту доступа к рабочему столу хоста.

## Тесты

```bash
python3 -m unittest discover -s tests -v
```

Проверяются формирование команд QEMU для KVM/WHPX/TCG, cloud-config, seed HTTP-сервер и проверка PID. Реальный прогон ВМ требует QEMU и виртуализации.

## Лицензия

MIT — см. [LICENSE](LICENSE).
