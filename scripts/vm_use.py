#!/usr/bin/env python3
"""sky-lab-vm — isolated Linux VM for an AI computer-use agent.

Cross-platform controller: Linux (KVM), Windows (WHPX, TCG fallback),
macOS (HVF, TCG fallback). Standard library only + QEMU + OpenSSH client.
"""
from __future__ import annotations

import argparse
import base64
import ctypes
import functools
import http.server
import json
import os
import platform
import shlex
import shutil
import socket
import ssl
import subprocess
import sys
import threading
import time
import urllib.request
from datetime import datetime
from pathlib import Path

HOME = Path.home()
IS_WIN = os.name == "nt"
IS_MAC = sys.platform == "darwin"
IS_LINUX = sys.platform.startswith("linux")


def _env_int(name, default):
    try:
        return int(os.environ.get(name, str(default)))
    except ValueError:
        return default


VM_DIR = Path(os.environ.get("SKY_LAB_DIR", str(HOME / "vms" / "sky-lab"))).expanduser()
KEY = Path(os.environ.get("SKY_LAB_KEY", str(HOME / ".ssh" / "sky-lab_ed25519"))).expanduser()
SSH_PORT = _env_int("SKY_LAB_SSH_PORT", 2222)
WEB_PORT = _env_int("SKY_LAB_WEB_PORT", 6080)
VM_MEM = _env_int("SKY_LAB_MEM", 2048)
VM_SMP = _env_int("SKY_LAB_SMP", 2)
CLOUD_INIT_TIMEOUT = _env_int("SKY_LAB_CLOUD_INIT_TIMEOUT", 1800)
DISPLAY = ":99"
UI_URL = "http://127.0.0.1:%d/vnc.html?autoconnect=1&resize=scale" % WEB_PORT
IMAGE_URL = os.environ.get(
    "SKY_LAB_IMAGE_URL",
    "https://cloud.debian.org/images/cloud/bookworm/latest/debian-12-genericcloud-amd64.qcow2",
)
BASE_IMAGE = VM_DIR / "debian-12-genericcloud-amd64.qcow2"
DISK = VM_DIR / "sky-lab.qcow2"
USER_DATA = VM_DIR / "user-data"
META_DATA = VM_DIR / "meta-data"
MARKER = VM_DIR / ".provisioned"
PIDFILE = VM_DIR / "sky-lab.pid"
KNOWN_HOSTS = VM_DIR / "known_hosts"
SERIAL_LOG = VM_DIR / "serial.log"
QEMU_LOG = VM_DIR / "qemu.log"
OUT_DIR = Path("/tmp/gigatool/vm-use") if not IS_WIN else Path.home() / "AppData" / "Local" / "Temp" / "gigatool-vm-use"
if IS_WIN:
    _default_tools = Path(os.environ.get("LOCALAPPDATA", str(HOME / "AppData" / "Local"))) / "sky-lab-vm" / "tools"
else:
    _default_tools = HOME / ".sky-lab-vm" / "tools"
TOOLS_DIR = Path(os.environ.get("SKY_LAB_TOOLS", str(_default_tools))).expanduser()

DEFAULT_PACKAGES = [
    "xvfb",
    "openbox",
    "xdotool",
    "scrot",
    "xterm",
    "xclip",
    "x11-utils",
    "x11-xserver-utils",
    "xfonts-base",
    "fonts-dejavu-core",
    "fonts-liberation",
    "dbus-x11",
    "firefox-esr",
    "libreoffice-writer",
    "libreoffice-calc",
    "libreoffice-impress",
    "libreoffice-draw",
    "libreoffice-gtk3",
    "libreoffice-l10n-ru",
    "x11vnc",
    "novnc",
    "websockify",
    "curl",
    "ca-certificates",
]
DISPLAY_HELPER = """#!/bin/sh
export DISPLAY=:99
if ! pgrep -f 'Xvfb :99' >/dev/null 2>&1; then
  nohup Xvfb :99 -screen 0 1280x800x24 -nolisten tcp >/tmp/xvfb.log 2>&1 &
  sleep 1
fi
if ! pgrep -x openbox >/dev/null 2>&1; then
  DISPLAY=:99 nohup openbox >/tmp/openbox.log 2>&1 &
  sleep 1
fi
if command -v x11vnc >/dev/null 2>&1 && ! pgrep -x x11vnc >/dev/null 2>&1; then
  nohup x11vnc -display :99 -localhost -forever -shared -nopw -rfbport 5900 >/tmp/x11vnc.log 2>&1 &
  sleep 1
fi
if command -v websockify >/dev/null 2>&1 && ! pgrep -f 'websockify.*6080' >/dev/null 2>&1; then
  nohup websockify --web=/usr/share/novnc 0.0.0.0:6080 127.0.0.1:5900 >/tmp/novnc.log 2>&1 &
  sleep 1
fi
"""


class VmUseError(RuntimeError):
    pass


def emit(data):
    print(json.dumps(data, ensure_ascii=False, indent=2))


def which_or_raise(names, what):
    if isinstance(names, str):
        names = [names]
    for name in names:
        found = shutil.which(name)
        if found:
            return found
    raise VmUseError("не найдено: %s. Установи %s и добавь в PATH." % (names[0], what))


