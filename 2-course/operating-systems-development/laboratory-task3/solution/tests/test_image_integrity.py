"""Corrupt private copies of an actual image; never modify its source or a device."""
import contextlib
import importlib.util
import io
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("ev3_image_lab", ROOT / "scripts/lab.py")
lab = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lab)

ARTIFACTS = [
    "sd.img", "uImage", "ev3-lab.dtb", "initramfs.cpio", "kernel-info-arm",
    "busybox-applets.json", "busybox/busybox", "kernel/.config",
    "kernel/arch/arm/boot/zImage", "kernel/arch/arm/boot/Image", "kernel-source-check.json",
]


@unittest.skipUnless(sys.platform.startswith("linux"), "Actual image checks require Linux and filesystem tools")
class ActualImageIntegrityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = Path(os.environ.get("EV3_IMAGE_TEST_BUILD", str(lab.BUILD)))
        missing = [name for name in ARTIFACTS if not (cls.source / name).is_file()]
        if missing:
            raise unittest.SkipTest("Actual built artifacts absent: " + ", ".join(missing))
        tools = ["mcopy", "mattrib", "debugfs", "mdir", lab.CROSS_COMPILE + "readelf"]
        missing_tools = [name for name in tools if shutil.which(name, path=lab.build_environment()["PATH"]) is None]
        if missing_tools:
            raise unittest.SkipTest("Actual image tools absent: " + ", ".join(missing_tools))
        for name in ARTIFACTS:
            lab.regular(cls.source / name)
        cls.original_hash = lab.digest(cls.source / "sd.img")

    @classmethod
    def tearDownClass(cls):
        if lab.digest(cls.source / "sd.img") != cls.original_hash:
            raise AssertionError("The source image changed during copy-only regressions")

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="ev3-image-integrity-")
        self.addCleanup(temporary.cleanup)
        self.shadow = Path(temporary.name)
        for name in ARTIFACTS:
            destination = self.shadow / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(lab.regular(self.source / name), destination)
            self.assertFalse(destination.is_symlink())
            self.assertEqual(destination.stat().st_nlink, 1)
        replacement = patch.object(lab, "BUILD", self.shadow)
        replacement.start()
        self.addCleanup(replacement.stop)
        # Each corruption must start with a fully passing actual audit.
        with contextlib.redirect_stdout(io.StringIO()):
            lab.audit()

    def command(self, args):
        with contextlib.redirect_stdout(io.StringIO()):
            lab.run(args, capture=True)

    def extract_root(self):
        partition = self.shadow / "root-partition.ext4"
        with lab.regular(self.shadow / "sd.img").open("rb") as source, partition.open("xb") as destination:
            source.seek(lab.ROOT_START * lab.SECTOR)
            shutil.copyfileobj(source, destination)
        self.assertEqual(partition.stat().st_size, lab.ROOT_SECTORS * lab.SECTOR)
        return partition

    def put_root(self, partition):
        self.assertEqual(lab.regular(partition).stat().st_size, lab.ROOT_SECTORS * lab.SECTOR)
        with lab.regular(self.shadow / "sd.img").open("r+b") as destination, partition.open("rb") as source:
            destination.seek(lab.ROOT_START * lab.SECTOR)
            shutil.copyfileobj(source, destination)

    def rejected(self, expected):
        with contextlib.redirect_stdout(io.StringIO()), self.assertRaisesRegex(lab.LabError, expected) as caught:
            lab.audit()
        print("Rejected private corruption:", caught.exception, flush=True)

    def test_hidden_boot_script_is_rejected(self):
        harmless = self.shadow / "boot.scr"
        harmless.write_bytes(b"harmless regression fixture; never executed\n")
        fat = str(self.shadow / "sd.img") + "@@" + str(lab.BOOT_START * lab.SECTOR)
        self.command(["mcopy", "-i", fat, str(harmless), "::/boot.scr"])
        self.command(["mattrib", "-i", fat, "+h", "::/boot.scr"])
        self.rejected("Unexpected files on boot partition")

    def test_substituted_mount_alias_is_rejected(self):
        partition = self.extract_root()
        self.command(["debugfs", "-w", "-R", "unlink /bin/mount", str(partition)])
        self.command(["debugfs", "-w", "-R", "symlink /bin/mount wrong-target", str(partition)])
        self.put_root(partition)
        self.rejected("Unexpected BusyBox applet alias: mount")

    def test_modified_startup_bytes_are_rejected(self):
        partition = self.extract_root()
        changed = self.shadow / "changed-rcS"
        changed.write_bytes(lab.regular(lab.ROOT / "rootfs/etc/rcS").read_bytes() + b"\n# regression change\n")
        self.command(["debugfs", "-w", "-R", "rm /etc/rcS", str(partition)])
        self.command(["debugfs", "-w", "-R", f"write {changed} /etc/rcS", str(partition)])
        for field, value in [("mode", "0100755"), ("uid", "0"), ("gid", "0")]:
            self.command(["debugfs", "-w", "-R", f"set_inode_field /etc/rcS {field} {value}", str(partition)])
        self.put_root(partition)
        self.rejected("Rootfs bytes do not match approved input: /etc/rcS")


if __name__ == "__main__":
    unittest.main()
