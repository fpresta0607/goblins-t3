"""The step `meaning`: what it loads and from where, and that nothing but the search by meaning ever depends on it."""

import contextlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.util import find_spec
from pathlib import Path
from unittest import mock

import shared_model
import shared_packages
from shared_world import PYTHON, RUN, World

import model
import packages
from files import Refusal
from search import MEANING_LIMIT
from store import Store

FACTS = ("The crane on the north pier lifts two tons.", "The ferry leaves every day at seven.",
         "Fresh paint needs a day to dry.")
QUESTION = "departure of the boat"
BY_WORDS = "does not work, and search goes by words"
needs_packages = unittest.skipUnless(sys.version_info >= (3, 11) and find_spec("pip"),
                                     "the step needs Python 3.11 or newer, with pip")


class MeaningCase(unittest.TestCase):
    """A home whose step `meaning` loads the stand-in from a folder instead of from the internet."""

    is_linked = False

    def setUp(self):
        self.world = World(is_linked=self.is_linked)
        self.addCleanup(self.world.close)
        self.owner, self.key = self.world.add_project("harbor")
        self.sources = self.world.folder / "sources"
        self.world.constants |= shared_packages.lay(self.sources)
        self.loaded = self.world.folder / "loaded.txt"
        self.world.more_variables["LOADED"] = str(self.loaded)
        self.place = self.world.root / "meaning"

    def meaning(self, *arguments, is_checked=True):
        return self.world.step("meaning", *arguments, is_checked=is_checked)

    def refused(self, *arguments):
        result = self.meaning(*arguments, is_checked=False)
        self.assertNotEqual(0, result.returncode, result.stdout)
        self.assertNotIn("Traceback", result.stderr)
        return result.stderr

    def output(self):
        return (self.world.folder / "output.log").read_text(encoding="utf-8")

    def write_facts(self):
        self.world.start()
        chat = self.world.chat(self.key)
        chat.read()
        for text in FACTS:
            self.assertEqual("saved", chat.ask("add_fact", text=text)["state"])
        return chat

    def ways(self, question):
        answer = self.world.chat(self.key, "looks").search(question)
        self.assertEqual("read", answer["state"])
        return [(hit["text"], hit["found"]) for hit in answer["hits"]], answer.get("note")

    def wait_until_all_is_read_in(self):
        return self.world.wait_for(lambda: self.ways("ferry")[1] is None)

    def assert_words_go_on(self, note=None):
        hits, said = self.ways("ferry")
        self.assertEqual([(FACTS[1], "by words")], hits)
        self.assertEqual([], self.ways(QUESTION)[0])
        if note is None:
            self.assertIsNone(said)
        else:
            self.assertIn(note, said)