def _which_any(names):
    for name in names:
        found = shutil.which(name)
        if found:
            return found
    return None


def _windows_program_dirs():
    if not IS_WIN:
        return []
    dirs = []
    for env_name in ("ProgramFiles", "ProgramFiles(x86)"):
        value = os.environ.get(env_name)
        if value:
            dirs.append(Path(value) / "qemu")
    local = os.environ.get("LOCALAPPDATA")
    if local:
        dirs.append(Path(local) / "Programs" / "qemu")
    dirs.append(HOME / "scoop" / "apps" / "qemu" / "current")
    return dirs


def _qemu_candidate_dirs():
    dirs = [TOOLS_DIR / "qemu"]
    dirs.extend(_windows_program_dirs())
    return dirs


def find_qemu():
    explicit = os.environ.get("QEMU_BIN")
    binary = "qemu-system-x86_64.exe" if IS_WIN else "qemu-system-x86_64"
    if explicit:
        path = Path(explicit).expanduser()
        if path.is_dir():
            candidate = path / binary
            if candidate.exists():
                return str(candidate)
        elif path.exists():
            return str(path)
        raise VmUseError("QEMU_BIN указывает на несуществующий путь: %s" % explicit)
    names = ["qemu-system-x86_64.exe", "qemu-system-x86_64"] if IS_WIN else ["qemu-system-x86_64"]
    found = _which_any(names)
    if found:
        return found
    for directory in _qemu_candidate_dirs():
        candidate = directory / binary
        if candidate.is_file():
            return str(candidate)
    raise VmUseError(
        "не найден qemu-system-x86_64. На Windows запусти sky-lab.cmd (он скачает портативный QEMU), "
        "иначе установи QEMU или задай QEMU_BIN."
    )


def find_qemu_img():
    explicit = os.environ.get("QEMU_IMG")
    binary = "qemu-img.exe" if IS_WIN else "qemu-img"
    if explicit:
        path = Path(explicit).expanduser()
        if path.is_file():
            return str(path)
        if path.is_dir():
            candidate = path / binary
            if candidate.exists():
                return str(candidate)
        raise VmUseError("QEMU_IMG указывает на несуществующий путь: %s" % explicit)
    names = ["qemu-img.exe", "qemu-img"] if IS_WIN else ["qemu-img"]
    found = _which_any(names)
    if found:
        return found
    for directory in _qemu_candidate_dirs():
        candidate = directory / binary
        if candidate.is_file():
            return str(candidate)
    try:
        beside = Path(find_qemu()).parent / binary
        if beside.is_file():
            return str(beside)
    except VmUseError:
        pass
    raise VmUseError("не найден qemu-img; установи QEMU или задай QEMU_IMG.")


def _openssh_candidate_dirs():
    dirs = []
    if IS_WIN:
        dirs.append(Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "OpenSSH")
    dirs.append(TOOLS_DIR / "openssh")
    return dirs


def _find_openssh_file(filename):
    for directory in _openssh_candidate_dirs():
        if not directory.is_dir():
            continue
        direct = directory / filename
        if direct.is_file():
            return str(direct)
        for pattern in ("*/" + filename, "*/*/" + filename):
            for found in directory.glob(pattern):
                if found.is_file():
                    return str(found)
    return None


def find_ssh():
    explicit = os.environ.get("SKY_LAB_SSH")
    if explicit and Path(explicit).is_file():
        return str(Path(explicit))
    found = _find_openssh_file("ssh.exe")
    if found:
        return found
    names = ["ssh.exe", "ssh"] if IS_WIN else ["ssh"]
    found = _which_any(names)
    if found:
        return found
    raise VmUseError(
        "не найден ssh. На Windows запусти sky-lab.cmd (он скачает портативный OpenSSH при необходимости), "
        "иначе включи OpenSSH Client."
    )


def find_ssh_keygen():
    explicit = os.environ.get("SKY_LAB_SSH_KEYGEN")
    if explicit and Path(explicit).is_file():
        return str(Path(explicit))
    found = _find_openssh_file("ssh-keygen.exe")
    if found:
        return found
    try:
        beside = Path(find_ssh()).parent / ("ssh-keygen.exe" if IS_WIN else "ssh-keygen")
        if beside.is_file():
            return str(beside)
    except VmUseError:
        pass
    names = ["ssh-keygen.exe", "ssh-keygen"] if IS_WIN else ["ssh-keygen"]
    found = _which_any(names)
    if found:
        return found
    raise VmUseError("не найден ssh-keygen; включи OpenSSH Client или запусти sky-lab.cmd.")


def run_local(cmd, *, input_text=None, timeout=60, check=True, cwd=None):
    try:
        proc = subprocess.run(
            cmd,
            input=input_text,
            encoding="utf-8",
            errors="replace",
            capture_output=True,
            timeout=timeout,
            cwd=str(cwd) if cwd else None,
        )
    except FileNotFoundError:
        raise VmUseError("не найдена команда: %s" % cmd[0])
    except subprocess.TimeoutExpired:
        raise VmUseError("таймаут команды: %s" % " ".join(str(c) for c in cmd))
    if check and proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        raise VmUseError(
            "команда завершилась с кодом %d (%s): %s"
            % (proc.returncode, " ".join(str(c) for c in cmd), detail)
        )
    return proc


