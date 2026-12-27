"""The model of the search by meaning with its three packages. Only the step `meaning` loads them from the internet, and
everything else works without them."""

import contextlib
import ctypes
import hashlib
import http.client
import math
import operator
import os
import platform
import re
import shutil
import ssl
import subprocess
import sys
import sysconfig
import urllib.request
from array import array
from importlib.util import find_spec

from files import Refusal, read_json, when_free, write_file, write_json
from packages import PACKAGES

# Exactly this revision. Its licence is Apache 2.0. Whoever takes another model has to empty the table `vectors` too,
# because numbers of two models cannot be compared.
MODEL_ADDRESS = ("https://huggingface.co/Qdrant/Qwen3-Embedding-0.6B-onnx/resolve/"
                 "af95f2c416ffe9379369ad64f9113e865db6112c")
PACKAGES_ADDRESS = "https://pypi.org/simple"
# The size and the SHA-256 of each file.
MODEL_FILES = {
    "tokenizer.json": (11423705, "def76fb086971c7867b829c23a26261e38d9d74e02139253b38aeb9df8b4b50a"),
    "onnx/model_quantized.onnx": (1120604114, "b39d0623bfc7d2dfc2dcc0d32152c5c5b8d61e9e74679e8222dcce5cf32486b9"),
}
BLOCK = 1 << 20
# 1000 letters of English are about 230 tokens, and 1000 of another script up to 3500. Those took 15 seconds.
MOST_TOKENS = 512
# The first numbers that the model gives for this sentence, times 1000 and one byte each. Another processor rounds a
# little differently, and sentences about something else come to 0.7 at most.
KNOWN_SENTENCE = "The ferry leaves the harbor every day at seven."
KNOWN_NUMBERS = (
    "e415fdf030c03d0ad927f3294afcd953faf452071c331b2f4507d9272f162b13e20fe5fb1ff3022eee12f512c113fe0a"
    "cee0f216fa04ffd3f0ec30e2fc2ececa0a290cf2cbf81900faf4e72619cd0418e731fc22fb34c6d00f2a15e5e1e1f812"
    "e448f6e4fd10e11d1d2de1111fee1317f1f50f0d39d70be5fb0feef52f21ec09")
LIKE_THE_KNOWN = 0.85


class Broken(Exception):
    """The search by meaning does not work, and the text says why."""


@contextlib.contextmanager
def only_this_search():
    """An error of any kind in these packages stops nothing but the search by meaning."""
    try:
        yield
    except Broken:
        raise
    except Exception as error:
        raise Broken(f"{type(error).__name__}: {error}") from error


class Model:
    """Everything comes from this folder. Nothing is loaded from the internet."""

    def __init__(self, folder):
        with only_this_search():
            if not are_packages_right(folder):
                raise Broken("its packages are missing, damaged or made for another Python")
            for name in MODEL_FILES:
                if not is_file_right(folder, name):
                    raise Broken(f"{name} of the model is missing or damaged")
            if os.name == "nt" and not stay_on_fast_cores():
                print("Windows may hold this program on its slow cores, and then a search takes up to 10 seconds.")
            # Unless this stands there before it is loaded, onnxruntime sends events to its maker.
            os.environ["ORT_DISABLE_TELEMETRY"] = "1"
            sys.path.insert(0, str(folder / "packages"))
            import numpy
            import onnxruntime
            from tokenizers import Tokenizer
            onnxruntime.disable_telemetry_events()
            self.numpy = numpy
            self.tokenizer = Tokenizer.from_file(str(folder / "model" / "tokenizer.json"))
            self.session = onnxruntime.InferenceSession(
                str(folder / "model" / "onnx" / "model_quantized.onnx"), providers=["CPUExecutionProvider"])
            known = [byte - 256 if byte > 127 else byte for byte in bytes.fromhex(KNOWN_NUMBERS)]
            numbers = self.embed(KNOWN_SENTENCE)[:len(known)]
            if not likeness(known, numbers) / math.hypot(*known) / math.hypot(*numbers) >= LIKE_THE_KNOWN:
                raise Broken("the model gives another answer to a known sentence")

    def embed(self, text):
        """The meaning of this text, as numbers with the length 1."""
        with only_this_search():
            ids = self.tokenizer.encode(text).ids
            if len(ids) > MOST_TOKENS:
                # The last one is the end of a text, and the model answers there.
                ids = [*ids[:MOST_TOKENS - 1], ids[-1]]
            output, *_ = self.session.run(None, {
                "input_ids": self.numpy.array([ids], dtype="int64"),
                "attention_mask": self.numpy.array([[1] * len(ids)], dtype="int64")})
            numbers = output[0, -1].tolist()
            length = math.hypot(*numbers)
            return array("f", (number / length for number in numbers))


