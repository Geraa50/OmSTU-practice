import importlib.util
from pathlib import Path
import stat
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("ev3_lab", ROOT / "scripts/lab.py")
lab = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lab)


def dtb_fixture(nodes):
    names = bytearray()
    offsets = {}
    structure = bytearray()

    def token(value):
        structure.extend(struct.pack(">I", value))

    def visit(name, props, children):
        token(1)
        structure.extend(name.encode() + b"\0")
        structure.extend(b"\0" * (-len(structure) % 4))
        for key, value in props.items():
            if key not in offsets:
                offsets[key] = len(names)
                names.extend(key.encode() + b"\0")
            token(3)
            structure.extend(struct.pack(">II", len(value), offsets[key]))
            structure.extend(value)
            structure.extend(b"\0" * (-len(structure) % 4))
        for child in children:
            visit(*child)
        token(2)

    visit(*nodes)
    token(9)
    reserve = b"\0" * 16
    struct_offset = 40 + len(reserve)
    strings_offset = struct_offset + len(structure)
    total = strings_offset + len(names)
    return struct.pack(">10I", 0xD00DFEED, total, struct_offset, strings_offset, 40,
                       17, 16, 0, len(names), len(structure)) + reserve + structure + names


def good_tree(status=b"disabled\0"):
    return ("", {"model": b"LEGO MINDSTORMS EV3 - SD laboratory\0"}, [
        ("memory@c0000000", {"reg": struct.pack(">II", lab.RAM_BASE, lab.RAM_SIZE)}, []),
        ("soc", {}, [("i2c@22000", {"status": status}, []),
                     ("spi@41000", {"status": b"disabled\0"}, []),
                     ("spi@30e000", {"status": b"disabled\0"}, []),
                     ("usb@200000", {"dr_mode": b"peripheral\0"}, [])]),
        ("gpio-poweroff", {"compatible": b"gpio-poweroff\0", "gpios": struct.pack(">III", 1, 107, 1)}, [])])


