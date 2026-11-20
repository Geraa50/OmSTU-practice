"""Linux integration tests; run after compiling build/kernel-info-host."""

import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest


SOLUTION = Path(__file__).resolve().parents[1]
BINARY = Path(os.environ.get("KERNEL_INFO_BIN", SOLUTION / "build/kernel-info-host"))
ANNOTATED = os.environ.get("KERNEL_INFO_ANNOTATED_BIN")


@unittest.skipUnless(os.name == "posix", "C integration tests require Linux")
class KernelInfoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not BINARY.is_file():
            raise RuntimeError(f"Compile the Linux test binary first: {BINARY}")

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="ev3-proc-test-")
        self.addCleanup(self.temporary.cleanup)
        self.proc = Path(self.temporary.name)
        (self.proc / "sys/kernel").mkdir(parents=True)
        self.write("sys/kernel/osrelease", "6.18.0-lab\n")
        self.write("uptime", "123.45 246.90\n")
        self.write("mounts", "/dev/mmcblk0p2 / ext4 rw,relatime 0 0\nproc /proc proc rw 0 0\n")
        for name in ("1", "42", "803"):
            (self.proc / name).mkdir()

    def write(self, name, text):
        (self.proc / name).write_text(text, encoding="utf-8")

    def run_program(self, *arguments, binary=BINARY):
        return subprocess.run(
            [str(binary), *arguments], text=True, encoding="utf-8",
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=10, check=False,
        )

    def fixture_result(self, binary=BINARY):
        return self.run_program("--proc-root", str(self.proc), binary=binary)

    def assert_failure(self, result, fragment):
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(fragment, result.stderr)

    def test_complete_fixture(self):
        result = self.fixture_result()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertEqual(result.stdout, (
            "Версия ядра: 6.18.0-lab\n"
            "Время работы: 123.45 с\n"
            "Процессов (снимок /proc): 3\n"
            "Смонтированные файловые системы:\n"
            "/dev/mmcblk0p2 -> / (ext4; rw,relatime)\n"
            "proc -> /proc (proc; rw)\n"
        ))

    def test_only_numeric_top_level_directories(self):
        (self.proc / "self").symlink_to(self.proc / "1", target_is_directory=True)
        (self.proc / "999").symlink_to(self.proc / "42", target_is_directory=True)
        (self.proc / "12x").mkdir()
        (self.proc / "77").write_text("numeric file is not a process")
        (self.proc / "1/task/1001").mkdir(parents=True)
        result = self.fixture_result()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Процессов (снимок /proc): 3\n", result.stdout)

    def test_empty_process_snapshot(self):
        for name in ("1", "42", "803"):
            (self.proc / name).rmdir()
        self.assertIn("Процессов (снимок /proc): 0\n", self.fixture_result().stdout)

    def test_mount_escape_sequences(self):
        self.write("mounts", r"/dev/a /media/my\040disk ext4 rw 0 0" + "\n" +
                   r"tmpfs /a\011b\012c\134d tmpfs rw 0 0" + "\n")
        result = self.fixture_result()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("/media/my disk", result.stdout)
        self.assertIn(r"/a\tb\nc\\d", result.stdout)
        self.assertEqual(len(result.stdout.splitlines()), 6)

    def test_large_mount_list_is_not_truncated(self):
        self.write("mounts", "".join(f"tmpfs /m/{number} tmpfs rw 0 0\n" for number in range(2500)))
        result = self.fixture_result()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.count("(tmpfs; rw)"), 2500)
        self.assertIn("/m/2499", result.stdout)

    def test_literal_backslash_in_wsl_driver_options(self):
        self.write("mounts", r"C:\134 /mnt/c 9p rw,path=C:\;uid=1000 0 0" + "\n")
        result = self.fixture_result()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(r"path=C:\\;uid=1000", result.stdout)

    def test_release_without_final_newline(self):
        self.write("sys/kernel/osrelease", "6.18.0")
        self.assertEqual(self.fixture_result().returncode, 0)

    def test_invalid_release_values(self):
        for text in ("", "\n", "6.18 bad\n", "x" * 256 + "\n", "6.18\nsecond\n", "6.18\x00hidden\n"):
            with self.subTest(text=repr(text)):
                self.write("sys/kernel/osrelease", text)
                self.assert_failure(self.fixture_result(), "Некоррект")

    def test_missing_release(self):
        (self.proc / "sys/kernel/osrelease").unlink()
        self.assert_failure(self.fixture_result(), "osrelease")

    def test_invalid_uptime_values(self):
        for text in ("", "garbage\n", "-1 0\n", "nan 0\n", "inf 0\n", "1e999 0\n",
                     "1\n", "1 -2\n", "1 nan\n", "1 2 extra\n", "1 2\n3 4\n", "1\x00 2\n"):
            with self.subTest(text=repr(text)):
                self.write("uptime", text)
                self.assert_failure(self.fixture_result(), "Некоррект")

    def test_idle_can_exceed_uptime_on_multicore_host(self):
        self.write("uptime", "1.25 800.75\n")
        self.assertEqual(self.fixture_result().returncode, 0)

    def test_missing_uptime(self):
        (self.proc / "uptime").unlink()
        self.assert_failure(self.fixture_result(), "uptime")

    def test_missing_mounts(self):
        (self.proc / "mounts").unlink()
        self.assert_failure(self.fixture_result(), "mounts")

    def test_malformed_mount_rows(self):
        for text in ("missing fields\n", "a / ext4 rw x 0\n", "a / ext4 rw 0 -1\n",
                     "a / ext4 rw 0 0 extra\n", r"a /bad\04 ext4 rw 0 0" + "\n",
                     r"a /bad\000 ext4 rw 0 0" + "\n", r"a /bad\777 ext4 rw 0 0" + "\n",
                     "a /hidden\x00data ext4 rw 0 0\n"):
            with self.subTest(text=repr(text)):
                self.write("mounts", text)
                self.assert_failure(self.fixture_result(), "mounts")

    def test_empty_mounts_is_reported(self):
        self.write("mounts", "\n  \n")
        self.assert_failure(self.fixture_result(), "В mounts нет записей")

    def test_missing_proc_directory(self):
        result = self.run_program("--proc-root", str(self.proc / "missing"))
        self.assert_failure(result, "Не удалось открыть")

    def test_invalid_arguments(self):
        for args in (("--unknown",), ("--proc-root",), ("--proc-root", ""), ("a", "b", "c")):
            with self.subTest(args=args):
                self.assert_failure(self.run_program(*args), "Использование")

    def test_help(self):
        result = self.run_program("--help")
        self.assertEqual(result.returncode, 0)
        self.assertIn("--proc-root", result.stdout)

    def test_real_linux_measurements(self):
        uptime_before = float(Path("/proc/uptime").read_text().split()[0])
        result = self.run_program()
        uptime_after = float(Path("/proc/uptime").read_text().split()[0])
        self.assertEqual(result.returncode, 0, result.stderr)
        expected_release = Path("/proc/sys/kernel/osrelease").read_text().strip()
        self.assertIn(f"Версия ядра: {expected_release}\n", result.stdout)
        seconds = float(re.search(r"Время работы: (\S+) с", result.stdout).group(1))
        self.assertGreaterEqual(seconds, uptime_before - 0.02)
        self.assertLessEqual(seconds, uptime_after + 0.02)
        processes = int(re.search(r"Процессов \(снимок /proc\): (\d+)", result.stdout).group(1))
        self.assertGreater(processes, 0)
        self.assertIn(" -> /proc (proc;", result.stdout)

    @unittest.skipUnless(ANNOTATED, "Set KERNEL_INFO_ANNOTATED_BIN for compiled-copy equivalence")
    def test_annotated_copy_equivalence(self):
        original = self.fixture_result()
        annotated = self.fixture_result(binary=Path(ANNOTATED))
        self.assertEqual((annotated.returncode, annotated.stdout, annotated.stderr),
                         (original.returncode, original.stdout, original.stderr))
        self.write("mounts", "bad input\n")
        original = self.fixture_result()
        annotated = self.fixture_result(binary=Path(ANNOTATED))
        self.assertEqual((annotated.returncode, annotated.stdout, annotated.stderr),
                         (original.returncode, original.stdout, original.stderr))


if __name__ == "__main__":
    unittest.main(verbosity=2)