def likeness(one, other):
    return sum(map(operator.mul, one, other))


def stay_on_fast_cores():
    """Windows holds a program without a window on its slow cores as it likes. A question took 6 to 10 seconds there
    instead of 1, and a chat waits 10."""
    class Throttling(ctypes.Structure):
        _fields_ = [("version", ctypes.c_uint32), ("control", ctypes.c_uint32), ("state", ctypes.c_uint32)]

    kernel = ctypes.WinDLL("kernel32")
    kernel.GetCurrentProcess.restype = ctypes.c_void_p
    never = Throttling(version=1, control=1, state=0)
    return kernel.SetProcessInformation(ctypes.c_void_p(kernel.GetCurrentProcess()), 4, ctypes.byref(never), 12)


def find_system():
    """The name of this system and this Python in the table of packages, or None when it has nothing for them."""
    if sys.platform == "darwin":
        is_new = int(platform.mac_ver()[0].split(".")[0]) >= 14
        system = is_new and platform.machine() == "arm64" and "mac-arm"
    elif sys.platform == "linux":
        kind, version = platform.libc_ver()
        is_new = kind == "glibc" and [int(number) for number in version.split(".")] >= [2, 28]
        system = is_new and {"linux-x86_64": "linux-x86", "linux-aarch64": "linux-arm"}.get(sysconfig.get_platform())
    else:
        system = sysconfig.get_platform() == "win-amd64" and "windows"
    name = f"{sys.version_info[0]}.{sys.version_info[1]} {system}"
    return name if name in PACKAGES and not sysconfig.get_config_var("Py_GIL_DISABLED") else None


def checksum(*paths):
    digest = hashlib.sha256()
    for path in paths:
        with open(path, "rb") as file:
            while block := file.read(BLOCK):
                digest.update(block)
    return digest.hexdigest()


def about_packages(folder):
    """A damaged file with machine code can end the whole program, and one of Python only raises an error. So these are
    looked at before every start, and to read all would take too long."""
    machine_code = sorted(path for path in (folder / "packages").rglob("*")
                          if re.search(r"\.(pyd|dll|so|dylib)(\.|$)", path.name))
    return {"system": find_system(), "machine_code": checksum(*machine_code)}


def are_packages_right(folder):
    try:
        return read_json(folder / "packages.json", None) == about_packages(folder)
    except (OSError, ValueError):
        return False


def is_file_right(folder, name):
    path, (size, right) = folder / "model" / name, MODEL_FILES[name]
    return path.is_file() and path.stat().st_size == size and checksum(path) == right