@needs_packages
class StepTest(MeaningCase):
    def test_after_the_step_facts_from_before_are_found_by_meaning_too(self):
        self.write_facts()
        self.assert_words_go_on()
        shown = self.meaning(is_checked=False).stdout
        self.world.kill()
        self.meaning()
        for text in ("Qwen3-Embedding-0.6B", "Apache 2.0", "huggingface.co", "numpy, onnxruntime, tokenizers", "pypi.org",
                     "1.2 GB", "1.8 GB of memory", str(self.place), "can take a minute"):
            self.assertIn(text, shown)
        self.world.start()
        self.assertIn("can take a minute", self.output())
        self.wait_until_all_is_read_in()
        self.assertEqual([(FACTS[1], "by meaning")], self.ways(QUESTION)[0][:1])
        self.assertNotIn(BY_WORDS, self.output())

    def test_nothing_is_sent_to_the_maker_of_a_package(self):
        self.meaning()
        self.world.start(ORT_DISABLE_TELEMETRY="0")
        self.assertEqual(["loaded with 1", "switched off"] * 2, self.loaded.read_text(encoding="utf-8").splitlines())

    def test_without_the_step_nothing_of_it_is_loaded_and_with_it_only_run_loads_the_model(self):
        self.meaning()
        self.loaded.unlink()
        for step in (("on",), ("backup",), ("off",), ("on",)):
            self.world.step(*step)
        self.assertFalse(self.loaded.exists())
        settings = self.world.settings()
        self.assertTrue(settings.pop("meaning"))
        self.world.write_settings(settings)
        self.write_facts()
        self.assert_words_go_on()
        self.assertFalse(self.loaded.exists())
        self.assertNotIn("model", self.output())

    def test_what_is_there_and_right_is_not_loaded_again(self):
        self.meaning()
        self.world.constants |= {"model.PACKAGES_ADDRESS": "file:///nothing", "model.MODEL_ADDRESS": "file:///nothing"}
        self.assertNotIn("pypi.org", self.meaning().stdout)
        self.assertTrue(self.world.settings()["meaning"])

    def test_a_file_of_the_model_with_a_wrong_checksum_is_named_and_thrown_away(self):
        source = self.sources / "model" / "onnx" / "model_quantized.onnx"
        right = source.read_bytes()
        for wrong in (b"THE MODEL", right + b"!", right[:-1], b""):
            with self.subTest(wrong):
                source.write_bytes(wrong)
                self.assertRegex(self.refused(), "onnx/model_quantized.onnx does not match its checksum")
                self.assertEqual([], list((self.place / "model" / "onnx").iterdir()))
                self.assertNotIn("meaning", self.world.settings())
        source.unlink()
        self.assertIn("could not be loaded", self.refused())
        self.write_facts()
        self.assert_words_go_on()
        self.assertFalse(self.loaded.exists())
        self.world.kill()
        source.write_bytes(right)
        shutil.rmtree(self.sources / "index")
        self.meaning()
        self.assertTrue(self.world.settings()["meaning"])

    def test_a_package_with_a_wrong_checksum_is_named_and_not_used(self):
        wheel = next((self.sources / "index" / "onnxruntime").glob("*.whl"))
        wheel.write_bytes(wheel.read_bytes() + b"!")
        refused = self.refused()
        self.assertIn("onnxruntime", refused)
        self.assertRegex(refused, "(?i)hashes")
        self.assertFalse((self.place / "packages").exists())
        self.assertNotIn("meaning", self.world.settings())
        self.assertFalse(self.loaded.exists())

    def test_a_model_that_gives_other_answers_is_not_switched_on(self):
        right = self.world.constants["model.KNOWN_NUMBERS"]
        self.world.constants["model.KNOWN_NUMBERS"] = right[2:] + right[:2]
        self.assertIn("another answer to a known sentence", self.refused())
        self.assertNotIn("meaning", self.world.settings())

    def test_when_it_is_missing_or_damaged_everything_else_runs_and_the_step_repairs_it(self):
        def damage(name, content):
            return lambda: (self.place / name).write_bytes(content)

        self.write_facts()
        self.world.kill()
        self.meaning()
        code = "packages/onnxruntime/_core.so"
        for what, (break_it, reason) in {
                "nothing there": (lambda: shutil.rmtree(self.place), "its packages are missing"),
                "no packages": (lambda: shutil.rmtree(self.place / "packages"), "its packages are missing"),
                "another machine code": (damage(code, b"other code"), "its packages are missing, damaged"),
                "a list of packages that nobody can read": (damage("packages.json", b"{"), "its packages are missing, damaged"),
                "a package that does not load": (damage("packages/onnxruntime/__init__.py", b"("), "SyntaxError"),
                "a package without its function": (damage("packages/tokenizers/__init__.py", b""), "ImportError"),
                "no model": ((self.place / "model/onnx/model_quantized.onnx").unlink, "model_quantized.onnx"),
                "another model": (damage("model/onnx/model_quantized.onnx", b"the mode1"), "model_quantized.onnx"),
                "another Python": (lambda: self.world.constants.update({"model.find_system": "there"}), "another Python"),
        }.items():
            with self.subTest(what):
                break_it()
                self.world.start()
                self.world.wait_for(lambda: BY_WORDS in self.output())
                self.assert_words_go_on("does not work right now")
                chat = self.world.chat(self.key, f"works-{len(what)}")
                self.assertEqual("saved", chat.ask("add_task", title=what, none_of_these=chat.read()["number"])["state"])
                self.world.kill()
                said = self.output()[self.world.before_start:]
                self.assertIn(reason, said)
                self.assertRegex(said, r"this repairs it:\n.* meaning\n")
                if what == "another Python":
                    here, = self.world.constants["model.PACKAGES"].values()
                    self.world.constants["model.PACKAGES"] = {"there": here}
                if reason in ("SyntaxError", "ImportError"):
                    self.assertIn("The same command loads the packages anew", self.refused())
                self.meaning()
        self.world.start()
        self.wait_until_all_is_read_in()
        self.assertEqual([(FACTS[1], "by meaning")], self.ways(QUESTION)[0][:1])

    def test_a_model_that_fails_while_the_program_runs_is_reported_and_words_go_on(self):
        self.meaning()
        chat = self.write_facts()
        self.wait_until_all_is_read_in()
        self.assertEqual("saved", chat.ask("add_fact", text=f"A {shared_model.BREAKS} on the pier.")["state"])
        self.world.wait_for(lambda: BY_WORDS in self.output())
        self.assertIn("the stand-in is broken", self.output())
        self.assert_words_go_on("does not work right now")

    @unittest.skipUnless(os.name == "nt", "only Windows does that")
    def test_it_says_so_when_windows_may_hold_it_on_its_slow_cores(self):
        self.assertNotIn("slow cores", self.meaning().stdout)
        self.world.constants["model.stay_on_fast_cores"] = 0
        self.world.start()
        self.assertIn("slow cores", self.output())

    def test_off_and_a_move_leave_the_model_and_only_meaning_off_removes_it(self):
        self.meaning()
        self.assertIn("can take a minute", self.world.step("on").stdout)
        self.assertRegex(self.world.step("off").stdout, r"0\.0 GB of it are the model.*meaning")
        self.assertIn("can take a minute", self.world.step("on").stdout)
        backup = self.world.backup()
        self.assertIn("can take a minute", self.world.step("restore", backup).stdout)
        new = World(user="new")
        self.addCleanup(new.close)
        self.assertNotIn("minute", new.step("restore", backup).stdout)
        self.assertNotIn("meaning", new.settings())
        for _ in range(2):
            shown = self.meaning("--off").stdout
            self.assertIn("by words only", shown)
            self.assertNotIn("minute", shown)
            self.assertFalse(self.place.exists())
            self.assertNotIn("meaning", self.world.settings())
        self.assertNotIn("GB", self.world.step("off").stdout)

    def test_a_kill_at_any_point_is_finished_by_the_same_command_and_words_work_meanwhile(self):
        self.write_facts()
        self.world.kill()
        for arguments, is_on in (((), True), (("--off",), False)):
            step = 0
            while not self.world.step_killed_at(step := step + 1, "meaning", *arguments):
                self.world.start()
                if "meaning" in self.world.settings():
                    self.wait_until_all_is_read_in()
                else:
                    self.assert_words_go_on()
                self.world.kill()
            self.assertGreater(step, 5 if is_on else 2)
            self.assertEqual(is_on, "meaning" in self.world.settings())
            self.assertEqual(is_on, self.place.exists())


