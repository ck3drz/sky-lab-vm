#!/usr/bin/env python3
from __future__ import annotations

import importlib.util
import os
import tempfile
import unittest
import urllib.request
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location("vm_use", ROOT / "scripts" / "vm_use.py")
vm = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(vm)


def arg_after(args, flag):
    index = args.index(flag)
    return args[index + 1]


class QemuArgsTest(unittest.TestCase):
    def test_linux_kvm(self):
        args = vm.qemu_args("kvm")
        self.assertEqual(arg_after(args, "-accel"), "kvm")
        self.assertEqual(arg_after(args, "-cpu"), "host")
        self.assertNotIn("-daemonize", args)
        self.assertIn("file=sky-lab.qcow2,if=virtio,format=qcow2", args)
        self.assertIn("file:serial.log", args)
        nic = arg_after(args, "-nic")
        self.assertTrue(nic.startswith("user,model=virtio-net-pci,hostfwd=tcp:127.0.0.1:"))
        self.assertIn("hostfwd=tcp:127.0.0.1:%d-:6080" % vm.WEB_PORT, nic)
        self.assertNotIn("-smbios", args)

    def test_windows_whpx_with_http_seed(self):
        url = "http://10.0.2.2:18080/"
        args = vm.qemu_args("whpx", smbios_url=url)
        self.assertEqual(arg_after(args, "-accel"), "whpx")
        self.assertEqual(arg_after(args, "-cpu"), "max")
        self.assertNotIn("-daemonize", args)
        self.assertEqual(
            arg_after(args, "-smbios"),
            "type=1,serial=ds=nocloud-net;s=" + url,
        )

    def test_tcg_and_hvf_cpu(self):
        self.assertEqual(arg_after(vm.qemu_args("tcg"), "-cpu"), "max")
        self.assertEqual(arg_after(vm.qemu_args("hvf"), "-cpu"), "host")

    def test_disk_paths_are_relative(self):
        args = vm.qemu_args("kvm")
        drive = arg_after(args, "-drive")
        self.assertFalse(Path(drive.split("file=", 1)[1].split(",", 1)[0]).is_absolute())
        self.assertEqual(arg_after(args, "-serial"), "file:serial.log")

    def test_default_accels(self):
        with mock.patch.object(vm, "IS_WIN", True), mock.patch.object(vm, "IS_MAC", False):
            with mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop("SKY_LAB_ACCEL", None)
                self.assertEqual(vm.default_accels(), ["whpx", "tcg"])
        with mock.patch.object(vm, "IS_WIN", False), mock.patch.object(vm, "IS_MAC", True):
            with mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop("SKY_LAB_ACCEL", None)
                self.assertEqual(vm.default_accels(), ["hvf", "tcg"])
        with mock.patch.dict(os.environ, {"SKY_LAB_ACCEL": "kvm,tcg"}):
            self.assertEqual(vm.default_accels(), ["kvm", "tcg"])


class CloudConfigTest(unittest.TestCase):
    def test_user_data(self):
        text = vm.build_user_data("ssh-ed25519 AAAA test@example", ["xvfb", "xdotool"])
        self.assertTrue(text.startswith("#cloud-config\n"))
        self.assertIn("name: agent", text)
        self.assertIn("ssh-ed25519 AAAA test@example", text)
        self.assertIn("  - xvfb\n", text)
        self.assertIn("  - xdotool\n", text)
        self.assertIn("/usr/local/bin/vm-display-start", text)
        self.assertIn("Xvfb :99", text)
        self.assertNotIn("\t", text)

    def test_no_packages(self):
        text = vm.build_user_data("ssh-ed25519 AAAA test@example", [])
        self.assertNotIn("packages:", text)
        self.assertIn("package_update: true", text)

    def test_display_helper_syntax(self):
        self.assertIn("DISPLAY=:99", vm.DISPLAY_HELPER)
        self.assertIn("openbox", vm.DISPLAY_HELPER)
        self.assertIn("x11vnc", vm.DISPLAY_HELPER)
        self.assertIn("websockify", vm.DISPLAY_HELPER)
        self.assertIn("/usr/share/novnc", vm.DISPLAY_HELPER)
        self.assertIn("6080", vm.DISPLAY_HELPER)

    def test_default_packages_include_desktop_apps(self):
        expected = {
            "firefox-esr",
            "libreoffice-writer",
            "libreoffice-calc",
            "libreoffice-impress",
            "libreoffice-gtk3",
            "fonts-dejavu-core",
            "x11vnc",
            "novnc",
            "websockify",
        }
        self.assertTrue(expected.issubset(set(vm.DEFAULT_PACKAGES)))
        self.assertIn("firefox-esr", vm.build_user_data("ssh-ed25519 AAAA test"))
        self.assertEqual(vm.UI_URL, "http://127.0.0.1:%d/vnc.html?autoconnect=1&resize=scale" % vm.WEB_PORT)
        self.assertGreaterEqual(vm.VM_MEM, 2048)


