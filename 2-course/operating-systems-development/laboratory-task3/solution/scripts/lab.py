#!/usr/bin/env python3
"""Build and inspect ordinary files; never open a physical disk for writing."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import time
import zlib

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build"
CROSS_COMPILE = os.environ.get("CROSS_COMPILE", "arm-linux-gnueabi-")
RAM_BASE = 0xC0000000
RAM_SIZE = 64 * 1024 * 1024
LOAD_ADDRESS = 0xC0008000
SECTOR = 512
IMAGE_BYTES = 256 * 1024 * 1024
BOOT_START = 2048
BOOT_SECTORS = 131072
ROOT_START = BOOT_START + BOOT_SECTORS
ROOT_SECTORS = IMAGE_BYTES // SECTOR - ROOT_START
TOOLS = ["make", "gcc", "flex", "bison", "bc", "bzip2", "git", CROSS_COMPILE + "gcc",
         CROSS_COMPILE + "readelf", "mformat", "mcopy", "mmd", "mdir", "mkfs.ext4", "debugfs", "fakeroot"]
DENY_CONFIG = ["MTD", "EEPROM_AT24", "NVMEM", "RTC_NVMEM", "DEVMEM", "DEVKMEM", "I2C_CHARDEV",
               "GPIO_SYSFS", "GPIO_CDEV", "SPI_SPIDEV", "DEBUG_FS", "KEXEC", "KEXEC_FILE",
               "PROC_KCORE", "MAGIC_SYSRQ", "BPF_SYSCALL", "MODULES", "CPU_FREQ", "REMOTEPROC",
               "USB_MASS_STORAGE", "USB_GADGETFS", "USB_CONFIGFS", "SYSCON_REBOOT_MODE"]
REQUIRE_CONFIG = ["ARCH_DAVINCI_DA850", "ARM_APPENDED_DTB", "ARM_ATAG_DTB_COMPAT",
                  "CMDLINE_FORCE", "BLK_DEV_INITRD", "DEVTMPFS", "MMC_DAVINCI", "MMC_BLOCK",
                  "EXT4_FS", "POWER_RESET_GPIO", "USB_G_SERIAL", "U_SERIAL_CONSOLE", "USB_MUSB_DA8XX"]
FORBIDDEN_APPLETS = {"devmem", "flashcp", "flash_eraseall", "flash_lock", "flash_unlock",
                     "nandwrite", "nanddump", "i2cset", "i2ctransfer", "mknod", "mdev", "insmod",
                     "modprobe", "fdisk", "mkfs.ext2", "mkfs.vfat", "dd", "wget", "httpd", "telnetd"}
REQUIRED_APPLETS = {"sh", "init", "cat", "mount", "umount", "switch_root", "blkid", "sleep", "sync",
                    "poweroff", "uname", "echo", "grep", "ls", "cp", "rm", "mkdir", "touch"}


class LabError(RuntimeError):
    pass


def build_environment(base: dict[str, str] | None = None) -> dict[str, str]:
    env = dict(os.environ if base is None else base)
    if sys.platform.startswith("linux"):
        entries = []
        for entry in env.get("PATH", "").split(os.pathsep):
            if re.fullmatch(r"/[A-Za-z0-9_+./-]+", entry) and not re.match(r"^/mnt/[a-z](?:/|$)", entry):
                if entry not in entries:
                    entries.append(entry)
        for entry in ["/usr/local/bin", "/usr/bin", "/bin", "/usr/sbin", "/sbin"]:
            if entry not in entries:
                entries.append(entry)
        env["PATH"] = os.pathsep.join(entries)
        env["LC_ALL"] = "C"
    return env


def digest(path: Path) -> str:
    result = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            result.update(chunk)
    return result.hexdigest()


def regular(path: Path) -> Path:
    path = Path(path)
    for component in [path, *path.parents]:
        if component.exists() and (component.is_symlink() or
                bool(getattr(component.lstat(), "st_file_attributes", 0) & 0x400)):
            raise LabError(f"Symbolic/reparse path is not accepted: {component}")
    if not path.is_file() or not stat.S_ISREG(path.stat().st_mode):
        raise LabError(f"Expected an ordinary file: {path}")
    return path


def safe_directory(path: Path) -> Path:
    path = Path(path)
    for component in [path, *path.parents]:
        if component.is_symlink() or (component.exists() and
                bool(getattr(component.lstat(), "st_file_attributes", 0) & 0x400)):
            raise LabError(f"Symlink/reparse directory is forbidden: {component}")
    if path.exists() and not path.is_dir():
        raise LabError(f"Not a directory: {path}")
    path.mkdir(parents=True, exist_ok=True)
    return path


def safe_new_file(path: Path, directory: Path) -> Path:
    path, directory = Path(path).absolute(), Path(directory).absolute()
    try:
        relative = path.relative_to(directory)
    except ValueError as error:
        raise LabError("Output must remain inside its build directory") from error
    if not relative.parts or any(part in {"..", "."} for part in relative.parts):
        raise LabError("Invalid output path")
    text = str(path).replace("\\", "/")
    if text.startswith(("/dev/", "//", "\\\\")) or any(
            part.split(".")[0].upper() in {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)),
                                          *(f"LPT{i}" for i in range(1, 10))}
            for part in path.parts):
        raise LabError("A device path cannot be an output file")
    for component in [path, *path.parents]:
        if component.is_symlink() or (component.exists() and
                bool(getattr(component.lstat(), "st_file_attributes", 0) & 0x400)):
            raise LabError("Symlink/reparse output path is forbidden")
    if path.exists():
        raise LabError(f"Output already exists; retain it or move it manually: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def write_new(path: Path, data: bytes) -> None:
    safe_new_file(path, BUILD)
    with path.open("xb") as handle:
        handle.write(data)


def writable_output(path: Path, directory: Path | None = None) -> Path:
    directory = BUILD if directory is None else Path(directory)
    path, directory = Path(path).absolute(), directory.absolute()
    try:
        relative = path.relative_to(directory)
    except ValueError as error:
        raise LabError("Writable output must stay inside build") from error
    if not relative.parts or ".." in relative.parts:
        raise LabError("Invalid writable output")
    if not path.exists():
        return safe_new_file(path, directory)
    regular(path)
    if path.stat().st_nlink != 1:
        raise LabError(f"Hard-linked output is forbidden: {path}")
    return path


def atomic_write(path: Path, data: bytes, directory: Path | None = None) -> None:
    path = writable_output(path, directory)
    descriptor, temporary = tempfile.mkstemp(prefix=".write-", dir=path.parent)
    temp = Path(temporary)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        writable_output(path, directory)
        os.replace(temp, path)
    finally:
        if temp.exists():
            temp.unlink()


def write_json(path: Path, value: object) -> None:
    atomic_write(path, (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


def guard_build_tree(directory: Path) -> None:
    safe_directory(directory)
    for parent, directories, files in os.walk(directory, followlinks=False):
        for name in directories + files:
            path = Path(parent) / name
            mode = path.lstat()
            if path.is_symlink():
                try:
                    path.resolve(strict=True).relative_to(BUILD.resolve(strict=True))
                except (OSError, ValueError) as error:
                    raise LabError(f"Build symlink escapes build: {path}") from error
            elif bool(getattr(mode, "st_file_attributes", 0) & 0x400):
                raise LabError(f"Build reparse path is forbidden: {path}")
            elif stat.S_ISREG(mode.st_mode):
                if mode.st_nlink != 1:
                    raise LabError(f"Hard-linked build output is forbidden: {path}")
            elif not stat.S_ISDIR(mode.st_mode):
                raise LabError(f"Non-file build output is forbidden: {path}")


def run(args: list[str], cwd: Path = ROOT, *, env: dict[str, str] | None = None,
        capture: bool = False, timeout: int = 7200, input_data: str | None = None) -> str:
    safe_directory(BUILD)
    print("+", " ".join(map(str, args)), flush=True)
    result = subprocess.run(list(map(str, args)), cwd=cwd, env=build_environment(env), text=True, input=input_data,
                            stdout=subprocess.PIPE if capture else None,
                            stderr=subprocess.STDOUT if capture else None, check=False, timeout=timeout)
    if capture and result.stdout:
        print(result.stdout, end="", flush=True)
    if result.returncode:
        raise LabError(f"Command failed ({result.returncode}): {args[0]}")
    return result.stdout or ""


def require_tools(names: list[str]) -> None:
    missing = [name for name in names if shutil.which(name, path=build_environment()["PATH"]) is None]
    if missing:
        raise LabError("Missing tools (nothing installed automatically): " + ", ".join(missing))


def linux_workspace() -> None:
    if not sys.platform.startswith("linux"):
        raise LabError("Build in Ubuntu/WSL Linux, not Windows Python")
    if re.search(r"\s", str(ROOT)) or any(ord(char) > 127 for char in str(ROOT)):
        raise LabError("Copy Решение to a Linux directory with a simple path, e.g. ~/ev3-lab")
    if str(ROOT).startswith("/mnt/"):
        raise LabError("Use the Linux filesystem, not /mnt/c, for builds and symlinks")


def config_values(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in regular(path).read_text(encoding="utf-8").splitlines():
        match = re.fullmatch(r"CONFIG_([A-Za-z0-9_]+)=(.*)", line)
        if match:
            values[match[1]] = match[2]
        else:
            match = re.fullmatch(r"# CONFIG_([A-Za-z0-9_]+) is not set", line)
            if match:
                values[match[1]] = "n"
    return values


def apply_fragment(config: Path, fragment: Path, replacements: dict[str, str] | None = None) -> None:
    values = config_values(config)
    values.update(config_values(fragment))
    values.update(replacements or {})
    content = "\n".join(f"# CONFIG_{key} is not set" if value == "n" else f"CONFIG_{key}={value}"
                        for key, value in sorted(values.items())) + "\n"
    atomic_write(config, content.encode("utf-8"))


def audit_config(path: Path) -> dict[str, str]:
    values = config_values(path)
    enabled = [key for key in DENY_CONFIG if values.get(key, "n") != "n"]
    missing = [key for key in REQUIRE_CONFIG if values.get(key) != "y"]
    if enabled or missing:
        raise LabError(f"Kernel config rejected; forbidden enabled={enabled}; required absent={missing}")
    cmdline = values.get("CMDLINE", "")
    if "rdinit=/init" not in cmdline or "console=ttyGS0" not in cmdline:
        raise LabError("Forced kernel command line is incomplete")
    return values


def source_spec() -> dict:
    return json.loads((ROOT / "config/sources.json").read_text(encoding="utf-8"))


def source(name: str) -> Path:
    location = BUILD / "sources" / name
    if not location.exists():
        raise LabError(f"Sources absent: {name}; run fetch")
    safe_directory(location)
    if not (location / ".git").is_dir():
        raise LabError(f"Sources absent: {name}; run fetch")
    spec = source_spec()[name]
    commit = run(["git", "rev-parse", "HEAD"], location, capture=True).strip()
    tag = run(["git", "rev-parse", f"refs/tags/{spec['tag']}"], location, capture=True).strip()
    if commit != spec["commit"] or tag != spec["tag_object"]:
        raise LabError(f"Source pin mismatch for {name}")
    if run(["git", "status", "--porcelain", "--untracked-files=no"], location, capture=True).strip():
        raise LabError(f"Tracked upstream sources modified: {name}")
    return location


def fetch() -> None:
    require_tools(["git"])
    for name, spec in source_spec().items():
        if not re.fullmatch("[0-9a-f]{40}", spec["commit"]):
            raise LabError(f"Unresolved upstream commit: {name}")
        destination = BUILD / "sources" / name
        if not destination.exists():
            safe_directory(destination.parent)
            run(["git", "-c", "core.autocrlf=false", "-c", "http.version=HTTP/1.1", "-c", "http.lowSpeedLimit=100",
                 "-c", "http.lowSpeedTime=60", "clone", "--depth", "1", "--branch", spec["tag"],
                 spec["url"], str(destination)], timeout=1800)
        source(name)
    lock = {name: {**spec} for name, spec in source_spec().items()}
    write_json(BUILD / "sources-lock.json", lock)


def preflight() -> None:
    found = {name: shutil.which(name, path=build_environment()["PATH"]) for name in TOOLS}
    report = {"platform": sys.platform, "workspace": str(ROOT), "tools": found,
              "hardware_access": "none", "hardware_approval": False}
    safe_directory(BUILD)
    write_json(BUILD / "preflight.json", report)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    linux_workspace()
    require_tools(TOOLS)
    run([CROSS_COMPILE + "gcc", "--version"])


def elf_static_arm(path: Path) -> dict:
    data = regular(path).read_bytes()
    if len(data) < 52 or data[:6] != b"\x7fELF\x01\x01" or struct.unpack_from("<HH", data, 16) != (2, 40):
        raise LabError(f"Not a 32-bit little-endian ARM ELF: {path}")
    phoff, = struct.unpack_from("<I", data, 28)
    phentsize, phnum = struct.unpack_from("<HH", data, 42)
    if phnum and (phentsize < 32 or phoff + phentsize * phnum > len(data)):
        raise LabError("Truncated ELF program headers")
    for index in range(phnum):
        if struct.unpack_from("<I", data, phoff + phentsize * index)[0] in {2, 3}:
            raise LabError("ELF contains dynamic/interpreter segment; expected static ET_EXEC")
    require_tools([CROSS_COMPILE + "readelf"])
    attrs = run([CROSS_COMPILE + "readelf", "-A", str(path)], capture=True)
    if not re.search(r"Tag_CPU_arch:\s+v5TE(?:J)?\b", attrs):
        raise LabError("Expected explicit ARMv5TE/TEJ attributes; absence is not proof")
    if re.search(r"Tag_ABI_VFP_args:\s+VFP registers", attrs):
        raise LabError("Hard-float calling convention is incompatible")
    return {"sha256": digest(path), "bytes": len(data), "elf32_arm_static": True,
            "armv5_cpu_attribute_checked": True, "attributes": attrs,
            "thumb2_metadata_requires_instruction_review": bool(re.search(r"Tag_THUMB_ISA_use:\s+Thumb-2", attrs)),
            "instruction_execution_tested": False}


def make_args(name: str) -> tuple[Path, Path, list[str]]:
    linux_workspace()
    require_tools(["make", "gcc", CROSS_COMPILE + "gcc"])
    src = source(name)
    output = BUILD / ("kernel" if name == "linux" else name)
    safe_directory(output)
    guard_build_tree(output)
    leaves = [".config", ".config.old", "Makefile", "include/autoconf.h", "include/generated/autoconf.h"]
    leaves += {"busybox": ["busybox", "busybox_unstripped", "busybox.links"],
               "linux": ["vmlinux", "vmlinux.o", "System.map", "arch/arm/boot/Image", "arch/arm/boot/zImage", "scripts/dtc/dtc"],
               "uboot": ["u-boot", "u-boot.bin", "u-boot.img"]}[name]
    for leaf in leaves:
        writable_output(output / leaf)
    return src, output, ["make", "-C", str(src), f"O={output}", "ARCH=arm", f"CROSS_COMPILE={CROSS_COMPILE}"]


def busybox() -> None:
    require_tools(["bzip2"])
    src, out, args = make_args("busybox")
    run(args + ["allnoconfig"])
    apply_fragment(out / ".config", ROOT / "config/busybox.fragment", {"CROSS_COMPILER_PREFIX": json.dumps(CROSS_COMPILE)})
    run(args + ["oldconfig"], input_data="\n" * 10000)
    final_config = config_values(out / ".config")
    required_symbols = ["STATIC", "ASH", "INIT", "FEATURE_SH_MATH", "FEATURE_USE_INITTAB", "FEATURE_BLKID_TYPE", "FEATURE_VOLUMEID_EXT", "FEATURE_MOUNT_FLAGS", "BLKID", "VOLUMEID"]
    missing_symbols = [symbol for symbol in required_symbols if final_config.get(symbol) != "y"]
    if missing_symbols:
        raise LabError("BusyBox required configuration was not retained: " + ", ".join(missing_symbols))
    run(args + [f"-j{min(os.cpu_count() or 1, 4)}"])
    run(args + ["busybox.links"])
    elf_static_arm(out / "busybox")
    applet_list = out / "busybox.links"
    if not applet_list.is_file():
        raise LabError("BusyBox applet list missing")
    applets = {Path(line).name for line in applet_list.read_text().splitlines()}
    if applets & FORBIDDEN_APPLETS:
        raise LabError("Forbidden BusyBox applets: " + ", ".join(sorted(applets & FORBIDDEN_APPLETS)))
    if REQUIRED_APPLETS - applets:
        raise LabError("Required BusyBox applets missing: " + ", ".join(sorted(REQUIRED_APPLETS - applets)))
    write_json(BUILD / "busybox-applets.json", sorted(applets))


def newc_entry(name: str, payload: bytes, mode: int, inode: int,
               device: tuple[int, int] = (0, 0)) -> bytes:
    encoded = name.encode("utf-8") + b"\0"
    fields = [inode, mode, 0, 0, 1, 0, len(payload), 0, 0, device[0], device[1], len(encoded), 0]
    result = b"070701" + b"".join(f"{value:08x}".encode("ascii") for value in fields) + encoded
    result += b"\0" * (-len(result) % 4)
    result += payload
    result += b"\0" * (-len(payload) % 4)
    return result


def initramfs_archive(busybox_file: Path, init_file: Path) -> bytes:
    entries = [(".", b"", stat.S_IFDIR | 0o755), ("bin", b"", stat.S_IFDIR | 0o755),
               ("dev", b"", stat.S_IFDIR | 0o755), ("proc", b"", stat.S_IFDIR | 0o755),
               ("sys", b"", stat.S_IFDIR | 0o755), ("newroot", b"", stat.S_IFDIR | 0o755),
               ("bin/busybox", regular(busybox_file).read_bytes(), stat.S_IFREG | 0o755),
               ("bin/sh", b"busybox", stat.S_IFLNK | 0o777),
               ("init", regular(init_file).read_bytes().replace(b"\r\n", b"\n"), stat.S_IFREG | 0o755)]
    result = b"".join(newc_entry(name, content, mode, index + 1)
                      for index, (name, content, mode) in enumerate(entries))
    result += newc_entry("dev/console", b"", stat.S_IFCHR | 0o600, len(entries) + 1, (5, 1))
    result += newc_entry("dev/null", b"", stat.S_IFCHR | 0o666, len(entries) + 2, (1, 3))
    result += newc_entry("TRAILER!!!", b"", 0, len(entries) + 3)
    return result + b"\0" * (-len(result) % 512)


def dtb_nodes(data: bytes) -> dict[str, dict[str, bytes]]:
    if len(data) < 40 or data[:4] != b"\xd0\x0d\xfe\xed":
        raise LabError("Invalid DTB header")
    _, total, structure, strings, _, version, last_version, _, strings_size, structure_size = struct.unpack_from(">10I", data)
    if total != len(data) or version < 17 or last_version > 17 or structure + structure_size > total or strings + strings_size > total:
        raise LabError("Invalid DTB bounds/version")
    names = data[strings:strings + strings_size]
    cursor, end, stack, nodes = structure, structure + structure_size, [], {}
    while cursor + 4 <= end:
        token, = struct.unpack_from(">I", data, cursor)
        cursor += 4
        if token == 1:
            zero = data.find(b"\0", cursor, end)
            if zero < 0:
                raise LabError("Unterminated DTB node")
            name = data[cursor:zero].decode("ascii")
            stack.append(name)
            path = "/" + "/".join(stack[1:])
            if path in nodes:
                raise LabError("Duplicate DTB node")
            nodes[path] = {}
            cursor = (zero + 4) & ~3
        elif token == 2:
            if not stack:
                raise LabError("Unbalanced DTB")
            stack.pop()
        elif token == 3:
            if not stack or cursor + 8 > end:
                raise LabError("Invalid DTB property")
            length, name_offset = struct.unpack_from(">II", data, cursor)
            cursor += 8
            name_end = names.find(b"\0", name_offset)
            if name_offset >= len(names) or name_end < 0 or cursor + length > end:
                raise LabError("Invalid DTB property bounds")
            name = names[name_offset:name_end].decode("ascii")
            path = "/" + "/".join(stack[1:])
            if name in nodes[path]:
                raise LabError("Duplicate DTB property")
            nodes[path][name] = data[cursor:cursor + length]
            cursor = (cursor + length + 3) & ~3
        elif token == 4:
            pass
        elif token == 9:
            if stack:
                raise LabError("Unbalanced DTB at END")
            return nodes
        else:
            raise LabError("Unknown DTB token")
    raise LabError("Missing DTB END token")


def verify_dtb(path: Path, dtc: Path | None = None) -> dict:
    regular(path)
    data = path.read_bytes()
    if len(data) < 40 or data[:4] != b"\xd0\x0d\xfe\xed" or struct.unpack_from(">I", data, 4)[0] != len(data):
        raise LabError("Invalid DTB header/size")
    nodes = dtb_nodes(data)
    if nodes.get("/", {}).get("model") != b"LEGO MINDSTORMS EV3 - SD laboratory\0":
        raise LabError("Unexpected DTB model")
    memory = nodes.get("/memory@c0000000", {}).get("reg")
    if memory != struct.pack(">II", RAM_BASE, RAM_SIZE):
        raise LabError("DTB must describe exactly the EV3 64 MiB RAM bank")
    for address in ["i2c@22000", "spi@41000", "spi@30e000"]:
        matching = [props for name, props in nodes.items() if name.endswith("/" + address)]
        if not matching:
            # Older DTs use absolute physical addresses instead of ranges-relative addresses.
            absolute = {"i2c@22000": "i2c@1c22000", "spi@41000": "spi@1c41000", "spi@30e000": "spi@1f0e000"}[address]
            matching = [props for name, props in nodes.items() if name.endswith("/" + absolute)]
        if len(matching) != 1:
            raise LabError(f"Expected DaVinci controller missing: {address}")
        if matching[0].get("status") != b"disabled\0":
            raise LabError(f"Internal-memory controller not disabled: {address}")
    compatibles = [part for props in nodes.values() for part in props.get("compatible", b"").split(b"\0")]
    if b"syscon-reboot-mode" in compatibles:
        raise LabError("Firmware-update reboot selector remains in DTB")
    if b"gpio-poweroff" not in compatibles or not any(props.get("dr_mode") == b"peripheral\0" for props in nodes.values()):
        raise LabError("Poweroff/peripheral USB description missing")
    poweroffs = [props for props in nodes.values() if b"gpio-poweroff" in props.get("compatible", b"").split(b"\0")]
    if len(poweroffs) != 1 or len(poweroffs[0].get("gpios", b"")) != 12 or struct.unpack(">III", poweroffs[0]["gpios"])[1:] != (107, 1):
        raise LabError("Unexpected EV3 poweroff GPIO description")
    return {"sha256": digest(path), "size": len(data), "disabled_internal_controllers": True}


def create_rootfs() -> Path:
    linux_workspace()
    busy = regular(BUILD / "busybox/busybox")
    elf_static_arm(busy)
    binary = regular(BUILD / "kernel-info-arm")
    elf_static_arm(binary)
    tree = BUILD / "rootfs"
    if tree.exists():
        raise LabError("build/rootfs already exists; retain it or move it manually before rebuilding")
    for directory in ["bin", "sbin", "etc", "dev", "proc", "sys", "root", "tmp", "mnt", "usr/bin"]:
        (tree / directory).mkdir(parents=True, exist_ok=True)
    (tree / "tmp").chmod(0o1777)
    shutil.copyfile(busy, tree / "bin/busybox")
    (tree / "bin/busybox").chmod(0o755)
    shutil.copyfile(binary, tree / "root/kernel-info")
    (tree / "root/kernel-info").chmod(0o755)
    applets = json.loads(regular(BUILD / "busybox-applets.json").read_text())
    if set(applets) & FORBIDDEN_APPLETS:
        raise LabError("Unsafe BusyBox applet list")
    for applet in applets:
        if not re.fullmatch(r"[A-Za-z0-9_+.[\]-]+", applet):
            raise LabError("Invalid applet name")
        if applet != "busybox":
            (tree / "bin" / applet).symlink_to("busybox")
    (tree / "sbin/init").symlink_to("../bin/busybox")
    for file in (ROOT / "rootfs/etc").iterdir():
        if not file.is_file():
            raise LabError("Unexpected rootfs template entry")
        shutil.copyfile(regular(file), tree / "etc" / file.name)
        (tree / "etc" / file.name).chmod(0o755 if file.name in {"rcS", "rcK"} else 0o644)
    return tree


def make_uimage(payload: bytes, name: str = "EV3 Linux 6.18 SD-only") -> bytes:
    if len(payload) > 12 * 1024 * 1024:
        raise LabError("Compressed payload exceeds conservative 12 MiB limit")
    header = struct.pack(">7I4B32s", 0x27051956, 0, 0, len(payload), LOAD_ADDRESS,
                         LOAD_ADDRESS, zlib.crc32(payload), 5, 2, 2, 0,
                         name.encode("ascii")[:32].ljust(32, b"\0"))
    header = header[:4] + struct.pack(">I", zlib.crc32(header)) + header[8:]
    return header + payload


def inspect_uimage(path: Path) -> dict:
    data = regular(path).read_bytes()
    if len(data) < 64:
        raise LabError("Truncated uImage")
    magic, crc, timestamp, size, load, entry, dcrc, osid, arch, kind, compression, name = struct.unpack(">7I4B32s", data[:64])
    header = data[:4] + b"\0\0\0\0" + data[8:64]
    if (magic != 0x27051956 or zlib.crc32(header) != crc or size != len(data) - 64
            or zlib.crc32(data[64:]) != dcrc or (osid, arch, kind, compression) != (5, 2, 2, 0)
            or load != LOAD_ADDRESS or entry != LOAD_ADDRESS or size > 12 * 1024 * 1024):
        raise LabError("uImage header/CRC/address/size rejected")
    return {"load": hex(load), "entry": hex(entry), "payload_bytes": size, "sha256": digest(path),
            "hardware_load_address_verified": False, "reserved_upper_ram_bytes": 8 * 1024 * 1024}


def verify_uimage_payload(path: Path, zimage: Path, dtb: Path) -> None:
    inspect_uimage(path)
    expected = regular(zimage).read_bytes() + regular(dtb).read_bytes()
    if regular(path).read_bytes()[64:] != expected:
        raise LabError("uImage payload differs from approved zImage + DTB")


def kernel() -> None:
    src, out, args = make_args("linux")
    require_tools(["flex", "bison", "bc"])
    bb = regular(BUILD / "busybox/busybox")
    elf_static_arm(bb)
    atomic_write(BUILD / "initramfs.cpio", initramfs_archive(bb, ROOT / "initramfs/init"))
    run(args + ["davinci_all_defconfig"])
    apply_fragment(out / ".config", ROOT / "config/linux.fragment", {
        "INITRAMFS_SOURCE": json.dumps(str(BUILD / "initramfs.cpio"))})
    run(args + ["olddefconfig"])
    audit_config(out / ".config")
    release = run(args + ["-s", "kernelrelease"], capture=True).splitlines()[-1].strip()
    if release != "6.18.0":
        raise LabError(f"Expected kernelrelease 6.18.0, got {release!r}")
    run(args + [f"-j{min(os.cpu_count() or 1, 4)}", "zImage", "ti/davinci/da850-lego-ev3.dtb"])
    upstream_dts = src / "arch/arm/boot/dts/ti/davinci"
    preprocessed = BUILD / "ev3-lab.preprocessed.dts"
    writable_output(preprocessed)
    writable_output(BUILD / "ev3-lab.dtb")
    run([CROSS_COMPILE + "gcc", "-E", "-nostdinc", "-undef", "-D__DTS__", "-x", "assembler-with-cpp",
         "-I", str(upstream_dts), "-I", str(src / "include"),
         str(ROOT / "config/ev3-lab.dts"), "-o", str(preprocessed)])
    run([str(out / "scripts/dtc/dtc"), "-I", "dts", "-O", "dtb", "-o", str(BUILD / "ev3-lab.dtb"), str(preprocessed)])
    dtb = regular(BUILD / "ev3-lab.dtb").read_bytes()
    if dtb[:4] != b"\xd0\x0d\xfe\xed":
        raise LabError("DTB magic mismatch")
    verify_dtb(BUILD / "ev3-lab.dtb", out / "scripts/dtc/dtc")
    image = regular(out / "arch/arm/boot/Image")
    if image.stat().st_size > 28 * 1024 * 1024:
        raise LabError("Uncompressed Image exceeds conservative 28 MiB limit")
    payload = regular(out / "arch/arm/boot/zImage").read_bytes() + dtb
    destination = BUILD / "uImage"
    write_new(destination, make_uimage(payload))
    inspect_uimage(destination)
    write_json(BUILD / "kernel-source-check.json", {
        "kernelrelease": release, "upstream_dts_sha256": digest(upstream_dts / "da850-lego-ev3.dts"),
        "override_dts_sha256": digest(ROOT / "config/ev3-lab.dts"),
        "config_sha256": digest(out / ".config"), "uncompressed_Image_bytes": image.stat().st_size,
        "zImage_sha256": digest(out / "arch/arm/boot/zImage"),
        "dtb_sha256": digest(BUILD / "ev3-lab.dtb"),
        "initramfs_sha256": digest(BUILD / "initramfs.cpio"),
        "init_template_sha256": digest(ROOT / "initramfs/init"),
        "busybox_sha256": digest(bb),
        "linux_fragment_sha256": digest(ROOT / "config/linux.fragment"),
        "source_commit": source_spec()["linux"]["commit"],
        "hardware_tested": False})


def uboot() -> None:
    src, out, args = make_args("uboot")
    run(args + ["legoev3_defconfig"])
    values = config_values(out / ".config")
    for name in list(values):
        if name.startswith("ENV_IS_IN_"):
            values[name] = "n"
    values.update({"ENV_IS_NOWHERE": "y", "BOOTCOMMAND": '"echo Educational build only; No SD install;"',
                   "CMD_SAVEENV": "n", "CMD_SF": "n", "CMD_EEPROM": "n"})
    atomic_write(out / ".config", ("\n".join(f"# CONFIG_{key} is not set" if value == "n" else f"CONFIG_{key}={value}"
                                             for key, value in values.items()) + "\n").encode("utf-8"))
    run(args + ["olddefconfig"])
    final = config_values(out / ".config")
    if final.get("ENV_IS_NOWHERE") != "y" or any(value == "y" for key, value in final.items() if key.startswith("ENV_IS_IN_")):
        raise LabError("U-Boot persistent environment is not disabled")
    run(args + [f"-j{min(os.cpu_count() or 1, 4)}"])
    regular(out / "u-boot")
    print("U-Boot built only as an educational artifact. NEVER copy it to SD or flash.")


def mbr_bytes() -> bytes:
    mbr = bytearray(512)
    for index, (start, size, kind, active) in enumerate([
            (BOOT_START, BOOT_SECTORS, 0x0B, 0x80), (ROOT_START, ROOT_SECTORS, 0x83, 0)]):
        struct.pack_into("<B3sB3sII", mbr, 446 + 16 * index, active, b"\xfe\xff\xff", kind,
                         b"\xfe\xff\xff", start, size)
    mbr[510:] = b"\x55\xaa"
    return bytes(mbr)


def image() -> None:
    linux_workspace()
    require_tools(["mformat", "mcopy", "mkfs.ext4", "fakeroot", "debugfs", "mdir"])
    audit_config(BUILD / "kernel/.config")
    audit_kernel_record()
    inspect_uimage(BUILD / "uImage")
    verify_uimage_payload(BUILD / "uImage", BUILD / "kernel/arch/arm/boot/zImage", BUILD / "ev3-lab.dtb")
    target = safe_new_file(BUILD / "sd.img", BUILD)
    rootfs = create_rootfs()
    with tempfile.TemporaryDirectory(prefix="image-stage-", dir=BUILD) as temp:
        staging = Path(temp)
        boot, root = staging / "boot.fat", staging / "root.ext4"
        with boot.open("xb") as handle:
            handle.truncate(BOOT_SECTORS * SECTOR)
        run(["mformat", "-F", "-v", "EV3BOOT", "-i", str(boot), "::"])
        run(["mcopy", "-i", str(boot), str(BUILD / "uImage"), "::/uImage"])
        with root.open("xb") as handle:
            handle.truncate(ROOT_SECTORS * SECTOR)
        run(["fakeroot", "--", "sh", str(ROOT / "scripts/make_ext4.sh"), str(rootfs), str(root)])
        verify_root_ext4(root)
        with target.open("xb") as output:
            output.truncate(IMAGE_BYTES)
            output.seek(0)
            output.write(mbr_bytes())
            for file, sector in [(boot, BOOT_START), (root, ROOT_START)]:
                output.seek(sector * SECTOR)
                with regular(file).open("rb") as input_file:
                    shutil.copyfileobj(input_file, output)
        print("Created ordinary file:", target)
    audit()


def verify_root_ext4(path: Path) -> dict:
    regular(path)
    require_tools(["debugfs"])
    for name, permissions in [("/root/kernel-info", "0755"), ("/etc/rcS", "0755"), ("/etc/rcK", "0755")]:
        output = run(["debugfs", "-R", f"stat {name}", str(path)], capture=True)
        if not re.search(r"User:\s+0\s+Group:\s+0\b", output) or not re.search(r"Mode:\s+0?" + permissions.lstrip("0") + r"\b", output):
            raise LabError(f"Rootfs owner/mode mismatch: {name}")
    marker = run(["debugfs", "-R", "cat /etc/ev3-lab-id", str(path)], capture=True)
    if "EV3-LAB-SD-ONLY-v1" not in marker:
        raise LabError("Rootfs marker missing")
    approved = {"/bin/busybox": BUILD / "busybox/busybox", "/root/kernel-info": BUILD / "kernel-info-arm"}
    approved.update({"/etc/" + file.name: file for file in (ROOT / "rootfs/etc").iterdir() if file.is_file()})
    hashes = {}
    with tempfile.TemporaryDirectory(prefix="root-verify-", dir=BUILD) as temp:
        for index, (name, original) in enumerate(approved.items()):
            destination = Path(temp) / f"file-{index}"
            run(["debugfs", "-R", f"dump {name} {destination}", str(path)], capture=True)
            if not destination.is_file() or digest(destination) != digest(regular(original)):
                raise LabError(f"Rootfs bytes do not match approved input: {name}")
            hashes[name] = digest(destination)
    init_stat = run(["debugfs", "-R", "stat /sbin/init", str(path)], capture=True)
    if not re.search(r"Type:\s+symlink\b", init_stat) or 'Fast link dest: "../bin/busybox"' not in init_stat:
        raise LabError("Unexpected /sbin/init target")
    applets = json.loads(regular(BUILD / "busybox-applets.json").read_text())
    directories = {
        "/": {"bin", "sbin", "etc", "dev", "proc", "sys", "root", "tmp", "mnt", "usr", "lost+found"},
        "/bin": set(applets) | {"busybox"}, "/sbin": {"init"},
        "/etc": {file.name for file in (ROOT / "rootfs/etc").iterdir() if file.is_file()},
        "/root": {"kernel-info"}, "/usr": {"bin"}, "/usr/bin": set(),
        "/dev": set(), "/proc": set(), "/sys": set(), "/tmp": set(), "/mnt": set(), "/lost+found": set(),
    }
    for directory, expected_names in directories.items():
        listing = run(["debugfs", "-R", f"ls -p {directory}", str(path)], capture=True)
        if ext4_directory_names(listing) != expected_names:
            raise LabError(f"Unexpected rootfs directory entries: {directory}")
    for applet in applets:
        if not re.fullmatch(r"[A-Za-z0-9_+.[\]-]+", applet):
            raise LabError("Invalid applet alias name")
        if applet == "busybox":
            continue
        output = run(["debugfs", "-R", f"stat /bin/{applet}", str(path)], capture=True)
        if not re.search(r"Type:\s+symlink\b", output) or 'Fast link dest: "busybox"' not in output:
            raise LabError(f"Unexpected BusyBox applet alias: {applet}")
    return {"root_ownership": True, "kernel_info_mode": "0755", "marker": True, "approved_file_hashes": hashes}


def ext4_directory_names(listing: str) -> set[str]:
    names = []
    for line in listing.splitlines():
        match = re.match(r"^/([0-9]+)/[0-7]+/[0-9]+/[0-9]+/([^/]*)/", line)
        if match and int(match[1]) != 0:
            names.append(match[2])
    if "." not in names or ".." not in names or len(names) != len(set(names)):
        raise LabError("Invalid or missing debugfs directory listing")
    return set(names) - {".", ".."}


def inspect_image(path: Path) -> dict:
    regular(path)
    if path.stat().st_size != IMAGE_BYTES:
        raise LabError("Unexpected image size")
    with path.open("rb") as handle:
        header = handle.read(512)
        if header != mbr_bytes():
            raise LabError("Unexpected MBR/partition boundaries")
        handle.seek(BOOT_START * SECTOR)
        fat = handle.read(512)
        if fat[82:90] != b"FAT32   " or fat[510:512] != b"\x55\xaa":
            raise LabError("FAT32 signature missing")
        handle.seek(ROOT_START * SECTOR + 1024)
        superblock = handle.read(1024)
        if superblock[56:58] != b"\x53\xef" or superblock[120:136].rstrip(b"\0") != b"EV3ROOT":
            raise LabError("Root ext4 signature/label mismatch")
    return {"bytes": path.stat().st_size, "sha256": digest(path), "boot_start_sector": BOOT_START,
            "root_start_sector": ROOT_START, "root_label": "EV3ROOT"}


def audit_kernel_record() -> dict:
    record = json.loads(regular(BUILD / "kernel-source-check.json").read_text(encoding="utf-8"))
    expected = {
        "config_sha256": BUILD / "kernel/.config",
        "zImage_sha256": BUILD / "kernel/arch/arm/boot/zImage",
        "dtb_sha256": BUILD / "ev3-lab.dtb",
        "initramfs_sha256": BUILD / "initramfs.cpio",
        "init_template_sha256": ROOT / "initramfs/init",
        "busybox_sha256": BUILD / "busybox/busybox",
        "linux_fragment_sha256": ROOT / "config/linux.fragment",
        "override_dts_sha256": ROOT / "config/ev3-lab.dts",
    }
    for key, path in expected.items():
        if record.get(key) != digest(regular(path)):
            raise LabError(f"Kernel build record does not match current artifact/input: {key}")
    if record.get("kernelrelease") != "6.18.0" or record.get("source_commit") != source_spec()["linux"]["commit"]:
        raise LabError("Kernel build record version/source mismatch")
    return record


def audit() -> None:
    audit_config(BUILD / "kernel/.config")
    record = audit_kernel_record()
    kernel_info = elf_static_arm(BUILD / "kernel-info-arm")
    busy = elf_static_arm(BUILD / "busybox/busybox")
    uimage = inspect_uimage(BUILD / "uImage")
    dtb = verify_dtb(BUILD / "ev3-lab.dtb", BUILD / "kernel/scripts/dtc/dtc")
    verify_uimage_payload(BUILD / "uImage", BUILD / "kernel/arch/arm/boot/zImage", BUILD / "ev3-lab.dtb")
    image_info = inspect_image(BUILD / "sd.img")
    applets = set(json.loads(regular(BUILD / "busybox-applets.json").read_text()))
    if applets & FORBIDDEN_APPLETS:
        raise LabError("Forbidden applet present")
    require_tools(["mcopy", "mdir", "debugfs"])
    with tempfile.TemporaryDirectory(prefix="audit-stage-", dir=BUILD) as temp:
        staging = Path(temp)
        rootpart = staging / "root.ext4"
        with regular(BUILD / "sd.img").open("rb") as source_file, rootpart.open("xb") as destination:
            source_file.seek(ROOT_START * SECTOR)
            shutil.copyfileobj(source_file, destination)
        root_details = verify_root_ext4(rootpart)
        copied_image = staging / "uImage"
        fat_address = str(BUILD / "sd.img") + "@@" + str(BOOT_START * SECTOR)
        listing = run(["mdir", "-a", "-b", "-i", fat_address, "::/"], capture=True)
        if [line.strip() for line in listing.splitlines() if line.strip()] != ["::/uImage"]:
            raise LabError("Unexpected files on boot partition")
        run(["mcopy", "-i", fat_address, "::/uImage", str(copied_image)])
        if digest(copied_image) != digest(BUILD / "uImage"):
            raise LabError("Boot filesystem contains a different uImage")
    report = {"computer_file_checks": "passed", "hardware_approval": False,
              "hardware_tested": False, "stock_firmware": "unknown", "kernel_info": kernel_info,
              "busybox": busy, "uImage": uimage, "dtb": dtb, "image": image_info, "rootfs": root_details,
              "kernel_build_record": record,
              "not_proven": ["stock loader memory/load addresses", "USB console on physical EV3",
                             "normal and emergency shutdown", "absence of every possible hardware side effect"]}
    write_json(BUILD / "audit.json", report)
    print(json.dumps(report, ensure_ascii=False, indent=2))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["preflight", "fetch", "busybox", "kernel", "uboot", "image", "audit"])
    args = parser.parse_args()
    try:
        globals()[args.command]()
    except (LabError, OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"STOP: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