@needs_packages
class WhileItLoadsTest(MeaningCase):
    @contextlib.contextmanager
    def loading(self):
        """`meaning` is at work and waits for the model, which comes only when this ends. Then the step ends too."""
        asked, may_come, files = threading.Event(), threading.Event(), self.sources / "model"

        class Source(BaseHTTPRequestHandler):
            def do_GET(self):
                asked.set()
                may_come.wait()
                self.send_response(200)
                self.end_headers()
                self.wfile.write((files / self.path[1:]).read_bytes())

            def log_message(self, *_):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Source)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.addCleanup(may_come.set)
        address = f"http://127.0.0.1:{server.server_port}"
        with mock.patch.dict(self.world.constants, {"model.MODEL_ADDRESS": address}):
            step = subprocess.Popen([PYTHON, str(RUN), str(self.world.program), "meaning"], stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, encoding="utf-8", env=self.world.variables())
        self.addCleanup(step.communicate)
        self.addCleanup(step.kill)
        self.world.wait_for(lambda: asked.is_set() or step.poll() is not None)
        self.assertTrue(asked.is_set(), step.poll() is not None and step.communicate()[1])
        yield step
        self.assertIsNone(step.poll())
        may_come.set()
        step.out, step.errors = step.communicate(timeout=60)
        self.assertNotIn("Traceback", step.errors)

    def test_the_program_goes_on_and_only_the_switch_needs_it_stopped(self):
        chat = self.write_facts()
        with self.loading() as step:
            self.assert_words_go_on()
            self.assertEqual("saved", chat.ask("add_fact", text="The gate is green.")["state"])
        self.assertEqual(1, step.returncode)
        self.assertIn("Everything is loaded and works", step.out)
        self.assertIn("the program is running", step.errors)
        self.assertNotIn("meaning", self.world.settings())
        self.assert_words_go_on()
        self.world.kill()
        self.world.constants |= {"model.PACKAGES_ADDRESS": "file:///nothing", "model.MODEL_ADDRESS": "file:///nothing"}
        self.meaning()
        self.world.start()
        self.wait_until_all_is_read_in()
        self.assertEqual([(FACTS[1], "by meaning")], self.ways(QUESTION)[0][:1])

    def test_what_other_steps_change_meanwhile_stays_and_a_second_one_is_refused(self):
        with self.loading() as step:
            for arguments in ((), ("--off",)):
                self.assertEqual("another `meaning` is at work, so this one has changed nothing\n", self.refused(*arguments))
            self.write_facts()
            self.world.kill()
            self.world.new_key(self.owner)
            before = self.world.settings()
        self.assertEqual((0, ""), (step.returncode, step.errors))
        self.assertEqual({**before, "meaning": True}, self.world.settings())

    def test_when_shared_work_was_switched_off_meanwhile_it_stays_off(self):
        with self.loading() as step:
            self.world.step("off")
        self.assertIn("switched off on this PC", step.errors)
        self.world.step("on")
        self.assertNotIn("meaning", self.world.settings())

    def test_a_repair_loads_only_while_the_program_is_stopped(self):
        self.meaning()
        (self.place / "model/onnx/model_quantized.onnx").unlink()
        with self.loading() as step:
            result = self.world.step("on", is_checked=False)
            self.assertIn("the program is running, or another step is", result.stderr)
        self.assertEqual((0, ""), (step.returncode, step.errors))
        self.world.start()
        self.assertIn("the program is running", self.refused())