def read_pid():
    try:
        return int(PIDFILE.read_text().strip())
    except (OSError, ValueError):
        return None


def pid_alive(pid):
    if not pid or pid <= 0:
        return False
    if IS_WIN:
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x1000, False, int(pid))
        if not handle:
            return False
        try:
            code = ctypes.c_ulong()
            ok = kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
            return bool(ok) and code.value == 259
        finally:
            kernel32.CloseHandle(handle)
    if IS_LINUX:
        try:
            stat = Path("/proc/%d/stat" % pid).read_text()
            state = stat.rsplit(")", 1)[1].split()[0]
            if state == "Z":
                return False
        except (OSError, IndexError):
            pass
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def is_running():
    return pid_alive(read_pid())


def ssh_base():
    return [
        find_ssh(),
        "-i",
        str(KEY),
        "-p",
        str(SSH_PORT),
        "-o",
        "BatchMode=yes",
        "-o",
        "ConnectTimeout=5",
        "-o",
        "StrictHostKeyChecking=no",
        "-o",
        "UserKnownHostsFile=%s" % KNOWN_HOSTS,
        "%s@%s" % ("agent", "127.0.0.1"),
    ]


def ssh_exec(command, *, input_text=None, timeout=60):
    return subprocess.run(
        ssh_base() + [command],
        input=input_text,
        encoding="utf-8",
        errors="replace",
        capture_output=True,
        timeout=timeout,
    )


def ssh_ok(timeout=6):
    if not is_running():
        return False
    try:
        return ssh_exec("true", timeout=timeout).returncode == 0
    except (subprocess.TimeoutExpired, OSError, VmUseError):
        return False


def wait_ssh(timeout=120):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if ssh_ok(timeout=5):
            return True
        time.sleep(2)
    return False


def default_accels():
    override = os.environ.get("SKY_LAB_ACCEL")
    if override:
        return [item.strip() for item in override.split(",") if item.strip()]
    if IS_WIN:
        return ["whpx", "tcg"]
    if IS_MAC:
        return ["hvf", "tcg"]
    return ["kvm", "tcg"]


def qemu_args(accel, smbios_url=None, mem=None, smp=None):
    mem = VM_MEM if mem is None else mem
    smp = VM_SMP if smp is None else smp
    cpu = "host" if accel in ("kvm", "hvf") else "max"
    args = [
        "-name",
        "sky-lab",
        "-machine",
        "q35",
        "-accel",
        accel,
        "-cpu",
        cpu,
        "-smp",
        str(smp),
        "-m",
        str(mem),
        "-drive",
        "file=%s,if=virtio,format=qcow2" % DISK.name,
        "-nic",
        "user,model=virtio-net-pci,hostfwd=tcp:127.0.0.1:%d-:22,hostfwd=tcp:127.0.0.1:%d-:6080"
        % (SSH_PORT, WEB_PORT),
        "-device",
        "virtio-rng-pci",
        "-display",
        "none",
        "-serial",
        "file:%s" % SERIAL_LOG.name,
    ]
    if smbios_url:
        args += [
            "-smbios",
            "type=1,serial=ds=nocloud-net;s=%s" % smbios_url,
        ]
    return args


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass


class SeedServer:
    def __init__(self, directory):
        handler = functools.partial(QuietHandler, directory=str(directory))
        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def url(self):
        return "http://10.0.2.2:%d/" % self.port

    def close(self):
        try:
            self.httpd.shutdown()
        finally:
            self.httpd.server_close()


def launch_qemu_process(qemu_exe, args):
    log_handle = open(QEMU_LOG, "ab")
    kwargs = {
        "cwd": str(VM_DIR),
        "stdin": subprocess.DEVNULL,
        "stdout": log_handle,
        "stderr": subprocess.STDOUT,
    }
    if IS_WIN:
        kwargs["creationflags"] = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    else:
        kwargs["start_new_session"] = True
    try:
        proc = subprocess.Popen([qemu_exe] + args, **kwargs)
    finally:
        log_handle.close()
    return proc


def tail_file(path, lines=20):
    try:
        data = path.read_text(encoding="utf-8", errors="replace").splitlines()
        return "\n".join(data[-lines:])
    except OSError:
        return ""


def wait_proc_or_ssh(proc, timeout=120):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if proc.poll() is not None:
            return False, "QEMU завершился с кодом %s" % proc.returncode
        if ssh_ok(timeout=5):
            return True, None
        time.sleep(1.5)
    return False, "SSH не поднялся за %d с" % timeout


