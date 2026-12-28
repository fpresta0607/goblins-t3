"""The chapter "Shared work" of the guide: each of its commands is given as it stands there, one after the other."""

import json
import re
import shlex
import shutil
import subprocess
import sys
import unittest
from importlib.util import find_spec

import shared_packages
from shared_launchd import Mac
from shared_world import PYTHON, RUN, SHARED, World

import start
import store

GUIDE = (SHARED.parents[1] / "GUIDE.md").read_text(encoding="utf-8")
CHAPTER = re.search(r"(?ms)^## Shared work\n(.*?)^## ", GUIDE)[1]
# The commands in blocks of their own, and those within a sentence.
COMMANDS = [next(filter(None, found.groups())).strip() for found in re.finditer(
    r"(?ms)^ *```sh\n(.*?)\n *```$|`((?:<shared>|link|meaning) [^`\n]+)`", CHAPTER)]
LINK = "<shared> link --machine laptop --ssh laptop --project my-shop"


class GuideTest(unittest.TestCase):
    def setUp(self):
        self.world = self.home()
        self.old = self.world

    def home(self, **options):
        """The home folder of one PC, with the installed Goblins in it."""
        world = World(is_linked=True, **options)
        self.addCleanup(world.close)
        self.goblins = world.user / ".agents" / "skills" / "goblins"
        shutil.copytree(SHARED, self.goblins / "shared", ignore=shutil.ignore_patterns("__pycache__"))
        return world

    def run_words(self, words, chat, constants, folder=None, **variables):
        if chat:
            variables["T3CODE_THREAD_ID"] = chat
        return subprocess.run([PYTHON, *words], capture_output=True, encoding="utf-8", timeout=60,
                              cwd=folder or self.goblins,
                              env=self.world.variables(**variables, CONSTANTS=json.dumps(constants)))

    def give(self, command, is_right=True, chat=None, wait=15, **filled):
        """One command as in the guide. `<shared>` stands for the first part of each printed command."""
        words = shlex.split(re.sub(r"<[^>]+>", lambda sign: sign[0].replace(" ", "_"), command))
        if words[:2] == ["python", "-B"]:
            words = ["-B", str(RUN), *words[2:]]
        else:
            words = [str(RUN), str(self.world.root / "shared.pyz"), *words[words[0] == "<shared>":]]
        done = self.run_words([str(filled[word[1:-1]]) if word[0] == "<" else word for word in words], chat,
                              {**self.world.constants, "chat.WAIT_SECONDS": wait})
        self.assertNotIn("Traceback", done.stderr)
        self.assertEqual(is_right, done.returncode == 0, done.stdout + done.stderr)
        return done.stdout + done.stderr

    def next(self, command, **options):
        """The next one of the chapter, so none is left out and none stands in another place."""
        self.assertEqual(command, self.left.pop(0))
        return self.give(command, **options)

    def chat(self, name, words, **options):
        return json.loads(self.give(f"<shared> {words} --project my-shop", chat=name, **options).splitlines()[-1])

    def there(self, name, words, wait=15):
        """A chat on the second machine, with the command that `link` has printed for it."""
        program, = (word for word in shlex.split(self.page_there) if word.endswith("shared.pyz"))
        home = str(self.world.far_user)
        done = self.run_words([str(RUN), program, *shlex.split(words), "--project", "my-shop"], name,
                              {"chat.WAIT_SECONDS": wait}, HOME=home, USERPROFILE=home)
        return done.stdout if words == "page" else json.loads(done.stdout.splitlines()[-1])

    def start(self):
        self.world.program = self.world.root / "shared.pyz"
        self.world.start()

    def link(self):
        shown = self.give(LINK)
        self.page_there, = (line for line in shown.splitlines() if line.endswith(" page --project my-shop"))

    def heading(self, text):
        self.assertIn(f"\n### {text}\n", CHAPTER)

    def test_each_command_for_one_pc_in_its_order(self):
        self.left = COMMANDS[:COMMANDS.index(LINK)]
        self.start_in_a_terminal()
        self.what_your_chats_can_do()
        self.what_the_search_finds()
        self.keep_it_in_order()
        self.assertEqual([], self.left)

    def test_each_command_from_the_second_machine_on_in_its_order(self):
        self.left = COMMANDS[COMMANDS.index(LINK):]
        self.give("python -B shared on --project my-shop --person Ada --machine desk")
        self.start()
        self.chat("one", "read")
        self.add_a_second_machine()
        self.update()
        self.backups()
        self.move_to_a_new_pc()
        self.switch_it_off()
        self.when_something_does_not_work()
        self.assertEqual([], self.left)

    def start_in_a_terminal(self):
        for heading in ("Switch it on", "What a new chat sees", "Start it in a terminal"):
            self.heading(heading)
        # As few chats as this busy computer can bear, and here the time does not count.
        self.world.constants |= {"first_run.CHATS": 3, "first_run.SLOWEST_SECONDS": 100}
        self.assertIn("All of it works, so real notes can go in.", self.next("python -B shared check --first-run"))
        shown = self.next("python -B shared on --project my-shop --person Ada --machine desk")
        program = (self.world.root / "shared.pyz").as_posix()
        self.assertTrue(any(line.endswith(" run") and program in line for line in shown.splitlines()), shown)
        self.assertTrue(any(line.endswith(" page --project my-shop") and program in line for line in shown.splitlines()), shown)
        self.lay_folders()
        self.next("python -B shared on --project my-shop --folder ~/my-shop --claude ~/.claude --codex ~/.codex")
        self.a_mac_starts_it_by_itself()
        self.start()
        self.a_new_chat_sees_it()
        self.assertIn("# Working on a shared project", self.give("<shared> page --project my-shop", chat="one"))
        self.chat("one", "read")
        self.world.kill()
        self.assertEqual("unknown", self.chat("one", "read", is_right=False, wait=1)["state"])
        self.assertEqual("unknown", self.chat("one", 'add-fact "The gate is green"', is_right=False, wait=1)["state"])
        self.start()
        self.world.wait_for(lambda: "The gate is green" in self.give("<shared> read --all --project my-shop"))

    def lay_folders(self):
        for name in ("my-shop", ".claude", ".codex"):
            (self.world.user / name).mkdir()

    def a_new_chat_sees_it(self):
        """The text in the guide is what the program writes for these numbers, and the entry of Claude shows it."""
        titles = ["Find out what the rear bumper costs", "Write the text for the spring sale"]
        *shown, _ = start.text_for("my-shop", 3, 41, 2, titles, "<the command>").splitlines()
        sample = re.search(r"a Claude chat in one of these projects gets a text like this:\n\n```text\n(.*?)\n```", CHAPTER, re.DOTALL)[1]
        self.assertEqual("\n".join(shown).replace(start.AS_OF, "2026-12-27 10:42 -0600"), sample)
        most, longest = re.search(r"At most (\w+) titles show, and the whole text never has more than (\d+) characters", CHAPTER).groups()
        self.assertEqual(("five", start.MOST_TITLES, start.MOST_CHARACTERS), (most, 5, int(longest)))
        entry = json.loads((self.world.user / ".claude" / "settings.json").read_text(encoding="utf-8"))
        hook, = entry["hooks"]["SessionStart"][0]["hooks"]
        (self.world.user / "my-shop" / "parts" / ".git").mkdir(parents=True)
        for folder, begin in (("my-shop", sample.splitlines()[0]), (".", ""), ("my-shop/parts", "")):
            shown = self.run_words([str(RUN), *hook["args"][1:]], None, {}, self.world.user / folder).stdout
            self.assertEqual(begin, shown.partition("\n")[0])
        self.assertIn(hook["args"][1], (self.world.user / ".codex" / "AGENTS.md").read_text(encoding="utf-8"))

    def a_mac_starts_it_by_itself(self):
        """In a home of its own, and with a stand-in for what the Mac does."""
        before, self.world = (self.world, self.goblins), self.home()
        self.lay_folders()
        mac = Mac(self.world)
        self.addCleanup(mac.close)
        self.give("python -B shared on --project my-shop --person Ada --machine desk")
        self.give("python -B shared on --project my-shop --folder ~/my-shop --claude ~/.claude --codex ~/.codex")
        shown = self.next("python -B shared on --at-sign-in")
        self.assertIn("The program runs, and this Mac starts it at each sign-in.", shown)
        self.assertTrue(self.world.answers())
        self.give("<shared> off")
        self.assert_all_is_taken_out(mac)
        self.assertIn("Saved: ", self.give("python -B shared backup"))
        self.give("python -B shared on --project my-shop --folder ~/my-shop --claude ~/.claude --codex ~/.codex --at-sign-in")
        # Whoever deletes the folder ends the program first, or some of it is made anew.
        self.world.wait_for(mac.program)
        self.give("<shared> backup")
        mac.give("bootout", "gui/501/goblins-shared")
        self.world.wait_for(lambda: not mac.program())
        shutil.rmtree(self.world.root)
        self.give("python -B shared off")
        self.assert_all_is_taken_out(mac)
        self.world, self.goblins = before

    def assert_all_is_taken_out(self, mac):
        self.assertEqual((False, False, None), (mac.is_loaded(), mac.start_file.exists(), mac.program()))
        self.assertEqual([], [*(self.world.user / ".claude").iterdir(), *(self.world.user / ".codex").iterdir()])

    def what_your_chats_can_do(self):
        self.heading("What your chats can do")
        steps = re.search(r"Each chat uses one command: (.*?)\. With `page`", CHAPTER)[1]
        self.assertEqual(["read", "search", "add-fact", "change-fact", "retire-fact", "add-task", "drop-task", "claim",
                          "release", "finish"], re.findall(r"`(.+?)`", steps))
        self.fact = self.chat("one", 'add-fact "One bumper costs 44 crowns"')
        self.chat("one", f"""change-fact {self.fact['version']} "One bumper costs 45 crowns" """)
        self.assertEqual(1, len(self.chat("two", "search bumper")["hits"]))
        self.assertIn("One bumper costs 45 crowns", self.next("<shared> read --all --project my-shop"))
        self.next('<shared> rule --project my-shop "Every result names the ID and the version of each fact it uses."')
        self.assertIn("`read --all` shows each rule with its version", CHAPTER)
        rule, = (field for name, field in self.chat("one", "read --all")["fields"].items() if name.startswith("rule:"))
        self.next('<shared> rule --project my-shop --change <version> "<the whole new text>"',
                  version=rule["version"], the_whole_new_text="Every result names each fact it uses.")
        read = self.chat("one", "read")
        self.assertEqual(["Every result names each fact it uses."], [rule["text"] for rule in read["rule_texts"]])
        task = self.chat("one", 'add-task "Order the bumpers"')["task"]
        claim = self.chat("one", f"claim {task}")["claim"]
        self.assertEqual("refused", self.chat("two", f"claim {task}", is_right=False)["state"])
        self.chat("one", f'release {claim} --handoff "Dana knows the price"')
        self.chat("two", "read")
        claim = self.chat("two", f"claim {task}")["claim"]
        self.chat("two", f'finish {claim} --rules {read["rules"]} --result "Ordered"')

    def what_the_search_finds(self):
        self.heading("What the search finds")
        self.chat("one", 'add-fact "The ferry leaves every day at seven."')
        self.assertEqual([], self.chat("one", 'search "price of a fender"')["hits"])
        self.assertEqual([], self.chat("one", 'search "departure of the boat"')["hits"])
        self.assertEqual("Ordered", self.chat("one", "search bumpers")["finished_tasks"][0]["result"])
        for number in range(6):
            self.chat("one", f'add-fact "The pier has lamp {number}"')
        found = self.chat("one", "search pier")
        self.assertEqual(6, len(found["hits"]) + found["more_facts"])
        if sys.version_info < (3, 11) or not find_spec("pip"):
            del self.left[:2]
            with self.subTest("the search by meaning"):
                self.skipTest("the step needs Python 3.11 or newer, with pip")
            return
        # The step loads a small stand-in from a folder instead of the model from the internet.
        self.world.constants |= shared_packages.lay(self.world.folder / "sources")
        self.world.more_variables["LOADED"] = str(self.world.folder / "loaded.txt")
        # The chats go on while it loads, and only the switch needs the program stopped.
        shown = self.next("<shared> meaning", is_right=False)
        self.assertIn("Everything is loaded and works", shown)
        self.assertIn("the program is running", shown)
        self.world.kill()
        self.world.constants |= {"model.PACKAGES_ADDRESS": "file:///nothing", "model.MODEL_ADDRESS": "file:///nothing"}
        self.give("<shared> meaning")
        self.start()
        self.world.wait_for(lambda: any(hit["found"] == "by meaning" and "ferry" in hit["text"] for hit in
                                        self.chat("one", 'search "departure of the boat"')["hits"]))
        self.world.kill()
        self.next("meaning --off")
        self.assertFalse((self.world.root / "meaning").exists())
        self.start()
        self.assertEqual([], self.chat("one", 'search "departure of the boat"')["hits"])

    def keep_it_in_order(self):
        self.heading("Keep it in order")
        fact = self.chat("one", 'add-fact "The yard buys old rope"')
        self.chat("one", f"""retire-fact {fact['version']} "The yard has closed" """)
        self.assertEqual([], self.chat("one", "search yard")["hits"])
        self.assertNotIn("old rope", self.give("<shared> read --all --project my-shop"))
        versions = self.chat("one", f"read {fact['item']} --history")["history"]
        self.assertEqual(["The yard buys old rope"] * 2, [version["text"] for version in versions])
        self.assertEqual("The yard has closed", versions[-1]["out_of_use"])
        rule, = self.chat("one", "read --again")["rule_texts"]
        self.next('<shared> rule --project my-shop --retire <version> "<why it no longer holds>"',
                  version=rule["version"], why_it_no_longer_holds="Nobody needs it")
        self.assertEqual([], self.chat("one", "read")["rule_texts"])
        self.chat("two", "read")
        task = self.chat("one", 'add-task "Sweep the yard"')["task"]
        self.chat("one", f"claim {task}")
        self.assertEqual("refused", self.chat("two", f"claim {task}", is_right=False)["state"])
        self.next("<shared> end-claim --project my-shop <task ID>", task_ID=task)
        self.chat("two", f"claim {task}")
        self.assertEqual(3600, store.CLAIM_SECONDS)
        self.assertIn("the program has run for an hour without a word from that chat about the task", CHAPTER)
        most = re.search(r"All rules together take at most ([\d,]+) characters", CHAPTER)[1]
        long = "x" * int(most.replace(",", ""))
        self.assertIn(f"at most {most} fit", self.give(f'<shared> rule --project my-shop "{long}"', is_right=False))

    def add_a_second_machine(self):
        self.heading("Add a second machine")
        self.assertIn("the program is running", self.give(LINK, is_right=False))
        self.world.kill()
        self.next(LINK)
        self.link()
        self.start()
        self.assertIn("# Working on a shared project", self.there("far", "page"))
        self.assertEqual("read", self.there("far", "read")["state"])
        self.world.kill()
        self.assertEqual("unknown", self.there("far", "read", wait=1)["state"])
        self.assertEqual("unknown", self.there("far", 'add-fact "The van is red"', wait=1)["state"])
        close, close_all = "<shared> link --machine laptop --project my-shop --off", "<shared> link --machine laptop --off"
        # Both stand in one block.
        self.assertEqual(f"{close}\n{close_all}", self.left.pop(0))
        for command in (close, close_all):
            self.assertIn("Nothing was changed", self.give(command, is_right=False))
        self.start()
        self.world.wait_for(lambda: "The van is red" in self.give("<shared> read --all --project my-shop"))
        self.world.kill()
        self.give(close)
        self.link()
        self.give(close_all)
        self.assertEqual([], [file.name for file in (self.world.far_user / ".goblins-shared").glob("home-*")])
        self.link()

    def update(self):
        """The new Goblins gives `on` without a project, and the second machine needs nothing."""
        self.heading("Update, and go back")
        command, = re.findall(r"give `(.+?)` once in \[the folder of the new Goblins\]", CHAPTER)
        self.assertEqual("python -B shared on", command)
        self.give(command)
        self.start()
        self.assertEqual("read", self.there("far", "read")["state"])

    def backups(self):
        self.heading("Backups")
        file = re.search(r"^Saved: (.+)$", self.next("<shared> backup"), re.MULTILINE)[1]
        self.assertRegex(file, r"[/\\]\d{8}-\d{6}-\d+Z\.db$")
        self.chat("one", 'add-fact "The door is blue"')
        self.world.kill()
        shown = self.next("<shared> restore <backup>", backup=file)
        self.assertIn("The database that was here lies in ", shown)
        self.link()
        self.start()
        self.assertNotIn("The door is blue", self.give("<shared> read --all --project my-shop"))

    def move_to_a_new_pc(self):
        self.heading("Move to a new PC")
        self.there("far", "read")
        self.world.kill()
        file = re.search(r"^Saved: (.+)$", self.next("<shared> backup"), re.MULTILINE)[1]
        self.assertEqual("unknown", self.there("far", 'add-fact "The key is with Dana"', wait=1)["state"])
        self.world = self.home(machines=self.world.machines)
        self.world.constants["home.system_id"] = "the new PC"
        shown = self.next("python -B shared restore <the file>", the_file=file)
        line, = (line for line in shown.splitlines() if " link --machine laptop --ssh " in line)
        self.give(f"<shared> {line[line.index('link --machine'):]}", name="laptop")
        self.lay_folders()
        line, = (line for line in shown.splitlines() if " on --project my-shop --folder " in line)
        self.assertIn("A new chat in this folder belongs to my-shop: ", self.give(
            f"<shared> {line[line.index('on --project'):]}",
            **{"its_folder": "~/my-shop", "such_as_~/.claude": "~/.claude", "such_as_~/.codex": "~/.codex"}))
        self.start()
        self.world.wait_for(lambda: "The key is with Dana" in self.give("<shared> read --all --project my-shop"))
        self.old.start()
        self.old.wait_for(lambda: "Stop here." in self.old.report())
        self.old.kill()
        self.assertEqual("read", self.there("far", "read")["state"])

    def switch_it_off(self):
        self.heading("Switch it off")
        self.chat("one", "read")
        task = self.chat("one", 'add-task "Wash the van"')["task"]
        self.chat("one", f"claim {task}")
        self.world.kill()
        shown = self.next("<shared> off")
        self.assertIn('Still open in my-shop: "Wash the van", held by the chat ', shown)
        self.assertIn("On laptop our folder ", shown)
        self.assertFalse((self.world.root / "shared.pyz").exists())
        self.assertTrue((self.world.data / "main.db").exists())
        self.assertIn(" on --project my-shop --folder ", self.give("python -B shared on"))
        self.next("link --machine laptop --off")

    def when_something_does_not_work(self):
        self.heading("When something does not work")
        table = CHAPTER.split("### When something does not work\n")[1]
        said = re.findall(r'^\| (?:"(.+)"|`(.+?)`) ', table, re.MULTILINE)
        self.assertEqual(["unknown", "refused", "unknown", "the home of this project needs a newer program",
                          "this machine was linked from another PC", "this is another machine than the linked one",
                          'trouble with the link to laptop, trying again", with "Permission denied',
                          "the database is damaged", "disk I/O error", "the search by meaning does not work"],
                         [message or word for message, word in said])
        for number, file in ((3, "store.py"), (7, "backup.py"), (9, "sync.py")):
            self.assertIn(said[number][0], (SHARED / file).read_text(encoding="utf-8"))
        self.assertIn(said[4][0], self.old.report())
        self.world.constants["check.WAIT_SECONDS"] = 1
        self.assertRegex(self.next("<shared> check", is_right=False), r"(?m)^look   The program does not run\. This starts it")
        self.link()
        # The machine was set up anew.
        shutil.rmtree(self.world.far_user / ".goblins-shared")
        self.start()
        self.world.wait_for(lambda: said[5][0] in self.world.report())
        self.world.kill()
        self.next("link --machine laptop --off --anyway")
        self.link()
        self.world.constants["line.find_ssh"] = [PYTHON, "-c", "raise SystemExit('ada@laptop: Permission denied (publickey).')"]
        self.start()
        self.world.wait_for(lambda: any(all(part in line for part in said[6][0].split('", with "'))
                                        for line in self.world.report().splitlines()))


if __name__ == "__main__":
    unittest.main()