class SeedServerTest(unittest.TestCase):
    def test_serves_cloud_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "meta-data").write_text("instance-id: test\n", encoding="utf-8")
            Path(tmp, "user-data").write_text("#cloud-config\n", encoding="utf-8")
            server = vm.SeedServer(tmp)
            try:
                with urllib.request.urlopen(
                    "http://127.0.0.1:%d/meta-data" % server.port, timeout=5
                ) as response:
                    self.assertEqual(response.read().decode(), "instance-id: test\n")
                with urllib.request.urlopen(
                    "http://127.0.0.1:%d/user-data" % server.port, timeout=5
                ) as response:
                    self.assertEqual(response.read().decode(), "#cloud-config\n")
                self.assertTrue(server.url().startswith("http://10.0.2.2:"))
                self.assertTrue(server.url().endswith("/"))
            finally:
                server.close()


class LocalToolsTest(unittest.TestCase):
    def test_pid_alive(self):
        self.assertTrue(vm.pid_alive(os.getpid()))
        self.assertFalse(vm.pid_alive(99999999))

    def test_find_qemu_env(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = Path(tmp) / "qemu-system-x86_64"
            fake.write_text("#!/bin/sh\n", encoding="utf-8")
            fake.chmod(0o755)
            with mock.patch.dict(os.environ, {"QEMU_BIN": str(fake)}):
                self.assertEqual(vm.find_qemu(), str(fake))
            with mock.patch.dict(os.environ, {"QEMU_BIN": tmp}):
                self.assertEqual(vm.find_qemu(), str(fake))
        with mock.patch.dict(os.environ, {"QEMU_BIN": "/nonexistent/qemu"}):
            with self.assertRaises(vm.VmUseError):
                vm.find_qemu()

    def test_find_windows_portable_tools_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            tools = Path(tmp) / "tools"
            qemu = tools / "qemu"
            qemu.mkdir(parents=True)
            qemu_exe = qemu / "qemu-system-x86_64.exe"
            qemu_img = qemu / "qemu-img.exe"
            qemu_exe.write_text("exe", encoding="utf-8")
            qemu_img.write_text("exe", encoding="utf-8")
            ssh_dir = tools / "openssh" / "OpenSSH-Win64"
            ssh_dir.mkdir(parents=True)
            for name in ("ssh.exe", "ssh-keygen.exe"):
                (ssh_dir / name).write_text("exe", encoding="utf-8")
            env = {"QEMU_BIN": "", "QEMU_IMG": "", "SKY_LAB_SSH": "", "SKY_LAB_SSH_KEYGEN": ""}
            with mock.patch.object(vm, "TOOLS_DIR", tools), mock.patch.object(vm, "IS_WIN", True), \
                    mock.patch.object(vm, "_which_any", return_value=None), \
                    mock.patch.object(vm, "_windows_program_dirs", return_value=[]), \
                    mock.patch.object(vm, "_openssh_candidate_dirs", return_value=[ssh_dir]), \
                    mock.patch.dict(os.environ, env, clear=False):
                self.assertEqual(vm.find_qemu(), str(qemu_exe))
                self.assertEqual(vm.find_qemu_img(), str(qemu_img))
                self.assertEqual(vm.find_ssh(), str(ssh_dir / "ssh.exe"))
                self.assertEqual(vm.find_ssh_keygen(), str(ssh_dir / "ssh-keygen.exe"))


class AppsUiTest(unittest.TestCase):
    def test_cmd_apps_builds_remote_install_command(self):
        fake_ssh = mock.Mock()
        fake_ssh.return_value = SimpleNamespace(returncode=0, stdout="done\n", stderr="")
        with mock.patch.object(vm, "ensure_running"), mock.patch.object(vm, "ensure_display"), \
                mock.patch.object(vm, "ssh_exec", fake_ssh):
            result = vm.cmd_apps(SimpleNamespace(timeout=123))
        self.assertTrue(result["ok"])
        self.assertEqual(result["ui_url"], vm.UI_URL)
        command = fake_ssh.call_args[0][0]
        self.assertIn("apt-get install -y", command)
        self.assertIn("firefox-esr", command)
        self.assertIn("libreoffice-writer", command)
        self.assertIn("x11vnc", command)
        self.assertIn("/usr/local/bin/vm-display-start", command)
        self.assertEqual(fake_ssh.call_args[1]["timeout"], 123)

    def test_ui_url(self):
        self.assertEqual(
            vm.UI_URL,
            "http://127.0.0.1:%d/vnc.html?autoconnect=1&resize=scale" % vm.WEB_PORT,
        )


class PackagingTest(unittest.TestCase):
    def test_windows_launchers_present(self):
        cmd = (ROOT / "sky-lab.cmd").read_text(encoding="utf-8")
        ps1 = (ROOT / "scripts" / "windows-bootstrap.ps1").read_text(encoding="utf-8")
        self.assertIn("windows-bootstrap.ps1", cmd)
        self.assertIn("qemu-win64-portable.zip", ps1)
        self.assertIn("90ae04e79de30cf6d3237bc019298a5a4fe0d8876c879f722f35631f1eb7624f", ps1)
        self.assertIn("python-3.12.10-embed-amd64.zip", ps1)
        self.assertIn("OpenSSH-Win64.zip", ps1)
        self.assertTrue(ps1.isascii())


if __name__ == "__main__":
    unittest.main()