def load(folder):
    """What lies there already and is right is not loaded again, so after a break the same command goes on."""
    system = find_system()
    if system is None:
        raise Refusal(
            f"the packages for the search by meaning do not exist for this Python ({platform.python_version()} on "
            f"{sysconfig.get_platform()}). They need Python 3.11 to 3.14 on 64-bit Windows, on Linux with glibc 2.28 "
            f"or newer, or on a Mac with Apple silicon and macOS 14 or newer. Nothing was loaded, and search goes by "
            f"words")
    has_packages = are_packages_right(folder)
    files = [name for name in MODEL_FILES if not is_file_right(folder, name)]
    if not has_packages and find_spec("pip") is None:
        raise Refusal("this Python has no pip, and only pip can put the packages in place. On Ubuntu and Debian it "
                      "comes with the package python3-pip. Nothing was loaded, and search goes by words")
    if files or not has_packages:
        print(f"This loads the free model Qwen3-Embedding-0.6B, under the licence Apache 2.0, from huggingface.co, and "
              f"the packages {', '.join(sorted(name.split('==')[0] for name in PACKAGES[system]))} from pypi.org. "
              f"Together they are about 1.2 GB, and they go to {folder}\n"
              f"With them the program uses 1.8 GB of memory while it runs.", flush=True)
    folder.mkdir(exist_ok=True)
    if not has_packages:
        load_packages(folder, system)
    for name in files:
        load_file(folder, name)
    print("The model starts once now. That can take a minute.", flush=True)
    try:
        Model(folder)
    except Broken as error:
        # The model itself was just looked at, and of the packages only the machine code.
        (folder / "packages.json").unlink(missing_ok=True)
        raise Refusal(f"the search by meaning does not work here, and search goes by words: {error}\n"
                      f"The same command loads the packages anew") from error


def load_packages(folder, system):
    """pip takes exactly these ready-made files, and it builds nothing. It unpacks them in a folder of ours, because on
    Windows a file that is moved keeps the rights of the place it comes from."""
    place, wanted, temp = folder / "packages", folder / "packages.txt", folder / "temp"
    (folder / "packages.json").unlink(missing_ok=True)
    for left in (place, temp):
        if left.exists():
            shutil.rmtree(left)
    temp.mkdir()
    write_file(wanted, "".join(
        f"{package} --hash=sha256:{right}\n" for package, right in PACKAGES[system].items()).encode())
    done = subprocess.run(
        [sys.executable, "-P", "-m", "pip", "install", "--quiet", "--isolated", "--no-input", "--no-deps",
         "--disable-pip-version-check", "--no-cache-dir", "--only-binary=:all:", "--require-hashes",
         "--index-url", PACKAGES_ADDRESS, "--target", str(place), "--requirement", str(wanted)],
        capture_output=True, encoding="utf-8", errors="replace",
        env={**os.environ, "TEMP": str(temp), "TMP": str(temp), "TMPDIR": str(temp)})
    shutil.rmtree(temp, ignore_errors=True)
    if done.returncode:
        shutil.rmtree(place, ignore_errors=True)
        raise Refusal(f"pip did not load the packages, and nothing of them is used:\n{done.stderr.strip()}\n"
                      f"The same command tries it again")
    write_json(folder / "packages.json", about_packages(folder))


def load_file(folder, name):
    """A file that does not match its checksum never gets its name."""
    size, right = MODEL_FILES[name]
    address, path = f"{MODEL_ADDRESS}/{name}", folder / "model" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    try:
        with urllib.request.urlopen(address, timeout=60, context=certificates()) as source, open(part, "wb") as target:
            there = 0
            while there <= size and (block := source.read(BLOCK)):
                target.write(block)
                if (there + len(block)) // (100 * BLOCK) > there // (100 * BLOCK):
                    print(f"{(there + len(block)) // 10**6} of {size // 10**6} MB", flush=True)
                there += len(block)
        if checksum(part) != right:
            raise Refusal(f"{address} does not match its checksum, so it was thrown away. "
                          f"The same command tries it again")
        when_free(lambda: os.replace(part, path))
    except (OSError, http.client.HTTPException) as error:
        raise Refusal(f"{address} could not be loaded: {error}. The same command goes on") from error
    finally:
        part.unlink(missing_ok=True)


def certificates():
    """Those of the system and those that pip brings, because on a new Mac the Python of python.org finds none."""
    context = ssl.create_default_context()
    with contextlib.suppress(ImportError):
        from pip._vendor import certifi
        context.load_verify_locations(certifi.where())
    return context
