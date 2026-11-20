"""Compile the EV3 description against the exact downloaded Linux sources."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
LINUX = Path(os.environ.get("EV3_LINUX_SOURCE", ROOT / "build/sources/linux"))
DTC = Path(os.environ.get("EV3_DTC", ROOT / "build/kernel/scripts/dtc/dtc"))
COMPILER = os.environ.get("CROSS_COMPILE", "arm-linux-gnueabi-") + "gcc"


class BoardSourceTests(unittest.TestCase):
    @unittest.skipUnless(
        DTC.is_file() and (LINUX / "arch/arm/boot/dts/ti/davinci/da850-lego-ev3.dts").is_file()
        and shutil.which(COMPILER),
        "Requires the pinned Linux sources, built dtc and ARM preprocessor",
    )
    def test_board_override_has_no_dangling_phandle_references(self):
        with tempfile.TemporaryDirectory(prefix="ev3-dts-test-") as directory:
            preprocessed = Path(directory) / "board.dts"
            blob = Path(directory) / "board.dtb"
            preprocess = subprocess.run(
                [COMPILER, "-E", "-nostdinc", "-undef", "-D__DTS__", "-x", "assembler-with-cpp",
                 "-I", str(LINUX / "arch/arm/boot/dts/ti/davinci"), "-I", str(LINUX / "include"),
                 str(ROOT / "config/ev3-lab.dts"), "-o", str(preprocessed)],
                capture_output=True, text=True,
            )
            self.assertEqual(preprocess.returncode, 0, preprocess.stderr)
            compiled = subprocess.run(
                [str(DTC), "-I", "dts", "-O", "dtb", "-o", str(blob), str(preprocessed)],
                capture_output=True, text=True,
            )
            self.assertEqual(compiled.returncode, 0, compiled.stderr)
            self.assertEqual(blob.read_bytes()[:4], bytes.fromhex("d00dfeed"))


if __name__ == "__main__":
    unittest.main()
