# sky-lab-vm

**Изолированная Linux-виртуальная машина для AI-агента — аналог «Sky»/Skydive, но в песочнице на вашем компьютере.**

Агент выполняет задачи в отдельной ВМ на QEMU с собственным рабочим столом и SSH, пока вы продолжаете работать на хосте. На **Windows** установка не требует ничего: один `sky-lab.cmd` сам скачивает портативные Python, QEMU и (при необходимости) OpenSSH в папку пользователя — без администратора, без UAC и без установки программ в систему.

В ВМ уже включены **Firefox ESR**, **LibreOffice** (Writer, Calc, Impress, Draw), шрифты DejaVu/Liberation, Xvfb + Openbox, `xdotool`, `scrot`, `xterm`, `xclip`. Для пользователя поднят **веб-интерфейс noVNC** на `http://127.0.0.1:6080/vnc.html` — можно смотреть экран ВМ и самостоятельно вводить пароли/секреты, не пересылая их агенту.

> Проект не связан с OpenAI. «Sky» — продукт компании Software Applications, купленной OpenAI; здесь — независимая open-source реализация идеи «агент в отдельной ВМ».

## Windows: установка в один шаг

1. Скачайте/клонируйте репозиторий (можно ZIP с GitHub).
2. Запустите в его папке:

```powershell
.\sky-lab.cmd
```

Или дважды щёлкните `sky-lab.cmd` в Проводнике.

