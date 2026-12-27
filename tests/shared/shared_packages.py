"""Lays the stand-in packages and the files of the stand-in model where the step `meaning` can load them."""

import hashlib
import zipfile
from pathlib import Path

import shared_model

KNOWN = "The ferry leaves the harbor every day at seven."
SOURCE = Path(shared_model.__file__).read_text(encoding="utf-8")
PACKAGES = {
    "numpy": {"numpy/__init__.py": """
def array(values, dtype):
    assert dtype == "int64"
    return values
"""},
    "onnxruntime": {"onnxruntime/_core.so": "machine code", "onnxruntime/__init__.py": SOURCE + """
# Like the real one it looks at this once, when it is loaded.
with open(os.environ["LOADED"], "a", encoding="utf-8") as file:
    file.write(f"loaded with {os.environ.get('ORT_DISABLE_TELEMETRY')}\\n")


def disable_telemetry_events():
    with open(os.environ["LOADED"], "a", encoding="utf-8") as file:
        file.write("switched off\\n")


class Output(list):
    def __getitem__(self, place):
        assert place == (0, -1)
        return self

    def tolist(self):
        return list(self)


class InferenceSession:
    def __init__(self, path, providers):
        assert providers == ["CPUExecutionProvider"]
        with open(path, "rb") as file:
            assert file.read() == b"the model"

    def run(self, names, fields):
        (ids,), (mask,) = fields["input_ids"], fields["attention_mask"]
        assert names is None and mask == [1] * len(ids)
        return [Output(numbers(ids))]
"""},
    "tokenizers": {"tokenizers/__init__.py": SOURCE + """

class Encoded:
    def __init__(self, text):
        self.ids = ids(text)


class Tokenizer:
    @classmethod
    def from_file(cls, path):
        with open(path, "rb") as file:
            assert file.read() == b"the words"
        return cls()

    def encode(self, text):
        return Encoded(text)
"""}}
MODEL_FILES = {"tokenizer.json": b"the words", "onnx/model_quantized.onnx": b"the model"}


def lay(folder):
    """Both lie there as on the internet. Gives back what replaces the constants of the program."""
    wanted = {}
    for name, files in PACKAGES.items():
        place = folder / "index" / name
        place.mkdir(parents=True)
        wheel = place / f"{name}-1.0-py3-none-any.whl"
        about = f"{name}-1.0.dist-info"
        with zipfile.ZipFile(wheel, "w") as packed:
            for file, content in {
                    **files, f"{about}/METADATA": f"Metadata-Version: 2.1\nName: {name}\nVersion: 1.0\n",
                    f"{about}/WHEEL": "Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n"}.items():
                packed.writestr(zipfile.ZipInfo(file), content)
            packed.writestr(f"{about}/RECORD", "".join(f"{one},,\n" for one in [*packed.namelist(), f"{about}/RECORD"]))
        (place / "index.html").write_text(f'<a href="{wheel.name}">{wheel.name}</a>', encoding="utf-8")
        wanted[f"{name}==1.0"] = hashlib.sha256(wheel.read_bytes()).hexdigest()
    for name, content in MODEL_FILES.items():
        file = folder / "model" / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(content)
    known = shared_model.numbers(shared_model.ids(KNOWN))
    return {
        "model.find_system": "here", "model.PACKAGES": {"here": wanted},
        "model.PACKAGES_ADDRESS": (folder / "index").as_uri(), "model.MODEL_ADDRESS": (folder / "model").as_uri(),
        "model.MODEL_FILES": {name: [len(content), hashlib.sha256(content).hexdigest()]
                              for name, content in MODEL_FILES.items()},
        "model.KNOWN_NUMBERS": bytes(round(100 * one) for one in known).hex()}