class OutputPathTests(unittest.TestCase):
    def test_checked_rewrite_preserves_outside_symlink_target(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory) / "build"
            base.mkdir()
            outside = Path(directory) / "important.txt"
            outside.write_bytes(b"keep this content")
            output = base / "audit.json"
            try:
                output.symlink_to(outside)
            except OSError:
                self.skipTest("host does not permit creating symlinks")
            with self.assertRaises(lab.LabError):
                lab.atomic_write(output, b"replacement", base)
            self.assertEqual(outside.read_bytes(), b"keep this content")
            self.assertTrue(output.is_symlink())

    def test_checked_rewrite_rejects_hardlink_without_modifying_original(self):
        import os
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory) / "build"
            base.mkdir()
            outside = Path(directory) / "important.txt"
            outside.write_bytes(b"keep this content")
            output = base / "preflight.json"
            try:
                os.link(outside, output)
            except OSError:
                self.skipTest("host does not permit creating hardlinks")
            with self.assertRaises(lab.LabError):
                lab.atomic_write(output, b"replacement", base)
            self.assertEqual(outside.read_bytes(), b"keep this content")

    def test_atomic_rewrite_changes_only_regular_output(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            output = base / "audit.json"
            lab.atomic_write(output, b"first", base)
            lab.atomic_write(output, b"second", base)
            self.assertEqual(output.read_bytes(), b"second")
            self.assertEqual(sorted(path.name for path in base.iterdir()), ["audit.json"])

    def test_compiler_tree_rejects_external_symlink(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory) / "build"
            output = base / "kernel"
            output.mkdir(parents=True)
            outside = Path(directory) / "important.txt"
            outside.write_bytes(b"keep")
            try:
                (output / "vmlinux").symlink_to(outside)
            except OSError:
                self.skipTest("host does not permit creating symlinks")
            with patch.object(lab, "BUILD", base), self.assertRaises(lab.LabError):
                lab.guard_build_tree(output)
            self.assertEqual(outside.read_bytes(), b"keep")

    def test_compiler_source_reference_symlink_stays_inside_build(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory) / "build"
            output, sources = base / "kernel", base / "sources/linux"
            output.mkdir(parents=True)
            sources.mkdir(parents=True)
            try:
                (output / "source").symlink_to(sources, target_is_directory=True)
            except OSError:
                self.skipTest("host does not permit creating symlinks")
            with patch.object(lab, "BUILD", base):
                lab.guard_build_tree(output)
            with self.assertRaises(lab.LabError):
                lab.writable_output(output / "source/changed.c", base)

    @unittest.skipUnless(sys.platform.startswith("linux"), "Linux environment normalization")
    def test_make_path_excludes_windows_quotes_and_shell_fragments(self):
        original = '/home/student/tools/bin:/mnt/c/Windows/System32:/bad/"quote:/bad/$(echo):/usr/bin'
        clean = lab.build_environment({"PATH": original, "UNCHANGED": "yes"})
        self.assertEqual(clean["UNCHANGED"], "yes")
        self.assertIn("/home/student/tools/bin", clean["PATH"].split(":"))
        self.assertNotIn("/mnt/c", clean["PATH"])
        self.assertNotIn('"', clean["PATH"])
        self.assertNotIn("$", clean["PATH"])

    def test_new_file_inside_work_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            path = lab.safe_new_file(base / "images/sd.img", base)
            self.assertEqual(path.parent, base / "images")
            self.assertFalse(path.exists())

    def test_existing_file_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "sd.img"
            path.write_bytes(b"original data")
            with self.assertRaises(lab.LabError):
                lab.safe_new_file(path, Path(directory))
            self.assertEqual(path.read_bytes(), b"original data")

    def test_outside_and_parent_traversal_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            for path in [base.parent / "other.img", base / "a/../other.img"]:
                with self.subTest(path=path), self.assertRaises(lab.LabError):
                    lab.safe_new_file(path, base)

    def test_windows_reserved_device_name_rejected_on_any_host(self):
        with tempfile.TemporaryDirectory() as directory:
            for name in ["NUL", "COM1.img", "LPT9"]:
                with self.subTest(name=name), self.assertRaises(lab.LabError):
                    lab.safe_new_file(Path(directory) / name, Path(directory))

    def test_symlinked_parent_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            (base / "real").mkdir()
            try:
                (base / "link").symlink_to(base / "real", target_is_directory=True)
            except OSError:
                self.skipTest("host does not permit creating symlinks")
            with self.assertRaises(lab.LabError):
                lab.safe_new_file(base / "link/sd.img", base)


class ImageTests(unittest.TestCase):
    def test_ext4_listing_includes_dotfiles_and_rejects_missing_directory(self):
        listing = '/2/040755/0/0/.//\n/2/040755/0/0/..//\n/12/100644/0/0/.profile/4/\n'
        self.assertEqual(lab.ext4_directory_names(listing), {".profile"})
        with self.assertRaises(lab.LabError):
            lab.ext4_directory_names("File not found by ext2_lookup")

    def test_valid_crc_does_not_allow_substituted_kernel(self):
        with tempfile.TemporaryDirectory() as directory:
            image, kernel, dtb = [Path(directory) / name for name in ["uImage", "zImage", "board.dtb"]]
            kernel.write_bytes(b"approved kernel")
            dtb.write_bytes(b"approved dtb")
            image.write_bytes(lab.make_uimage(kernel.read_bytes() + dtb.read_bytes()))
            lab.verify_uimage_payload(image, kernel, dtb)
            image.write_bytes(lab.make_uimage(b"substituted kernel" + dtb.read_bytes()))
            lab.inspect_uimage(image)
            with self.assertRaises(lab.LabError):
                lab.verify_uimage_payload(image, kernel, dtb)

    def test_mbr_partition_boundaries_and_types(self):
        mbr = lab.mbr_bytes()
        self.assertEqual(len(mbr), 512)
        self.assertEqual(mbr[510:], b"\x55\xaa")
        partitions = [struct.unpack_from("<B3sB3sII", mbr, 446 + 16 * index) for index in range(2)]
        self.assertEqual((partitions[0][0], partitions[0][2]), (0x80, 0x0B))
        self.assertEqual(partitions[0][4:], (2048, 131072))
        self.assertEqual(partitions[1][2], 0x83)
        self.assertEqual(partitions[1][4], sum(partitions[0][4:]))
        self.assertEqual(sum(partitions[1][4:]) * 512, lab.IMAGE_BYTES)

    def test_uimage_crc_addresses_and_corruption(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "uImage"
            path.write_bytes(lab.make_uimage(b"kernel-payload"))
            self.assertEqual(lab.inspect_uimage(path)["load"], "0xc0008000")
            for offset in [7, 19, 63, 64]:
                data = bytearray(lab.make_uimage(b"kernel-payload"))
                data[offset] ^= 1
                path.write_bytes(data)
                with self.subTest(offset=offset), self.assertRaises(lab.LabError):
                    lab.inspect_uimage(path)

    def test_oversize_and_truncated_uimage_rejected(self):
        with self.assertRaises(lab.LabError):
            lab.make_uimage(bytes(12 * 1024 * 1024 + 1))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "uImage"
            path.write_bytes(b"bad")
            with self.assertRaises(lab.LabError):
                lab.inspect_uimage(path)

    def test_newc_contains_executable_pid1_and_zero_owners(self):
        with tempfile.TemporaryDirectory() as directory:
            bb, init = Path(directory) / "busybox", Path(directory) / "init"
            bb.write_bytes(b"static binary fixture")
            init.write_bytes(b"#!/bin/sh\r\nexec echo ready\r\n")
            archive = lab.initramfs_archive(bb, init)
        offset, entries, devices = 0, {}, {}
        while True:
            self.assertEqual(archive[offset:offset + 6], b"070701")
            fields = [int(archive[offset + 6 + 8 * index:offset + 14 + 8 * index], 16) for index in range(13)]
            mode, uid, gid, size, name_size = fields[1], fields[2], fields[3], fields[6], fields[11]
            self.assertEqual((uid, gid), (0, 0))
            name = archive[offset + 110:offset + 110 + name_size - 1].decode()
            data_offset = (offset + 110 + name_size + 3) & ~3
            entries[name] = (mode, archive[data_offset:data_offset + size])
            devices[name] = (fields[9], fields[10])
            offset = (data_offset + size + 3) & ~3
            if name == "TRAILER!!!":
                break
        self.assertEqual(entries["init"], (stat.S_IFREG | 0o755, b"#!/bin/sh\nexec echo ready\n"))
        self.assertEqual(entries["bin/sh"], (stat.S_IFLNK | 0o777, b"busybox"))
        self.assertNotIn("dev/mtd0", entries)
        self.assertEqual(entries["dev/console"][0], stat.S_IFCHR | 0o600)
        self.assertEqual(devices["dev/console"], (5, 1))
        self.assertEqual(devices["dev/null"], (1, 3))
        self.assertEqual(len(archive) % 512, 0)


class ConfigTests(unittest.TestCase):
    def config_file(self, directory, extras=""):
        path = Path(directory) / ".config"
        path.write_text("\n".join("CONFIG_" + key + "=y" for key in lab.REQUIRE_CONFIG) +
                        '\nCONFIG_CMDLINE="console=ttyGS0 rdinit=/init"\n' + extras, encoding="utf-8")
        return path

    def test_final_config_rejects_enabled_write_interfaces(self):
        for symbol in ["MTD", "EEPROM_AT24", "DEVMEM", "MODULES", "I2C_CHARDEV"]:
            with tempfile.TemporaryDirectory() as directory:
                path = self.config_file(directory, f"\nCONFIG_{symbol}=y\n")
                with self.subTest(symbol=symbol), self.assertRaises(lab.LabError):
                    lab.audit_config(path)

    def test_missing_required_drivers_fail(self):
        with tempfile.TemporaryDirectory() as directory:
            path = self.config_file(directory)
            path.write_text(path.read_text().replace("CONFIG_POWER_RESET_GPIO=y", "# CONFIG_POWER_RESET_GPIO is not set"))
            with self.assertRaises(lab.LabError):
                lab.audit_config(path)

    def test_minimal_required_config_passes(self):
        with tempfile.TemporaryDirectory() as directory:
            self.assertEqual(lab.audit_config(self.config_file(directory))["CMDLINE_FORCE"], "y")

    def test_source_pins_are_exact_commits_not_placeholders(self):
        for name, item in lab.source_spec().items():
            with self.subTest(name=name):
                self.assertRegex(item["commit"], r"^[0-9a-f]{40}$")
                self.assertRegex(item["tag_object"], r"^[0-9a-f]{40}$")
                self.assertTrue(item["url"].startswith("https://"))


class DeviceTreeTests(unittest.TestCase):
    def test_disabled_controllers_pass(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "board.dtb"
            path.write_bytes(dtb_fixture(good_tree()))
            self.assertTrue(lab.verify_dtb(path)["disabled_internal_controllers"])

    def test_active_parent_not_hidden_by_disabled_child(self):
        tree = good_tree(status=b"okay\0")
        tree[2][1][2][0][2].append(("eeprom@50", {"status": b"disabled\0"}, []))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "board.dtb"
            path.write_bytes(dtb_fixture(tree))
            with self.assertRaises(lab.LabError):
                lab.verify_dtb(path)

    def test_truncated_or_corrupt_tree_fails(self):
        fixture = dtb_fixture(good_tree())
        for data in [fixture[:-1], b"bad", fixture[:40] + b"\xff" * len(fixture[40:])]:
            with self.subTest(size=len(data)), self.assertRaises(lab.LabError):
                lab.dtb_nodes(data)


if __name__ == "__main__":
    unittest.main()