Скрипт сам:
- скачает **портативный Python 3.12 embeddable** (~11 МБ) в `%LOCALAPPDATA%\sky-lab-vm\tools\python`;
- найдёт встроенный OpenSSH Client, а если его нет — скачает портативный Win32-OpenSSH в `%LOCALAPPDATA%\sky-lab-vm\tools\openssh`;
- скачает **портативный QEMU 11.2.0 для Windows x64** (~66 МБ) из [GitHub Release](https://github.com/ck3drz/sky-lab-vm/releases/tag/qemu-20261218) и распакует в `%LOCALAPPDATA%\sky-lab-vm\tools\qemu` — без установки и без прав администратора;
- скачает образ Debian 12 genericcloud (~330 МБ) и один раз настроит ВМ через cloud-init;

Первый `vm_use.py setup` ставит внутри ВМ браузер, LibreOffice и шрифты — это заметно больше данных, чем раньше (~1 ГБ пакетов), и может занять несколько минут. После запуска:
- установит навык `vm-use` в `%USERPROFILE%\.config\gigatool\skills\vm-use\`;
- создаст постоянный лаунчер `%LOCALAPPDATA%\sky-lab-vm\sky-lab.cmd`.

После этого перезапустите Мультитул, чтобы навык появился в списке. Никакой Python, QEMU, OpenSSH, браузер или офис на Windows вручную устанавливать не нужно. Нужен интернет при первом запуске и место на диске (ВМ + пакеты, ориентировочно 4–6 ГБ).

Проверка и дальнейшая работа:

```powershell
& "$env:LOCALAPPDATA\sky-lab-vm\sky-lab.cmd" status
& "$env:LOCALAPPDATA\sky-lab-vm\sky-lab.cmd" ui
& "$env:LOCALAPPDATA\sky-lab-vm\sky-lab.cmd" exec "uname -a"
```

Или из папки репозитория: `.\sky-lab.cmd status`, `.\sky-lab.cmd ui`, `.\sky-lab.cmd screenshot` и т. д.

**Про скорость.** Windows Hypervisor Platform (WHPX) — необязательное ускорение: без него ВМ работает на TCG (медленнее, но запускается без администратора). Если хотите быстрее и у вас есть права администратора, включите компонент «Платформа гипервизора Windows» и перезагрузитесь:

```powershell
Enable-WindowsOptionalFeature -Online -FeatureName HypervisorPlatform -All
```

После этого `vm_use.py` сам выберет WHPX, а при недоступности откатится на TCG.

## Визуальный интерфейс и секреты

Когда пользователю нужно самому посмотреть на экран ВМ или ввести пароль/2FA/секрет, агент запускает:

```bash
vm_use.py ui
```

и отдаёт пользователю ссылку:

```
http://127.0.0.1:6080/vnc.html?autoconnect=1&resize=scale
```

Окно noVNC открывается в обычном браузере хоста (клиент VNC устанавливать не нужно). Можно также попросить открыть автоматически: `vm_use.py ui --open`.

- Внутри ВМ `x11vnc` слушает только `127.0.0.1:5900`; noVNC/websockify отдаётся на `0.0.0.0:6080` внутри ВМ, а QEMU пробрасывает его только на `127.0.0.1:6080` хоста. Снаружи машины порт недоступен.
- Пароль на VNC не ставится: доступ есть только у локальных процессов на хосте. Если это важно, закройте лишние вкладки/программы и не пробрасывайте порт дальше.
- Пока пользователь вводит секреты в окне ВМ, агент должен **не выполнять ввод** и не печатать секреты в чат. После подтверждения пользователя — проверить состояние скриншотом/`active`/`exec`.

## Что внутри

- `sky-lab.cmd` + `scripts/windows-bootstrap.ps1` — установка для Windows без дополнительных программ.
- `scripts/vm_use.py` — CLI на Python 3 (только стандартная библиотека): `setup`, `status`, `ui`, `apps`, `start/stop`, `exec`, `launch`, `screenshot`, `active`, `click`, `type`, `key`, `clipboard`, `snapshot/restore`.
- `skills/vm-use/SKILL.md` — навык для AI-ассистентов (Мультитул, Claude Code, Codex и совместимых).
- `scripts/install.py` — устанавливает навык и скрипт в `~/.config/gigatool/skills/vm-use/`.
- `tests/` — юнит-тесты логики QEMU-аргументов, cloud-config, seed-сервера, автопоиска инструментов и упаковки.
- `NOTICE.md` — информация о лицензии портативного QEMU в GitHub Release.

## Как это работает

1. При первом запуске cloud-init получает `user-data`/`meta-data` по HTTP через SMBIOS (`ds=nocloud-net;s=http://10.0.2.2:PORT/`) — без `seed.iso` и без `genisoimage`. После установки пакетов создаётся маркер `.provisioned`.
2. В ВМ поднимаются `Xvfb :99` (1280×800), `openbox`, `x11vnc` и `noVNC/websockify`; пакеты `firefox-esr`, `libreoffice-writer`, `libreoffice-calc`, `libreoffice-impress`, `libreoffice-draw`, `libreoffice-gtk3`, шрифты и X11-утилиты устанавливаются cloud-init.
3. SSH — `127.0.0.1:2222` (пользователь `agent`, беспарольный sudo), веб-интерфейс — `127.0.0.1:6080`. Агент управляет ВМ через SSH: `screenshot` возвращает PNG, `click/type/key` используют `xdotool`, `exec` — обычный shell. Снапшоты холодные (`qemu-img snapshot`): ВМ останавливается, снимается/откатывается состояние, запускается снова.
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

### Обновление уже созданной ВМ

Если ВМ была создана до появления браузера/офиса/noVNC, установите новый набор пакетов и обновите helper:

```bash
python3 scripts/vm_use.py apps
python3 scripts/vm_use.py stop
python3 scripts/vm_use.py start
```

`apps` устанавливает Firefox ESR, LibreOffice, шрифты, `x11vnc`, `novnc`, `websockify` и обновляет `/usr/local/bin/vm-display-start`; `stop/start` нужен, чтобы QEMU применил новый проброс порта 6080 (если ВМ была запущена старой версией скрипта).

## Использование

Linux/macOS: `python3 ~/.config/gigatool/skills/vm-use/scripts/vm_use.py <команда>`.
Windows: `%LOCALAPPDATA%\sky-lab-vm\sky-lab.cmd <команда>`.

```bash
vm_use.py status
vm_use.py ui
vm_use.py ui --open
vm_use.py apps
vm_use.py start
vm_use.py exec "uname -a; free -m"
vm_use.py launch "firefox-esr https://example.com"
vm_use.py launch "libreoffice --writer"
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

- «Открой в ВМ Firefox, найди информацию и покажи скриншот».
- «Создай таблицу в LibreOffice Calc и сохрани `.xlsx`».
- «Мне нужно ввести пароль в браузере в ВМ — открой визуальный интерфейс, я введу сам».
- «Сделай снапшот before-task, выполни задачу, откатись при ошибке».

### Переменные окружения

| Переменная | По умолчанию | Назначение |
|---|---|---|
| `SKY_LAB_DIR` | `~/vms/sky-lab` | папка ВМ (диск, логи, pid) |
| `SKY_LAB_KEY` | `~/.ssh/sky-lab_ed25519` | SSH-ключ ВМ |
| `SKY_LAB_SSH_PORT` | `2222` | локальный порт SSH (проброс на 22 ВМ) |
| `SKY_LAB_WEB_PORT` | `6080` | локальный порт веб-интерфейса noVNC |
| `SKY_LAB_MEM` | `2048` | RAM ВМ, МБ (увеличено под браузер и офис) |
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

- ВМ не имеет доступа к файлам хоста (нет общих папок и проброса дисков); передача файлов — только через `exec`/stdin.
- Экран ВМ виртуальный (Xvfb `:99` 1280×800); смотреть его можно через noVNC `http://127.0.0.1:6080/vnc.html` или через `screenshot`. Звука и проброса USB нет.
- noVNC не имеет пароля и привязан к `127.0.0.1` хоста. Это доступ для локального пользователя; не публикуйте порт 6080 в сеть. Внутри ВМ `x11vnc` слушает только localhost.
- Сеть ВМ — QEMU user-mode NAT; SSH и noVNC проброшены только на loopback хоста. Из ВМ доступен адрес хоста `10.0.2.2` (loopback-сервисы хоста), поэтому не держите на loopback лишние сервисы.
- Снапшоты холодные: `snapshot`/`restore` перезапускают ВМ, это занимает десятки секунд.
- Диск ВМ не шифруется (qcow2 под пользователем хоста); не храните там лишние секреты. Пароли/2FA вводите через noVNC самостоятельно, а не через агента.
- Память ВМ по умолчанию 2048 МБ под браузер и LibreOffice; на слабом хосте можно уменьшить `SKY_LAB_MEM=1536` (но браузер и офис могут работать медленнее). Нет GPU-ускорения и 3D.
- Автообновлений нет: пакеты Debian ставятся при первом cloud-init; QEMU/Python/OpenSSH зафиксированы в bootstrap. Обновляйте ВМ вручную (`vm_use.py exec "sudo apt-get update && sudo apt-get upgrade -y"`).
- Навык `vm-use` не заменяет встроенный Computer Use Multitool и не даёт агенту доступа к рабочему столу хоста.

## Тесты

```bash
python3 -m unittest discover -s tests -v
```

Проверяются формирование команд QEMU для KVM/WHPX/TCG, пробросы SSH/noVNC, cloud-config с браузером и офисом, helper с x11vnc/websockify, seed HTTP-сервер, проверка PID, автопоиск портативных инструментов и наличие Windows-bootstrap. Реальный прогон ВМ требует QEMU и виртуализации; Windows-ветка проверена юнит-тестами и статической проверкой скриптов.

## Лицензия

MIT — см. [LICENSE](LICENSE). Сторонние компоненты — см. [NOTICE.md](NOTICE.md).
