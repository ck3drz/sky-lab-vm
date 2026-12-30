# sky-lab-vm

**Изолированная Linux-виртуальная машина для AI-агента — аналог «Sky»/Skydive, но в песочнице на вашем компьютере.**

Агент выполняет задачи в отдельной ВМ на QEMU (свой экран, свой рабочий стол, свой SSH), пока вы продолжаете работать на хосте. На **Windows** установка не требует вообще ничего: один `sky-lab.cmd` сам скачивает портативные Python, QEMU и (при необходимости) OpenSSH в папку пользователя — без администратора, без UAC и без установки программ в систему. X11 на хосте не нужен — Xvfb + Openbox живут только внутри ВМ.

> Проект не связан с OpenAI. «Sky» — продукт компании Software Applications, купленной OpenAI; здесь — независимая open-source реализация идеи «агент в отдельной ВМ».

## Windows: установка в один шаг

1. Скачайте/клонируйте репозиторий (можно просто ZIP с GitHub).
2. Запустите в его папке:

```powershell
.\sky-lab.cmd
```

Или дважды щёлкните `sky-lab.cmd` в Проводнике.

Скрипт сам:
- скачает **портативный Python 3.12 embeddable** (~11 МБ) в `%LOCALAPPDATA%\sky-lab-vm\tools\python`;
- найдёт встроенный OpenSSH Client, а если его нет — скачает портативный Win32-OpenSSH в `%LOCALAPPDATA%\sky-lab-vm\tools\openssh`;
- скачает **портативный QEMU 11.2.0 для Windows x64** (~66 МБ) из [GitHub Release](https://github.com/ck3drz/sky-lab-vm/releases/tag/qemu-20261218) и распакует в `%LOCALAPPDATA%\sky-lab-vm\tools\qemu` — **без установки и без прав администратора**;
- скачает образ Debian 12 genericcloud (~330 МБ) и один раз настроит ВМ через cloud-init;
- установит навык `vm-use` в `%USERPROFILE%\.config\gigatool\skills\vm-use\`;
- создаст постоянный лаунчер `%LOCALAPPDATA%\sky-lab-vm\sky-lab.cmd`.

После этого перезапустите Мультитул, чтобы навык появился в списке. Никакой Python, QEMU, OpenSSH или X11 на Windows вручную устанавливать не нужно. Нужен только интернет при первом запуске и ~3 ГБ на диске (плюс место под ВМ, qcow2 растёт по мере работы).

Проверка и дальнейшая работа:

```powershell
& "$env:LOCALAPPDATA\sky-lab-vm\sky-lab.cmd" status
& "$env:LOCALAPPDATA\sky-lab-vm\sky-lab.cmd" exec "uname -a"
```

Или из папки репозитория: `.\sky-lab.cmd status`, `.\sky-lab.cmd screenshot` и т. д.

**Про скорость.** Windows Hypervisor Platform (WHPX) — необязательное ускорение: без него ВМ работает на TCG (медленнее, но запускается без администратора). Если хотите быстрее и у вас есть права администратора, включите компонент «Платформа гипервизора Windows» и перезагрузитесь:

```powershell
Enable-WindowsOptionalFeature -Online -FeatureName HypervisorPlatform -All
```

После этого `vm_use.py` сам выберет WHPX, а при недоступности откатится на TCG.

## Что внутри

- `sky-lab.cmd` + `scripts/windows-bootstrap.ps1` — установка для Windows без дополнительных программ.
- `scripts/vm_use.py` — один CLI на Python 3 (только стандартная библиотека): `setup`, `start/stop`, `exec`, `launch`, `screenshot`, `active`, `click`, `type`, `key`, `clipboard`, `snapshot/restore`.
- `skills/vm-use/SKILL.md` — навык для AI-ассистентов (Мультитул, Claude Code, Codex и совместимых).
- `scripts/install.py` — устанавливает навык и скрипт в `~/.config/gigatool/skills/vm-use/`.
- `tests/` — юнит-тесты логики QEMU-аргументов, cloud-config, seed-сервера, автопоиска инструментов и упаковки.
- `NOTICE.md` — информация о лицензии портативного QEMU в GitHub Release.

## Как это работает

1. При первом запуске cloud-init получает `user-data`/`meta-data` по HTTP через SMBIOS (`ds=nocloud-net;s=http://10.0.2.2:PORT/`) — без `seed.iso` и без `genisoimage`. После установки пакетов создаётся маркер `.provisioned`.
2. В ВМ поднимаются `Xvfb :99` (1280×800) и `openbox`; `xdotool`, `scrot`, `xterm`, `xclip` уже установлены. SSH — `127.0.0.1:2222`, пользователь `agent` с беспарольным sudo.
3. Агент управляет ВМ через SSH: `screenshot` возвращает PNG, `click/type/key` используют `xdotool`, `exec` — обычный shell. Снапшоты холодные (`qemu-img snapshot`): ВМ останавливается, снимается/откатывается состояние, запускается снова.
4. На Windows `vm_use.py` находит портативные инструменты в `%LOCALAPPDATA%\sky-lab-vm\tools` и не требует установки QEMU/Python в систему.

## Linux и macOS

На Linux/macOS нужны системные `python3`, `qemu-system-x86_64`/`qemu-img` и `ssh`/`ssh-keygen` (на Linux — KVM и доступ к `/dev/kvm`, на macOS — HVF). Установка:

```bash
git clone <URL-репозитория> sky-lab-vm
cd sky-lab-vm
python3 scripts/vm_use.py setup
python3 scripts/install.py
```

Проверка: `python3 scripts/vm_use.py status`. На Linux/macOS портативные QEMU/Python из Windows-релиза не используются.

## Использование

Linux/macOS: `python3 ~/.config/gigatool/skills/vm-use/scripts/vm_use.py <команда>`.
Windows: `%LOCALAPPDATA%\sky-lab-vm\sky-lab.cmd <команда>`.

```bash
vm_use.py status
vm_use.py start
vm_use.py exec "uname -a; free -m"
vm_use.py launch "xterm -geometry 80x24+40+40"
vm_use.py active
vm_use.py screenshot
vm_use.py type "привет"
vm_use.py key Return
vm_use.py click --at 640 400
vm_use.py clipboard set "текст"
vm_use.py snapshot base-clean
vm_use.py restore base-clean
vm_use.py snapshots
vm_use.py stop
```

Примеры задач для агента:

- «Сделай скриншот экрана ВМ и опиши, что видно».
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
| `SKY_LAB_TOOLS` | `%LOCALAPPDATA%\sky-lab-vm\tools` (Win) / `~/.sky-lab-vm/tools` | где искать портативные инструменты |
| `QEMU_BIN` | автопоиск | путь к `qemu-system-x86_64(.exe)` или папке QEMU |
| `QEMU_IMG` | автопоиск | путь к `qemu-img(.exe)` или папке QEMU |
| `SKY_LAB_SSH` / `SKY_LAB_SSH_KEYGEN` | автопоиск | путь к `ssh` и `ssh-keygen` |

## Windows: детали

- Портативный QEMU лежит в GitHub Release `qemu-20261218` и распаковывается в `%LOCALAPPDATA%\sky-lab-vm\tools\qemu`; в архив входят `qemu-system-x86_64.exe`, `qemu-img.exe`, нужные DLL и x86_64-firmware. `sky-lab.cmd` проверяет SHA-256 архива.
- Если скачать портативный архив не удалось (например, у форка нет релиза), bootstrap откатывается к официальному установщику QEMU (потребует UAC/администратора). При обычной работе права администратора не нужны.
- Портативный Python 3.12 embeddable не ставится в систему и не меняет PATH; его использует только лаунчер `sky-lab.cmd`.
- Если встроенный OpenSSH отсутствует, Portable OpenSSH распаковывается в `%LOCALAPPDATA%\sky-lab-vm\tools\openssh`; служба `sshd` не нужна.
- Если ВМ не стартует, смотрите `%USERPROFILE%\vms\sky-lab\qemu.log` и `serial.log`; для диагностики можно задать `SKY_LAB_ACCEL=tcg`.
- Для запуска `vm_use.py` напрямую (для разработки) можно указать `QEMU_BIN`, `QEMU_IMG`, `SKY_LAB_TOOLS` вручную; обычным пользователям это не нужно.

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

Проверяются формирование команд QEMU для KVM/WHPX/TCG, cloud-config, seed HTTP-сервер, проверка PID, автопоиск портативных инструментов и наличие Windows-bootstrap. Реальный прогон ВМ требует QEMU и виртуализации; Windows-ветка проверена юнит-тестами и статической проверкой скриптов.

## Лицензия

MIT — см. [LICENSE](LICENSE). Сторонние компоненты — см. [NOTICE.md](NOTICE.md).
