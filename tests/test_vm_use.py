#!/usr/bin/env python3
from __future__ import annotations

import importlib.util
import os
import tempfile
import unittest
import urllib.request
from pathlib import Path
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
        self.assertTrue(arg_after(args, "-nic").startswith("user,model=virtio-net-pci,hostfwd=tcp:127.0.0.1:"))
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


if __name__ == "__main__":
    unittest.main()