def start_vm(timeout=120):
    if is_running():
        return False
    if not DISK.exists():
        raise VmUseError("нет диска ВМ: %s. Сначала выполни setup." % DISK)
    VM_DIR.mkdir(parents=True, exist_ok=True)
    provision = not MARKER.exists()
    seed = None
    smbios_url = None
    if provision:
        if not USER_DATA.exists() or not META_DATA.exists():
            raise VmUseError("нет user-data/meta-data для первого запуска; выполни setup")
        seed = SeedServer(VM_DIR)
        smbios_url = seed.url()
    try:
        qemu_exe = find_qemu()
        last_error = None
        started = False
        for accel in default_accels():
            try:
                PIDFILE.unlink()
            except FileNotFoundError:
                pass
            args = qemu_args(accel, smbios_url=smbios_url)
            proc = launch_qemu_process(qemu_exe, args)
            PIDFILE.write_text(str(proc.pid))
            ok, err = wait_proc_or_ssh(proc, timeout=timeout)
            if ok:
                started = True
                break
            last_error = "%s: %s\n%s" % (accel, err, tail_file(QEMU_LOG, 15))
            if pid_alive(proc.pid):
                kill_pid(proc.pid)
            try:
                PIDFILE.unlink()
            except FileNotFoundError:
                pass
        if not started:
            raise VmUseError("не удалось запустить ВМ.\n%s" % last_error)
        if provision:
            proc_ci = ssh_exec(
                "cloud-init status --wait",
                timeout=CLOUD_INIT_TIMEOUT,
            )
            if proc_ci.returncode != 0:
                raise VmUseError(
                    "cloud-init завершился с ошибкой: %s" % (proc_ci.stderr or proc_ci.stdout).strip()
                )
            MARKER.write_text(
                json.dumps({"provisioned_at": datetime.now().isoformat(), "smbios_url": smbios_url})
            )
        ensure_display()
        return True
    finally:
        if seed:
            seed.close()


def kill_pid(pid):
    if not pid:
        return
    if IS_WIN:
        subprocess.run(
            ["taskkill", "/PID", str(pid), "/T", "/F"],
            capture_output=True,
            timeout=15,
        )
    else:
        try:
            os.kill(pid, 15)
        except OSError:
            pass


def stop_vm(force=False, timeout=60):
    if not is_running():
        return False
    pid = read_pid()
    if not force:
        try:
            ssh_exec("sudo systemctl poweroff", timeout=8)
        except subprocess.TimeoutExpired:
            pass
        deadline = time.time() + timeout
        while time.time() < deadline:
            if not is_running():
                try:
                    PIDFILE.unlink()
                except FileNotFoundError:
                    pass
                return True
            time.sleep(1)
        raise VmUseError("ВМ не завершилась за %d с; можно повторить с --force" % timeout)
    kill_pid(pid)
    deadline = time.time() + timeout
    while time.time() < deadline:
        if not is_running():
            try:
                PIDFILE.unlink()
            except FileNotFoundError:
                pass
            return True
        time.sleep(0.5)
    raise VmUseError("ВМ всё ещё запущена (pid %s)" % pid)


def ensure_running():
    if not is_running():
        raise VmUseError("ВМ не запущена; выполни start")
    if not ssh_ok():
        raise VmUseError("SSH в ВМ недоступен; подожди загрузки или проверь serial.log/qemu.log")


def ensure_display():
    ensure_running()
    proc = ssh_exec(
        "/usr/local/bin/vm-display-start >/dev/null 2>&1; "
        "DISPLAY=%s xdotool getdisplaygeometry" % DISPLAY,
        timeout=20,
    )
    if proc.returncode != 0:
        raise VmUseError(
            "графический сеанс Xvfb не поднялся: %s" % (proc.stderr or "").strip()
        )
    return (proc.stdout or "").strip()


def ensure_key():
    keygen = find_ssh_keygen()
    KEY.parent.mkdir(parents=True, exist_ok=True)
    if not KEY.exists():
        run_local(
            [keygen, "-q", "-t", "ed25519", "-N", "", "-C", "sky-lab-vm", "-f", str(KEY)],
            timeout=30,
        )
    pub = Path(str(KEY) + ".pub")
    if not pub.exists():
        raise VmUseError("нет публичного ключа: %s" % pub)
    return pub.read_text(encoding="utf-8").strip()


def build_user_data(pubkey, packages=None):
    packages = DEFAULT_PACKAGES if packages is None else packages
    lines = [
        "#cloud-config",
        "hostname: sky-lab",
        "manage_etc_hosts: true",
        "ssh_pwauth: false",
        "disable_root: true",
        "users:",
        "  - default",
        "  - name: agent",
        "    gecos: Sky Lab Agent",
        "    groups: [sudo]",
        '    sudo: "ALL=(ALL) NOPASSWD:ALL"',
        "    shell: /bin/bash",
        "    lock_passwd: true",
        "    ssh_authorized_keys:",
        "      - %s" % pubkey,
        "package_update: true",
    ]
    if packages:
        lines.append("packages:")
        for package in packages:
            lines.append("  - %s" % package)
    lines += [
        "write_files:",
        "  - path: /usr/local/bin/vm-display-start",
        '    permissions: "0755"',
        "    owner: root:root",
        "    content: |",
    ]
    for line in DISPLAY_HELPER.splitlines():
        lines.append("      " + line)
    lines.append("runcmd:")
    lines.append('  - [ sh, -c, "echo cloud-init-finished > /var/lib/sky-lab-cloud-init-done" ]')
    return "\n".join(lines) + "\n"