@needs_packages
class FactsFromBeforeTest(MeaningCase):
    is_linked = True

    def test_facts_from_before_hold_up_nobody(self):
        """The model needs a second for each, and there are 500."""
        far = self.world.new_key(self.owner)
        with Store(self.world.data / "main.db") as store:
            for number in range(500):
                store.handle(self.key["key"], "folder", f"{number:032x}", json.dumps({
                    "form": 1, "request": f"{number:032x}", "chat": "before", "op": "add_fact", "rules": [],
                    "text": f"Ferry {number} leaves"}).encode())
        self.meaning()
        self.world.start(MODEL_SECONDS="1")
        for key in (self.key, far):
            chat = self.world.chat(key, "waits")
            number = chat.read()["number"]
            for work in (chat.read, lambda: chat.search("ferry"),
                         lambda: chat.ask("add_task", title="A new roof", none_of_these=number)) * 3:
                started = time.monotonic()
                self.assertIn(work()["state"], ("read", "saved"))
                self.assertLess(time.monotonic() - started, 5)
        self.assertRegex(chat.search("ferry")["note"], "has not read yet: 4[0-9][0-9]")


class SystemTest(unittest.TestCase):
    """Before anything is loaded: is there something for this system and this Python?"""

    def find(self, platform, build="", mac="", machine="", libc=("", ""), version=(3, 12), is_free_threaded=0):
        with mock.patch.object(sys, "platform", platform), mock.patch.object(sys, "version_info", version), \
                mock.patch("sysconfig.get_platform", return_value=build), \
                mock.patch("sysconfig.get_config_var", return_value=is_free_threaded), \
                mock.patch("platform.mac_ver", return_value=(mac, "", "")), \
                mock.patch("platform.machine", return_value=machine), \
                mock.patch("platform.libc_ver", return_value=libc):
            return model.find_system()

    def test_each_system_with_packages_is_known_and_every_other_is_not(self):
        glibc = {"libc": ("glibc", "2.39")}
        for right, given in {
                "3.12 windows": {"platform": "win32", "build": "win-amd64"},
                "3.14 linux-x86": {"platform": "linux", "build": "linux-x86_64", "version": (3, 14), **glibc},
                "3.11 linux-arm": {"platform": "linux", "build": "linux-aarch64", "version": (3, 11), "libc": ("glibc", "2.28")},
                "3.13 mac-arm": {"platform": "darwin", "mac": "14.0", "machine": "arm64", "version": (3, 13)},
        }.items():
            with self.subTest(right):
                self.assertEqual(right, self.find(**given))
        for what, given in {
                "Windows on ARM": {"platform": "win32", "build": "win-arm64"},
                "Windows with 32 bit": {"platform": "win32", "build": "win32"},
                "an old Python": {"platform": "win32", "build": "win-amd64", "version": (3, 10)},
                "a newer Python": {"platform": "win32", "build": "win-amd64", "version": (3, 15)},
                "a Python without its lock": {"platform": "win32", "build": "win-amd64", "is_free_threaded": 1},
                "a Mac with Intel": {"platform": "darwin", "mac": "15.1", "machine": "x86_64"},
                "an older macOS": {"platform": "darwin", "mac": "13.6.1", "machine": "arm64"},
                "an older Linux": {"platform": "linux", "build": "linux-x86_64", "libc": ("glibc", "2.27")},
                "a Linux without glibc": {"platform": "linux", "build": "linux-x86_64"},
        }.items():
            with self.subTest(what):
                self.assertIsNone(self.find(**given))

    def test_the_table_has_the_three_packages_for_each_of_the_16_systems(self):
        self.assertEqual({f"3.{minor} {system}" for minor in (11, 12, 13, 14)
                          for system in ("windows", "linux-x86", "linux-arm", "mac-arm")}, set(packages.PACKAGES))
        for system, wanted in packages.PACKAGES.items():
            with self.subTest(system):
                self.assertEqual(["numpy", "onnxruntime", "tokenizers"], [name.split("==")[0] for name in wanted])
                for right in wanted.values():
                    self.assertRegex(right, "^[0-9a-f]{64}$")

    def test_without_packages_for_this_system_or_without_pip_nothing_is_loaded(self):
        for broken, reason in ({"find_system": lambda: None}, "do not exist for this Python"), (
                {"find_system": lambda: "3.12 windows", "find_spec": lambda name: None}, "no pip"):
            with self.subTest(reason), mock.patch.multiple(model, **broken), \
                    mock.patch("urllib.request.urlopen") as load, mock.patch("subprocess.run") as pip:
                with self.assertRaisesRegex(Refusal, reason):
                    model.load(Path("nowhere") / "meaning")
                load.assert_not_called()
                pip.assert_not_called()

    def test_pip_works_in_a_folder_of_ours_that_is_gone_afterwards(self):
        """On Windows a file that is moved keeps the rights of the place it comes from, and with Python 3.11 others
        could change the packages when they could change the temp folder."""
        given = tempfile.TemporaryDirectory()
        self.addCleanup(given.cleanup)
        folder = Path(given.name)
        for exit_code in (0, 1):
            with self.subTest(exit_code), mock.patch("model.PACKAGES", {"here": {"numpy==1.0": "0" * 64}}), \
                    mock.patch("model.find_system", return_value="here"), mock.patch("subprocess.run") as pip:
                def run(command, env, **_):
                    place, = {env[name] for name in ("TEMP", "TMP", "TMPDIR")}
                    self.assertEqual((folder, []), (Path(place).parent, os.listdir(place)))
                    self.assertEqual(os.environ["PATH"], env["PATH"])
                    (Path(place) / "unpacked").mkdir()
                    (folder / "packages").mkdir()
                    self.left = Path(place)
                    return mock.Mock(returncode=exit_code, stderr="no way")

                pip.side_effect = run
                if exit_code:
                    # A step that was killed has left something there.
                    self.left.mkdir()
                    (self.left / "from before").touch()
                    self.assertRaisesRegex(Refusal, "no way", model.load_packages, folder, "here")
                else:
                    model.load_packages(folder, "here")
                self.assertFalse(self.left.exists())

    def test_the_certificates_of_pip_count_too(self):
        """The Python of python.org finds none on a Mac until somebody runs a program that comes with it."""
        certifi = mock.Mock(where=lambda: "certificates of pip")
        with mock.patch("ssl.create_default_context") as make, mock.patch.dict(
                sys.modules, {"pip": mock.Mock(), "pip._vendor": mock.Mock(certifi=certifi)}):
            model.certificates().load_verify_locations.assert_called_once_with("certificates of pip")
        self.assertEqual(1, make.call_count)

    def test_a_text_of_very_many_tokens_is_cut_and_keeps_its_end(self):
        one = object.__new__(model.Model)
        one.tokenizer, one.numpy, one.session = mock.Mock(), mock.Mock(array=lambda values, dtype: values), mock.Mock()
        one.session.run.return_value = [mock.MagicMock(**{"__getitem__.return_value.tolist.return_value": [3.0, 4.0]})]
        for given, right in ((range(512), [*range(512)]), (range(3500), [*range(511), 3499])):
            one.tokenizer.encode.return_value.ids = list(given)
            self.assertEqual([0.6, 0.8], [round(number, 6) for number in one.embed("text")])
            fields = one.session.run.call_args.args[1]
            self.assertEqual(([right], [[1] * 512]), (fields["input_ids"], fields["attention_mask"]))

    def test_the_limit_is_the_measured_one(self):
        self.assertEqual(0.4494253396987915, MEANING_LIMIT)


@unittest.skipUnless("SHARED_REAL_MODEL" in os.environ, "loads 1.2 GB. SHARED_REAL_MODEL says from where, or is empty")
class RealModelTest(MeaningCase):
    """The whole step with the real packages and the real model."""

    def setUp(self):
        super().setUp()
        for name in [name for name in self.world.constants if name.startswith("model.")]:
            del self.world.constants[name]
        if address := os.environ["SHARED_REAL_MODEL"]:
            self.world.constants["model.MODEL_ADDRESS"] = address

    def test_other_words_are_found_with_the_real_model(self):
        self.write_facts()
        self.world.kill()
        print(self.world.step("meaning", timeout=3600).stdout)
        self.world.start()
        self.wait_until_all_is_read_in()
        hits, _ = self.ways("What time does the boat depart?")
        self.assertEqual((FACTS[1], "by meaning"), hits[0])


if __name__ == "__main__":
    unittest.main()