def write_cloud_config(pubkey, packages=None):
    VM_DIR.mkdir(parents=True, exist_ok=True)
    USER_DATA.write_text(build_user_data(pubkey, packages), encoding="utf-8")
    META_DATA.write_text(
        "instance-id: sky-lab-001\nlocal-hostname: sky-lab\n", encoding="utf-8"
    )


def download_image(url, dest):
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    tmp = str(part)
    req = urllib.request.Request(url, headers={"User-Agent": "sky-lab-vm/1.0"})
    context = ssl.create_default_context()
    with urllib.request.urlopen(req, context=context, timeout=60) as response, open(tmp, "wb") as handle:
        total = int(response.headers.get("Content-Length", "0") or "0")
        read = 0
        while True:
            chunk = response.read(1024 * 1024)
            if not chunk:
                break
            handle.write(chunk)
            read += len(chunk)
            if total and read % (32 * 1024 * 1024) < 1024 * 1024:
                print("скачано %d / %d МБ" % (read // (1024 * 1024), total // (1024 * 1024)), file=sys.stderr)
    if dest.exists():
        dest.unlink()
    part.replace(dest)
    if dest.stat().st_size < 50 * 1024 * 1024:
        raise VmUseError("скачанный образ слишком мал: %s" % dest)


def cmd_setup(args):
    VM_DIR.mkdir(parents=True, exist_ok=True)
    KEY.parent.mkdir(parents=True, exist_ok=True)
    pubkey = ensure_key()
    image_created = False
    if not BASE_IMAGE.exists() or args.force_download:
        download_image(IMAGE_URL, BASE_IMAGE)
        image_created = True
    if not DISK.exists():
        shutil.copyfile(BASE_IMAGE, DISK)
        run_local([find_qemu_img(), "resize", str(DISK), "+20G"], timeout=120)
    if not MARKER.exists() or args.force_config:
        write_cloud_config(pubkey)
    if not MARKER.exists():
        start_vm(timeout=args.timeout)
    ensure_display()
    return {
        "ok": True,
        "vm_dir": str(VM_DIR),
        "disk": str(DISK),
        "key": str(KEY),
        "ssh_port": SSH_PORT,
        "downloaded": image_created,
        "provisioned": MARKER.exists(),
    }


def cmd_status(_args):
    running = is_running()
    result = {
        "ok": True,
        "running": running,
        "pid": read_pid() if running else None,
        "vm_dir": str(VM_DIR),
        "mem_mb": VM_MEM,
        "smp": VM_SMP,
        "ssh_port": SSH_PORT,
        "web_port": WEB_PORT,
        "ui_url": UI_URL,
        "provisioned": MARKER.exists(),
    }
    if running:
        result["ssh_ok"] = ssh_ok(timeout=8)
        if result["ssh_ok"]:
            try:
                proc = ssh_exec("cloud-init status 2>/dev/null || true; uptime -p", timeout=10)
                result["guest"] = (proc.stdout or "").strip().splitlines()
            except subprocess.TimeoutExpired:
                result["guest"] = []
    else:
        result["ssh_ok"] = False
    return result


def cmd_start(_args):
    started = start_vm()
    ensure_display()
    return {"ok": True, "started": started, "pid": read_pid(), "running": is_running()}


def cmd_ui(args):
    ensure_display()
    page = "http://127.0.0.1:%d/vnc.html" % WEB_PORT
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(page, timeout=5) as response:
            status = getattr(response, "status", 200)
            if status != 200:
                raise VmUseError("noVNC вернул HTTP %s" % status)
    except VmUseError:
        raise
    except Exception as exc:
        raise VmUseError(
            "веб-интерфейс ВМ недоступен на 127.0.0.1:%d (%s). Перезапусти ВМ "
            "(stop/start), чтобы применить проброс порта, и убедись, что в ВМ установлены "
            "x11vnc, novnc и websockify (см. команду apps)." % (WEB_PORT, exc)
        )
    opened = False
    if args.open:
        try:
            import webbrowser

            opened = bool(webbrowser.open(UI_URL))
        except Exception:
            opened = False
    return {
        "ok": True,
        "url": UI_URL,
        "opened": opened,
        "port": WEB_PORT,
        "note": "Открой URL в браузере на хосте. Пароли и секреты пользователь вводит сам в окне ВМ; агент не должен их печатать.",
    }


def cmd_apps(args):
    ensure_running()
    packages = " ".join(shlex.quote(p) for p in DEFAULT_PACKAGES)
    helper_b64 = base64.b64encode(DISPLAY_HELPER.encode("utf-8")).decode("ascii")
    remote = (
        "sudo DEBIAN_FRONTEND=noninteractive apt-get update && "
        "sudo DEBIAN_FRONTEND=noninteractive apt-get install -y %s && "
        "printf '%%s' %s | base64 -d | sudo tee /usr/local/bin/vm-display-start >/dev/null && "
        "sudo chmod 0755 /usr/local/bin/vm-display-start && "
        "/usr/local/bin/vm-display-start"
        % (packages, helper_b64)
    )
    try:
        proc = ssh_exec(remote, timeout=args.timeout)
    except subprocess.TimeoutExpired:
        raise VmUseError("установка пакетов в ВМ превысила таймаут %d с" % args.timeout)
    tail = "\n".join((proc.stdout or "").splitlines()[-15:])
    if proc.returncode != 0:
        err = "\n".join((proc.stderr or "").splitlines()[-15:])
        raise VmUseError(
            "не удалось установить пакеты в ВМ (код %d): %s %s"
            % (proc.returncode, tail, err)
        )
    ensure_display()
    return {
        "ok": True,
        "packages": DEFAULT_PACKAGES,
        "ui_url": UI_URL,
        "tail": tail,
    }


def cmd_stop(args):
    stopped = stop_vm(force=args.force)
    return {"ok": True, "stopped": stopped, "running": is_running()}


def cmd_exec(args):
    ensure_running()
    command = " ".join(args.command)
    if not command:
        raise VmUseError("не указана команда")
    try:
        proc = ssh_exec(command, timeout=args.timeout)
    except subprocess.TimeoutExpired:
        raise VmUseError("таймаут команды в ВМ (%d с)" % args.timeout)
    if proc.returncode == 255 and not (proc.stdout or "").strip():
        raise VmUseError("SSH не выполнил команду: %s" % (proc.stderr or "").strip())
    return {
        "ok": proc.returncode == 0,
        "exit_code": proc.returncode,
        "stdout": proc.stdout,
        "stderr": proc.stderr,
    }


def cmd_launch(args):
    ensure_display()
    command = " ".join(args.command)
    if command.startswith("-- "):
        command = command[3:]
    if not command:
        raise VmUseError("не указана команда для запуска")
    remote = (
        "DISPLAY=%s nohup sh -c %s </dev/null >/tmp/vm-launch.log 2>&1 & echo $!"
        % (DISPLAY, shlex.quote(command))
    )
    proc = ssh_exec(remote, timeout=15)
    if proc.returncode != 0:
        raise VmUseError("не удалось запустить: %s" % (proc.stderr or "").strip())
    pid = (proc.stdout or "").strip().splitlines()[-1] if (proc.stdout or "").strip() else ""
    time.sleep(0.4)
    return {"ok": True, "command": command, "pid": pid}


def cmd_screenshot(args):
    ensure_display()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out_path = (
        Path(args.out).expanduser()
        if args.out
        else OUT_DIR / ("shot-%s.png" % datetime.now().strftime("%Y%m%d-%H%M%S-%f"))
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    remote_path = "/tmp/vm-shot-%d.png" % os.getpid()
    remote_command = (
        "DISPLAY=%s scrot -o %s >/dev/null 2>&1 && base64 -w0 %s"
        % (DISPLAY, shlex.quote(remote_path), shlex.quote(remote_path))
    )
    proc = ssh_exec(remote_command, timeout=30)
    if proc.returncode != 0 or not (proc.stdout or "").strip():
        raise VmUseError("scrot не сделал снимок: %s" % (proc.stderr or "").strip())
    try:
        data = base64.b64decode(proc.stdout.strip())
    except Exception as exc:
        raise VmUseError("не удалось декодировать скриншот: %s" % exc)
    if not data:
        raise VmUseError("пустой скриншот")
    out_path.write_bytes(data)
    result = {"ok": True, "path": str(out_path), "remote_path": remote_path}
    try:
        from PIL import Image  # type: ignore

        with Image.open(out_path) as image:
            result["size"] = [image.width, image.height]
            if args.max_width and image.width > args.max_width:
                scale = image.width / float(args.max_width)
                new_height = max(1, int(round(image.height / scale)))
                resized = image.resize((args.max_width, new_height))
                resized_path = out_path.with_name(
                    out_path.stem + "-w%d%s" % (args.max_width, out_path.suffix)
                )
                resized.save(resized_path)
                result["resized_path"] = str(resized_path)
                result["resized_size"] = [args.max_width, new_height]
                result["coordinate_scale"] = round(scale, 4)
    except ImportError:
        result["size"] = None
    return result


def cmd_active(_args):
    ensure_display()
    remote = (
        'id=$(DISPLAY=%s xdotool getactivewindow 2>/dev/null) || exit 1; '
        'name=$(DISPLAY=%s xdotool getwindowname "$id" 2>/dev/null); '
        'eval "$(DISPLAY=%s xdotool getwindowgeometry --shell "$id")"; '
        "printf '%%s\\n%%s\\n%%s\\n%%s\\n%%s\\n%%s\\n' "
        '"$id" "$name" "$X" "$Y" "$WIDTH" "$HEIGHT"'
        % (DISPLAY, DISPLAY, DISPLAY)
    )
    proc = ssh_exec(remote, timeout=15)
    if proc.returncode != 0:
        raise VmUseError("нет активного окна: %s" % (proc.stderr or "").strip())
    lines = (proc.stdout or "").splitlines()
    if len(lines) < 6:
        raise VmUseError("не удалось разобрать активное окно: %r" % proc.stdout)
    return {
        "ok": True,
        "id": lines[0],
        "name": lines[1],
        "x": int(lines[2]),
        "y": int(lines[3]),
        "width": int(lines[4]),
        "height": int(lines[5]),
    }


def _xdotool_click(x, y, button, count, interval=100):
    parts = []
    if x is not None and y is not None:
        parts.append("DISPLAY=%s xdotool mousemove --sync %d %d" % (DISPLAY, x, y))
    parts.append(
        "DISPLAY=%s xdotool click --repeat %d --delay %d %d"
        % (DISPLAY, count, interval, button)
    )
    proc = ssh_exec("; ".join(parts), timeout=20)
    if proc.returncode != 0:
        raise VmUseError("xdotool click не выполнен: %s" % (proc.stderr or "").strip())


def cmd_move(args):
    ensure_display()
    remote = "DISPLAY=%s xdotool mousemove --sync %d %d; DISPLAY=%s xdotool getmouselocation --shell" % (
        DISPLAY,
        args.x,
        args.y,
        DISPLAY,
    )
    proc = ssh_exec(remote, timeout=15)
    if proc.returncode != 0:
        raise VmUseError("xdotool mousemove не выполнен: %s" % (proc.stderr or "").strip())
    loc = {}
    for line in (proc.stdout or "").splitlines():
        if "=" in line:
            key, value = line.split("=", 1)
            loc[key] = value
    return {"ok": True, "target": [args.x, args.y], "cursor": loc}


def cmd_click(args):
    ensure_display()
    buttons = {"left": 1, "middle": 2, "right": 3}
    x = y = None
    if args.at:
        x, y = args.at
    _xdotool_click(x, y, buttons[args.button], args.count)
    time.sleep(args.wait)
    return {"ok": True, "button": args.button, "count": args.count, "at": [x, y] if x is not None else None}


def cmd_scroll(args):
    ensure_display()
    count = abs(int(args.amount))
    if count == 0:
        return {"ok": True, "amount": 0}
    button = 4 if args.amount > 0 else 5
    x = y = None
    if args.at:
        x, y = args.at
    _xdotool_click(x, y, button, count, interval=35)
    time.sleep(args.wait)
    return {"ok": True, "amount": args.amount}


def cmd_type(args):
    ensure_display()
    text = args.text
    if text is None:
        if sys.stdin.isatty():
            raise VmUseError("не указан текст для ввода")
        text = sys.stdin.read()
    if text == "":
        raise VmUseError("пустой текст для ввода")
    remote = "DISPLAY=%s xdotool type --clearmodifiers --delay 12 --file -" % DISPLAY
    proc = ssh_exec(remote, input_text=text, timeout=60)
    if proc.returncode != 0:
        raise VmUseError("xdotool type не выполнен: %s" % (proc.stderr or "").strip())
    time.sleep(args.wait)
    return {"ok": True, "typed_chars": len(text)}


def cmd_key(args):
    ensure_display()
    remote = "DISPLAY=%s xdotool key --clearmodifiers %s" % (DISPLAY, shlex.quote(args.combo))
    proc = ssh_exec(remote, timeout=20)
    if proc.returncode != 0:
        raise VmUseError("xdotool key не выполнен: %s" % (proc.stderr or "").strip())
    time.sleep(args.wait)
    return {"ok": True, "combo": args.combo}


def cmd_clipboard(args):
    ensure_display()
    if args.action == "get":
        proc = ssh_exec("DISPLAY=%s xclip -selection clipboard -o 2>/dev/null" % DISPLAY, timeout=15)
        if proc.returncode != 0:
            raise VmUseError("буфер обмена в ВМ недоступен или пуст")
        text = proc.stdout or ""
        limit = max(1, args.limit)
        return {"ok": True, "length": len(text), "truncated": len(text) > limit, "text": text[:limit]}
    if args.action == "set":
        text = args.text
        if text is None:
            if sys.stdin.isatty():
                raise VmUseError("не указан текст для буфера обмена")
            text = sys.stdin.read()
        proc = ssh_exec("DISPLAY=%s xclip -selection clipboard -i" % DISPLAY, input_text=text, timeout=15)
        if proc.returncode != 0:
            raise VmUseError("xclip не записал буфер обмена")
        return {"ok": True, "length": len(text)}
    raise VmUseError("неизвестное действие буфера обмена")


def cmd_snapshot(args):
    name = args.name
    if not all(c.isalnum() or c in "_.-" for c in name):
        raise VmUseError("имя снапшота: только буквы, цифры, _ . -")
    was_running = is_running()
    if was_running:
        stop_vm()
    try:
        run_local([find_qemu_img(), "snapshot", "-c", name, str(DISK)], timeout=120)
    except Exception:
        if was_running and not is_running():
            try:
                start_vm()
            except Exception:
                pass
        raise
    if was_running:
        start_vm()
        ensure_display()
    return {"ok": True, "snapshot": name, "was_running": was_running}


def cmd_restore(args):
    name = args.name
    was_running = is_running()
    if was_running:
        stop_vm()
    try:
        run_local([find_qemu_img(), "snapshot", "-a", name, str(DISK)], timeout=120)
    finally:
        if was_running and not is_running():
            start_vm()
            try:
                ensure_display()
            except Exception:
                pass
    return {"ok": True, "restored": name, "running": is_running()}


def cmd_snapshots(_args):
    proc = run_local([find_qemu_img(), "snapshot", "-l", "-U", str(DISK)], timeout=60)
    return {"ok": True, "list": proc.stdout}


def build_parser():
    parser = argparse.ArgumentParser(
        prog="vm_use.py",
        description="sky-lab-vm: изолированная Linux-ВМ для AI-агента (QEMU/KVM/WHPX/HVF)",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("setup", help="скачать образ, создать ключ/диск и настроить ВМ через cloud-init")
    p.add_argument("--force-download", action="store_true", help="перекачать базовый образ")
    p.add_argument("--force-config", action="store_true", help="перезаписать user-data/meta-data до провижининга")
    p.add_argument("--timeout", type=int, default=120, help="ожидание SSH при первом запуске, с")
    p.set_defaults(func=cmd_setup)

    p = sub.add_parser("status", help="состояние ВМ и SSH")
    p.set_defaults(func=cmd_status)

    p = sub.add_parser("ui", help="URL веб-интерфейса ВМ (noVNC) для пользователя")
    p.add_argument("--open", action="store_true", help="открыть URL в браузере хоста")
    p.set_defaults(func=cmd_ui)

    p = sub.add_parser("apps", help="установить браузер, офис, шрифты и noVNC в существующую ВМ")
    p.add_argument("--timeout", type=int, default=1800)
    p.set_defaults(func=cmd_apps)

    p = sub.add_parser("start", help="запустить ВМ и Xvfb/openbox")
    p.set_defaults(func=cmd_start)

    p = sub.add_parser("stop", help="выключить ВМ")
    p.add_argument("--force", action="store_true", help="принудительно завершить процесс QEMU")
    p.set_defaults(func=cmd_stop)

    p = sub.add_parser("exec", help="выполнить команду в ВМ по SSH")
    p.add_argument("command", nargs=argparse.REMAINDER)
    p.add_argument("--timeout", type=int, default=60)
    p.set_defaults(func=cmd_exec)

    p = sub.add_parser("launch", help="запустить GUI-команду в DISPLAY :99")
    p.add_argument("command", nargs=argparse.REMAINDER)
    p.set_defaults(func=cmd_launch)

    p = sub.add_parser("screenshot", help="снимок экрана Xvfb")
    p.add_argument("--out")
    p.add_argument("--max-width", type=int)
    p.set_defaults(func=cmd_screenshot)

    p = sub.add_parser("active", help="активное окно X11")
    p.set_defaults(func=cmd_active)

    p = sub.add_parser("move", help="перевести курсор X Y")
    p.add_argument("x", type=int)
    p.add_argument("y", type=int)
    p.set_defaults(func=cmd_move)

    p = sub.add_parser("click", help="клик мышью")
    p.add_argument("--button", choices=["left", "right", "middle"], default="left")
    p.add_argument("--count", type=int, default=1)
    p.add_argument("--at", nargs=2, type=int, metavar=("X", "Y"))
    p.add_argument("--wait", type=float, default=0.25)
    p.set_defaults(func=cmd_click)

    p = sub.add_parser("scroll", help="прокрутка: >0 вверх, <0 вниз")
    p.add_argument("amount", type=int)
    p.add_argument("--at", nargs=2, type=int, metavar=("X", "Y"))
    p.add_argument("--wait", type=float, default=0.15)
    p.set_defaults(func=cmd_scroll)

    p = sub.add_parser("type", help="ввести текст в активное окно")
    p.add_argument("text", nargs="?")
    p.add_argument("--wait", type=float, default=0.15)
    p.set_defaults(func=cmd_type)

    p = sub.add_parser("key", help="нажать клавишу/комбинацию, например ctrl+l")
    p.add_argument("combo")
    p.add_argument("--wait", type=float, default=0.15)
    p.set_defaults(func=cmd_key)

    p = sub.add_parser("clipboard", help="буфер обмена в ВМ")
    p.add_argument("action", choices=["get", "set"])
    p.add_argument("text", nargs="?")
    p.add_argument("--limit", type=int, default=20000)
    p.set_defaults(func=cmd_clipboard)

    p = sub.add_parser("snapshot", help="холодный снапшот диска ВМ")
    p.add_argument("name")
    p.set_defaults(func=cmd_snapshot)

    p = sub.add_parser("restore", help="откатить ВМ к снапшоту")
    p.add_argument("name")
    p.set_defaults(func=cmd_restore)

    p = sub.add_parser("snapshots", help="список снапшотов")
    p.set_defaults(func=cmd_snapshots)
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        result = args.func(args)
        emit(result)
        return 0
    except VmUseError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1
    except subprocess.TimeoutExpired as exc:
        print(json.dumps({"ok": False, "error": "таймаут: %s" % exc}, ensure_ascii=False), file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print(json.dumps({"ok": False, "error": "прервано пользователем"}, ensure_ascii=False), file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
