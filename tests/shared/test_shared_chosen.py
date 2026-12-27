"""What the owner sets up on this computer with `on`, and `off` that takes it out again."""

import json
import os
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from shared_steps import kills
from shared_world import World
from test_shared_chat import ProgramCase
from test_shared_owner import FIRST, everything

import start

NOTHING = {"folders": {}, "claude": [], "codex": [], "at_sign_in": False}


def link_to_folder(link, folder):
    if os.name == "nt":
        subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(folder)], capture_output=True, check=True)
    else:
        link.symlink_to(folder)


def remove_link(link):
    """On Windows it is a junction, which goes like an empty folder."""
    (os.rmdir if os.name == "nt" else os.unlink)(link)


def make_worktree(main, folder, name="topic", place=None, back=None):
    """As `git worktree add` leaves both, without Git."""
    there = main / ".git" / "worktrees" / name
    there.mkdir(parents=True)
    folder.mkdir(parents=True)
    (folder / ".git").write_text(f"gitdir: {place or there.as_posix()}\n", encoding="utf-8")
    (there / "gitdir").write_text(f"{back or (folder / '.git').as_posix()}\n", encoding="utf-8")


class ChosenTest(ProgramCase):
    def setUp(self):
        super().setUp()
        self.file = self.world.root / "chosen.json"
        self.shop = self.new_folder("shop")

    def new_folder(self, *names):
        folder = self.world.folder.joinpath("work", *names)
        folder.mkdir(parents=True)
        return folder

    def on(self, *arguments, project="harbor", **options):
        return self.world.step("on", "--project", project, *FIRST[3:], *arguments, **options)

    def refused(self, *arguments, **options):
        result = self.on(*arguments, is_checked=False, **options)
        self.assertNotEqual(0, result.returncode, result.stdout)
        self.assertNotIn("Traceback", result.stderr)
        return result.stderr

    def chosen(self):
        chosen = json.loads(self.file.read_text(encoding="utf-8"))
        return chosen

    def folders(self):
        return self.chosen()["folders"]

    def test_without_these_words_nothing_is_chosen(self):
        self.on()
        self.world.step("on")
        self.assertEqual(NOTHING, self.chosen())

    def test_each_folder_adds_to_those_before_and_on_alone_changes_nothing(self):
        other, castle = self.new_folder("other"), self.new_folder("castle")
        self.assertIn(f"A new chat in this folder belongs to harbor: {self.shop}", self.on("--folder", self.shop).stdout)
        self.on("--folder", other, "--folder", self.shop)
        self.on("--folder", castle, project="castle")
        self.assertEqual({**NOTHING, "folders": {"harbor": [str(self.shop), str(other)], "castle": [str(castle)]}},
                         self.chosen())
        before = self.file.read_bytes()
        self.world.step("on")
        self.assertEqual(before, self.file.read_bytes())

    def test_the_name_is_enough_for_a_project_that_is_there_already(self):
        self.world.step("on", "--project", "harbor", "--folder", self.shop)
        self.assertEqual({"harbor": [str(self.shop)]}, self.folders())
        before = everything(self.world), self.file.read_bytes()
        for words in (["castle"], ["castle", "--person", "Ada"], ["harbor", "--machine", "desk"]):
            result = self.world.step("on", "--folder", self.new_folder(*words), "--project", *words, is_checked=False)
            self.assertIn("a new project needs --project, --person and --machine together", result.stderr)
        self.assertEqual(before, (everything(self.world), self.file.read_bytes()))

    def test_a_folder_has_to_exist_and_needs_its_project(self):
        (self.world.folder / "a file").touch()
        for name in ("nowhere", "a file"):
            self.assertIn("there is no folder", self.refused("--folder", self.world.folder / name))
        result = self.world.step("on", "--folder", self.shop, is_checked=False)
        self.assertIn("needs --project", result.stderr)
        self.assertEqual(NOTHING, self.chosen())

    def test_a_folder_that_is_named_for_another_project_moves_there_and_on_says_so(self):
        link_to_folder(self.world.folder / "link", self.shop)
        other = self.new_folder("other")
        self.on("--folder", self.shop, "--folder", other)
        for project, before, name in (("castle", "harbor", self.world.folder / "link"),
                                      ("harbor", "castle", f"{self.shop}{os.sep}..{os.sep}shop")):
            shown = self.on("--folder", name, project=project).stdout
            self.assertIn(f"This folder belonged to {before} until now: ", shown)
            self.assertEqual([project], [one for one, folders in self.folders().items()
                                         if any(os.path.samefile(folder, self.shop) for folder in folders)])
        self.assertEqual({"harbor": [str(other), str(self.shop)]}, self.folders())

    def test_the_home_folder_and_what_lies_above_it_are_refused(self):
        for folder in (self.world.user, self.world.folder, self.world.folder.anchor):
            self.assertIn("more than one project", self.refused("--folder", folder))
        self.assertEqual(NOTHING, self.chosen())

    def test_a_folder_that_is_gone_is_named_and_stops_nothing(self):
        self.on("--folder", self.shop)
        self.shop.rmdir()
        self.on("--folder", self.new_folder("other"))
        self.assertIn(f"This folder of harbor is not there now, or a link has taken its place, so it only counts in a worktree "
                      f"that has it: {self.shop}", self.world.step("on").stdout)
        self.assertEqual(2, len(self.folders()["harbor"]))

    def test_the_sign_for_the_home_folder_works_without_a_shell(self):
        (self.world.user / "shop").mkdir()
        self.on("--folder", "~/shop")
        self.assertEqual({"harbor": [str(self.world.user / "shop")]}, self.folders())

    def test_a_worktree_counts_as_its_main_copy_and_a_submodule_as_itself(self):
        make_worktree(self.shop, self.world.folder / "worktrees" / "topic")
        make_worktree(self.shop, self.shop / "inside", "inside", "../.git/worktrees/inside", "../../../inside/.git")
        self.on("--folder", self.world.folder / "worktrees" / "topic", "--folder", self.shop / "inside")
        self.assertEqual([str(self.shop)], [os.path.normpath(folder) for folder in self.folders()["harbor"]])
        submodule = self.new_folder("shop", "part")
        (submodule / ".git").write_text("gitdir: ../.git/modules/part\n", encoding="utf-8")
        self.on("--folder", submodule, project="castle")
        self.assertEqual([str(submodule)], self.folders()["castle"])

    def test_a_folder_in_a_worktree_is_chosen_in_the_main_copy_whether_that_has_it_or_not(self):
        there, inside = self.world.folder / "worktrees" / "topic", self.new_folder("shop", "packages", "a")
        make_worktree(self.shop, there)
        for names in (("packages", "a"), ("only here",)):
            there.joinpath(*names).mkdir(parents=True)
        shown = self.on("--folder", there / "packages" / "a", "--folder", there / "only here").stdout
        self.assertEqual([str(inside), str(self.shop / "only here")], self.folders()["harbor"])
        self.assertIn(f"A new chat in this folder belongs to harbor: {inside}", shown)
        self.assertIn(f"This folder of harbor is not there now, or a link has taken its place, so it only "
                      f"counts in a worktree that has it: {self.shop / 'only here'}", shown)

    def test_a_folder_in_a_worktree_moves_whether_the_main_copy_has_it_or_not(self):
        for number, (is_there, is_topic) in enumerate(((False, True), (True, True), (True, False))):
            with self.subTest(is_there=is_there, is_topic=is_topic):
                main, there = self.new_folder(f"main {number}"), self.world.folder / "worktrees" / str(number)
                make_worktree(main, there)
                (there / "docs").mkdir()
                self.on("--folder", there / "docs", project="pier")
                if is_there:
                    (main / "docs").mkdir()
                shown = self.on("--folder", (there if is_topic else main) / "docs", project="castle").stdout
                self.assertIn(f"This folder belonged to pier until now: {main / 'docs'}", shown)
                for folder in (there, main):
                    self.assertEqual("castle", start.project_of(str(folder / "docs"), self.folders()))

    def test_a_folder_in_a_worktree_moves_also_while_another_branch_has_none(self):
        there = self.world.folder / "worktrees" / "topic"
        make_worktree(self.shop, there)
        (there / "docs").mkdir()
        self.on("--folder", there / "docs", project="pier")
        (there / "docs").rmdir()
        (self.shop / "docs").mkdir()
        self.on("--folder", self.shop / "docs", project="castle")
        (there / "docs").mkdir()
        self.assertEqual({"castle": [str(self.shop / "docs")]}, self.folders())
        self.assertEqual("castle", start.project_of(str(there / "docs"), self.folders()))

    def test_one_folder_inside_the_other_goes_the_same_way_in_a_worktree_as_in_the_main_copy(self):
        for number, (first, second) in enumerate(((("all",), ("all", "a")), (("all", "a"), ("all",)))):
            with self.subTest(first=first):
                main, there = self.new_folder(f"main {number}"), self.world.folder / "worktrees" / str(number)
                make_worktree(main, there)
                (there / "all" / "a").mkdir(parents=True)
                self.on("--folder", there.joinpath(*first), project="castle")
                (main / "all" / "a").mkdir(parents=True)
                self.on("--folder", there.joinpath(*second), project="pier")
                for folder in (there, main):
                    for names, project in (first, "castle"), (second, "pier"):
                        self.assertEqual(project, start.project_of(str(folder.joinpath(*names)), self.folders()))

    def test_a_chat_in_a_worktree_gets_its_project_also_while_the_main_copy_has_not_that_folder(self):
        """However the folder was written when somebody named it."""
        for number, spelling in enumerate(("worktrees/{}", "work/main {}", "link {}", "WORK/MAIN {}")):
            main, there = self.new_folder(f"main {number}"), self.world.folder / "worktrees" / str(number)
            make_worktree(main, there)
            link_to_folder(self.world.folder / f"link {number}", main)
            for folder in (there, main):
                (folder / "all" / "a").mkdir(parents=True)
            named = self.world.folder / spelling.format(number) / "all" / "a"
            if named.exists():
                with self.subTest(spelling):
                    self.on("--folder", main, project="castle")
                    self.on("--folder", named, project="pier")
                    shutil.rmtree(main / "all")
                    for names, project in (("all", "a"), "pier"), (("all",), "castle"):
                        self.assertEqual(project, start.project_of(str(there.joinpath(*names)), self.folders()))

    def test_the_inner_folder_counts_first_also_when_the_outer_one_was_named_while_the_main_copy_had_neither(self):
        there = self.world.folder / "worktrees" / "topic"
        make_worktree(self.shop, there)
        for folder in (there, self.shop):
            (folder / "all" / "a").mkdir(parents=True)
        self.on("--folder", there / "all" / "a", project="pier")
        shutil.rmtree(self.shop / "all")
        self.on("--folder", there / "all", project="castle")
        for is_back in (False, True):
            if is_back:
                (self.shop / "all" / "a").mkdir(parents=True)
            for names, project in (("all", "a"), "pier"), (("all",), "castle"):
                self.assertEqual(project, start.project_of(str(there.joinpath(*names)), self.folders()))

    def test_one_folder_on_two_branches_belongs_to_the_project_that_was_named_last(self):
        topics = [self.world.folder / "worktrees" / name for name in ("a", "b")]
        for topic, project in zip(topics, ("castle", "pier")):
            make_worktree(self.shop, topic, topic.name)
            (topic / "docs").mkdir()
            shown = self.on("--folder", topic / "docs", project=project).stdout
        self.assertIn(f"This folder belonged to castle until now: {self.shop / 'docs'}", shown)
        self.assertEqual({"pier": [str(self.shop / "docs")]}, self.folders())
        for topic in topics:
            self.assertEqual("pier", start.project_of(str(topic / "docs"), self.folders()))

    def test_a_link_that_takes_the_place_of_a_chosen_folder_leads_no_chat_there_to_its_project(self):
        """Such as one that another branch has in the main copy. Whoever was named first, and also when both are named anew."""
        there, castle, other = self.world.folder / "worktrees" / "topic", self.new_folder("castle"), self.new_folder("other")
        make_worktree(self.shop, there)
        (there / "docs").mkdir()
        for folder in (castle, other):
            (folder / ".git").mkdir()
        (castle / "inside").mkdir()
        names = {"pier": there / "docs", "castle": castle, "harbor": self.shop}
        for project, folder in names.items():
            self.on("--folder", folder, project=project)
        for order in (("pier", "castle"), ("castle", "pier")):
            for target, project in ((castle, "castle"), (castle / "inside", "castle"), (other, None)):
                with self.subTest(order=order, target=target.name):
                    link_to_folder(self.shop / "docs", target)
                    self.assertEqual(project, start.project_of(str(target), self.folders()))
                    self.assertEqual("pier", start.project_of(str(there / "docs"), self.folders()))
                    for one in order:
                        self.assertNotIn("until now", self.on("--folder", names[one], project=one).stdout)
                    self.assertEqual(project, start.project_of(str(target), self.folders()))
                    self.assertEqual("pier", start.project_of(str(there / "docs"), self.folders()))
                    remove_link(self.shop / "docs")

    def test_a_file_or_a_link_in_the_place_of_a_chosen_folder_is_named_by_on_and_check(self):
        self.on("--folder", self.shop)
        moved = self.shop.rename(self.world.folder / "moved")
        for is_link in False, True:
            with self.subTest(is_link=is_link):
                if is_link:
                    self.shop.unlink()
                    link_to_folder(self.shop, moved)
                else:
                    self.shop.write_text("another branch has a file here", encoding="utf-8")
                self.assertIn(f"This folder of harbor is not there now, or a link has taken its place, so it only counts in a "
                              f"worktree that has it: {self.shop}", self.world.step("on").stdout)
                self.assertIn(f"harbor lies in a folder that is not there now, or a link has taken its place: {self.shop}. ",
                              self.world.step("check", is_checked=False).stdout)
        self.on("--folder", self.shop)
        self.assertEqual("harbor", start.project_of(str(moved), self.folders()))

    def test_words_count_on_a_drive_that_gives_its_folders_no_numbers(self):
        """There all of them would be the same one. Some drives in a network are like that."""
        def without_a_number(path, *arguments, real=os.stat, **options):
            mode, _, *others = real(path, *arguments, **options)
            return os.stat_result((mode, 0, *others))

        chosen = {"harbor": [str(self.shop)]}
        with mock.patch.object(start.os, "stat", without_a_number):
            self.assertEqual("harbor", start.project_of(str(self.shop), chosen))
            self.assertIsNone(start.project_of(str(self.new_folder("other")), chosen))

    @unittest.skipUnless(os.name == "nt", "only Windows does that")
    def test_a_folder_named_by_the_long_form_of_its_path_is_the_same_one(self):
        """Some programs write each path like that, and without it Windows opens none of more than 259 signs."""
        main, there = self.new_folder("main " + "m" * 40), self.world.folder / "t"
        make_worktree(main, there, place=f"../work/{main.name}/.git/worktrees/topic", back="../../../../../t/.git")
        self.on("--folder", main, project="harbor")
        for name in "docs", "d" * (240 - len(str(there))):
            with self.subTest(letters=len(str(main / name))):
                long_form = f"\\\\?\\{main / name}"
                self.addCleanup(shutil.rmtree, long_form, ignore_errors=True)
                (there / name).mkdir()
                for named, project, before in (long_form, "pier", None), (there / name, "castle", "pier"):
                    os.mkdir(long_form)
                    shown = self.on("--folder", named, project=project).stdout
                    self.assertEqual(before is not None, f"This folder belonged to {before} until now: {main / name}" in shown)
                    self.assertIn(f"A new chat in this folder belongs to {project}: {main / name}", shown)
                    for is_there in True, False:
                        if not is_there:
                            os.rmdir(long_form)
                        for chat in there / name, f"\\\\?\\{there / name}":
                            self.assertEqual(project, start.project_of(str(chat), self.folders()))
                self.assertEqual("harbor", start.project_of(f"\\\\?\\{there}", self.folders()))

    @unittest.skipUnless(os.name == "nt", "only Windows does that")
    def test_a_repository_is_found_however_long_its_path_is(self):
        """The one inside a chosen folder, and the main copy of a worktree. The parts of Git make their paths longer still."""
        def long_form(path):
            return Path(f"\\\\?\\{path}")

        there, main = self.world.folder / "t", self.world.folder / ("m" * (239 - len(str(self.world.folder))))
        self.addCleanup(shutil.rmtree, long_form(main), ignore_errors=True)
        make_worktree(long_form(main), there, place=(main / ".git" / "worktrees" / "topic").as_posix())
        self.on("--folder", main, project="pier")
        for chat in there, main:
            self.assertEqual("pier", start.project_of(str(chat), self.folders()))
        self.on("--folder", self.shop, project="castle")
        for length in 230, 254, 255, 258, 270:
            inner = self.shop / ("r" * (length - 1 - len(str(self.shop))))
            self.addCleanup(shutil.rmtree, long_form(inner), ignore_errors=True)
            long_form(inner).mkdir()
            for project in "castle", None:
                with self.subTest(length=len(str(inner)), project=project):
                    for chat in inner, long_form(inner):
                        self.assertEqual(project, start.project_of(str(chat), self.folders()))
                    if project:
                        (long_form(inner) / ".git").mkdir()

    def test_a_share_named_by_the_long_form_of_its_path_is_the_same_one(self):
        for path in r"\\?\UNC\desk\shop\docs", r"\\desk\shop\docs":
            with mock.patch.object(start.os.path, "realpath", lambda folder: folder):
                self.assertEqual(r"\\desk\shop\docs", start.real(path))

    def test_two_ways_to_write_an_accented_letter_name_one_folder_on_a_mac(self):
        there = self.world.folder / "worktrees" / "topic"
        make_worktree(self.shop, there)
        chosen = {"castle": [str(self.shop)], "pier": [str(self.shop / "Caf\u00e9")]}
        for system, project in (("darwin", "pier"), ("linux", "castle")):
            with self.subTest(system=system), mock.patch.object(start.sys, "platform", system):
                self.assertEqual(project, start.project_of(str(there / "cafe\u0301"), chosen))

    def test_large_and_small_letters_of_a_folder_that_is_not_there_are_told_apart_only_on_linux(self):
        there = self.world.folder / "worktrees" / "topic"
        make_worktree(self.shop, there)
        chosen = {"castle": [str(self.shop)], "pier": [str(self.shop / "Docs")]}
        for system, project in (("darwin", "pier"), (sys.platform, "castle" if sys.platform == "linux" else "pier")):
            with self.subTest(system=system), mock.patch.object(start.sys, "platform", system):
                self.assertEqual(project, start.project_of(str(there / "docs"), chosen))

    def test_a_folder_that_is_gone_stays_with_its_project_when_another_one_is_named(self):
        gone = self.new_folder("gone")
        self.on("--folder", gone, project="castle")
        gone.rmdir()
        shown = self.on("--folder", self.shop).stdout
        self.assertIn(f"This folder of castle is not there now, or a link has taken its place, so it only counts in a worktree "
                      f"that has it: {gone}", shown)
        self.assertEqual({"castle": [str(gone)], "harbor": [str(self.shop)]}, self.folders())

    def test_a_project_that_a_restore_took_out_keeps_no_folder(self):
        backup = self.world.backup()
        self.on("--folder", self.shop, project="castle")
        self.world.step("restore", backup)
        self.on("--folder", self.shop)
        self.assertEqual({"harbor": [str(self.shop)]}, self.folders())

    def missed(self, *step, world=None):
        """The projects whose new chats hear nothing, or "all" without any home, as this step says it."""
        shown = (world or self.world).step(*step, is_checked=False).stdout
        said, *_ = shown.partition("Start the program in a window")
        self.assertEqual(shown.count("New chats"), said.count("New chats"))
        found = re.findall(r"(?m)^(?:look   )?New chats(?: of (\w+))? hear nothing .*\n.* on (.*)$", said)
        self.assertEqual(said.count("New chats"), len(found))
        for project, words in found:
            self.assertEqual((bool(project), not self.has_home), ("--folder" in words, "--claude" in words and "--codex" in words))
        return sorted(project or "all" for project, _ in found)

    def test_on_and_check_say_what_new_chats_miss_until_a_folder_and_a_home_are_named(self):
        self.world.constants["check.WAIT_SECONDS"] = 0.1
        claude, = self.homes(".claude")
        castle = self.new_folder("castle")
        for step, missed in ((("--project", "harbor", *FIRST[3:]), ["harbor"]),
                             (("--project", "harbor", "--folder", self.shop), ["all"]),
                             (("--claude", claude), []),
                             (("--project", "castle", *FIRST[3:]), ["castle"]),
                             (("--project", "castle", "--folder", castle), [])):
            with self.subTest(step):
                self.has_home = claude in step or "castle" in step
                self.assertEqual((missed, missed), (self.missed("on", *step), self.missed("check")))
        self.world.step("off")
        self.has_home = False
        self.assertEqual((["castle", "harbor"],) * 2, (self.missed("on"), self.missed("check")))

    def test_restore_says_after_a_move_what_new_chats_miss(self):
        self.on()
        self.has_home = False
        self.assertEqual([], self.missed("restore", self.world.backup()))
        self.on("--folder", self.shop, "--claude", *self.homes(".claude"))
        self.on("--folder", self.new_folder("castle"), project="castle")
        other = World()
        self.addCleanup(other.close)
        other.constants["home.system_id"] = "the new PC"
        self.assertEqual(["castle", "harbor"], self.missed("restore", self.world.backup(), world=other))
        other.step("on", "--project", "harbor", "--folder", self.shop)
        self.assertEqual(["castle"], self.missed("restore", self.world.backup(), world=other))
        # Back on the first computer everything is still named.
        self.assertEqual([], self.missed("restore", other.backup()))

    def test_a_file_that_cannot_be_read_does_not_end_a_restore_after_a_move(self):
        self.on("--folder", self.shop)
        self.world.constants["home.system_id"] = "the new PC"
        self.file.write_text("{", encoding="utf-8")
        shown = self.world.step("restore", self.world.backup()).stdout
        self.assertIn("Restored: ", shown)
        self.assertIn("Give the step `off`, and then name it all again", shown)
        self.world.step("off")
        self.on("--folder", self.shop)
        self.assertEqual({"harbor": [str(self.shop)]}, self.folders())

    def test_a_file_that_cannot_be_read_is_named_with_the_way_out_and_stays(self):
        self.on("--folder", self.shop)
        good = json.loads(self.file.read_text(encoding="utf-8"))
        damaged = "{", "[]", *(json.dumps({**good, **wrong}) for wrong in (
            {"folders": []}, {"folders": {"harbor": "x"}}, {"claude": [5]}, {"at_sign_in": 1}, {"more": 1}))
        for text in damaged:
            with self.subTest(text):
                self.file.write_text(text, encoding="utf-8")
                self.assertIn("Give the step `off`, and then name it all again", self.refused())
                self.assertEqual(text, self.file.read_text(encoding="utf-8"))
        self.world.step("off")
        self.on("--folder", self.shop)
        self.assertEqual({"harbor": [str(self.shop)]}, self.folders())

    def test_off_forgets_all_of_it_also_when_settings_or_database_are_damaged(self):
        for damaged in (None, self.world.settings_file, self.world.data / "main.db"):
            with self.subTest(damaged):
                self.world.step("on")
                self.on("--folder", self.shop)
                backup = self.world.backup()
                if damaged:
                    damaged.write_bytes(b"damaged" * 1000)
                result = self.world.step("off", is_checked=False)
                self.assertNotIn("Traceback", result.stderr)
                self.assertFalse(self.file.exists())
                self.assertEqual(bool(damaged), (self.world.root / "shared.pyz").exists())
                if damaged:
                    self.assertIn("restore", result.stderr)
                    self.world.step("restore", backup)

    def test_off_forgets_all_of_it_also_in_a_folder_from_another_computer(self):
        self.on("--folder", self.shop)
        self.world.constants["home.system_id"] = "another one"
        self.assertIn("comes from another computer", self.world.step("off", is_checked=False).stderr)
        self.assertFalse(self.file.exists())

    def homes(self, *names):
        for name in names:
            (self.world.user / name).mkdir()
        return [self.world.user / name for name in names]

    def test_on_says_what_a_new_chat_gets_and_where_it_was_written_and_off_takes_it_out(self):
        claude, second, codex = self.homes(".claude", ".claude-2", ".codex")
        before = b'{\n  "model": "x"\n}\n'
        (claude / "settings.json").write_bytes(before)
        shown = self.on("--claude", claude, "--claude", "~/.claude-2", "--codex", codex, "--claude", claude).stdout
        for part in (f"A new Claude chat gets the text of its project at its start. The entry for it stands in {claude / 'settings.json'}",
                     str(second / "settings.json"), f"The request stands in {codex / 'AGENTS.md'}", "second account"):
            self.assertIn(part, shown)
        self.assertEqual(([str(claude), str(second)], [str(codex)]), (self.chosen()["claude"], self.chosen()["codex"]))
        files = [claude / "settings.json", second / "settings.json", codex / "AGENTS.md"]
        there = [file.read_bytes() for file in files]
        self.world.step("on")
        self.assertEqual(there, [file.read_bytes() for file in files])
        files[1].unlink()
        self.world.step("on")
        self.assertEqual(there, [file.read_bytes() for file in files])
        shown = self.world.step("off").stdout
        self.assertEqual(3, shown.count("Our entry is taken out of"))
        self.assertNotIn("no list here", shown)
        self.assertEqual((before, False, False), (files[0].read_bytes(), files[1].exists(), files[2].exists()))
        self.world.step("on")
        self.assertEqual(before, files[0].read_bytes())

    def test_a_home_that_does_not_exist_is_refused_and_one_that_is_gone_stops_nothing(self):
        self.assertIn("there is no folder", self.refused("--claude", self.world.user / ".claude"))
        claude, codex = self.homes(".claude", ".codex")
        self.on("--claude", claude, "--codex", codex)
        (claude / "settings.json").unlink()
        claude.rmdir()
        self.assertIn("this folder is not there any more", self.world.step("on").stdout)
        shown = self.world.step("off").stdout
        self.assertIn(f"{claude} is not there any more", shown)
        self.assertEqual([], list(codex.iterdir()))

    def test_two_homes_that_share_one_file_are_both_right_and_both_free_again(self):
        first, second = self.homes(".claude", ".claude-2")
        try:
            (first / "settings.json").symlink_to(second / "settings.json")
        except OSError:
            self.skipTest("this Windows lets nobody make a link to a file")
        shown = self.on("--claude", first, "--claude", second).stdout
        self.assertNotIn("Nothing was written", shown)
        shown = self.world.step("off").stdout
        self.assertIn(f"Nothing of ours is left in {first}\nOur entry is taken out of {second}\n", shown)
        self.assertFalse((second / "settings.json").exists())

    def test_off_takes_everything_out_also_with_a_damaged_list_settings_or_computer(self):
        claude, codex = self.homes(".claude", ".codex")
        for damaged in ("chosen.json", "settings.json", "data/main.db", "computer"):
            with self.subTest(damaged):
                self.on("--claude", claude, "--codex", codex)
                backup = self.world.backup()
                if damaged == "computer":
                    self.world.constants["home.system_id"] = "another one"
                else:
                    (self.world.root / damaged).write_bytes(b"damaged" * 1000)
                result = self.world.step("off", is_checked=False)
                self.assertNotIn("Traceback", result.stderr)
                self.assertEqual([], [*claude.iterdir(), *codex.iterdir()])
                self.assertEqual(damaged == "chosen.json", result.returncode == 0)
                if damaged == "chosen.json":
                    self.assertIn("or it cannot be read, so this looked only in", result.stdout)
                    self.world.step("on")
                else:
                    self.assertIn("everything of ours is taken out", result.stderr)
                    self.world.step("restore", backup)

    def test_off_takes_everything_out_also_when_somebody_has_deleted_the_program_or_the_whole_folder(self):
        claude, codex = self.homes(".claude", ".codex")
        for deleted, words in (("shared.pyz", "switched off already"), ("", "somebody has deleted its folder")):
            for has_list in (True, False) if deleted else (False,):
                with self.subTest(deleted=deleted, has_list=has_list):
                    self.on("--claude", claude, "--codex", codex)
                    if not deleted:
                        shutil.rmtree(self.world.root)
                    else:
                        (self.world.root / deleted).unlink()
                        if not has_list:
                            self.file.unlink()
                    shown = self.world.step("off").stdout
                    self.assertIn(words, shown)
                    self.assertEqual(2, shown.count("Our entry is taken out of"))
                    self.assertEqual(not has_list, "this looked only in" in shown)
                    self.assertEqual([], [*claude.iterdir(), *codex.iterdir()])
        self.assertFalse(self.world.root.exists())

    def test_a_block_that_somebody_has_changed_is_named_by_each_step_and_keeps_off_from_nothing(self):
        claude, codex = self.homes(".claude", ".codex")
        self.on("--claude", claude, "--codex", codex)
        file = codex / "AGENTS.md"
        changed = file.read_text(encoding="utf-8").replace("\n```\n", "\n```\nDon't: ", 1).encode()
        file.write_bytes(changed)
        for step in ("on", "check", "off"):
            result = self.world.step(step, is_checked=False)
            self.assertNotIn("Traceback", result.stderr)
            self.assertIn("somebody has changed what we had put there", result.stdout)
            self.assertIn(str(file), result.stdout)
        self.assertEqual(changed, file.read_bytes())
        self.assertEqual([], list(claude.iterdir()))
        self.assertFalse((self.world.root / "shared.pyz").exists() or self.file.exists())

    def test_off_finds_an_entry_from_before_the_folder_was_deleted_and_made_anew(self):
        claude, = self.homes(".claude")
        self.on("--claude", claude)
        shutil.rmtree(self.world.root)
        self.on("--folder", self.shop)
        self.assertIn(f"Our entry is taken out of {claude}", self.world.step("off").stdout)
        self.assertEqual([], list(claude.iterdir()))

    def test_off_says_nothing_about_homes_when_none_was_ever_named(self):
        self.homes(".claude", ".codex")
        shown = self.world.step("off").stdout
        self.assertNotIn("this looked only in", shown)
        self.assertNotIn(".codex", shown)

    def test_off_says_that_it_does_not_know_the_homes_when_somebody_has_deleted_the_list(self):
        home, = self.homes("work-profile")
        self.on("--claude", home)
        self.file.unlink()
        shown = self.world.step("off").stdout
        self.assertIn("There is no list here of the homes that were named", shown)
        self.assertIn(str(self.world.root / "shared.pyz"), shown)

    def test_on_says_that_a_new_list_begins_only_when_somebody_has_deleted_the_old_one(self):
        said = "There was no list here of what was chosen on this computer"
        home, = self.homes("work-profile")
        self.assertNotIn(said, self.on("--claude", home).stdout)
        self.file.unlink()
        for is_said in (True, False):
            self.assertEqual(is_said, said in self.world.step("on").stdout)
        self.on("--claude", home)
        self.assertIn(f"Our entry is taken out of {home}", self.world.step("off").stdout)
        self.assertNotIn(said, self.world.step("on").stdout)

    def test_a_kill_of_on_leaves_no_entry_that_off_does_not_find(self):
        def kill_at(step):
            world = World()
            try:
                homes = [world.user / ".claude-2", world.user / ".codex-2"]
                for home in homes:
                    home.mkdir()
                (homes[0] / "settings.json").write_bytes(b'{"a": 1}')
                is_through = world.step_killed_at(step, *FIRST, "--claude", homes[0], "--codex", homes[1])
                if (world.root / "shared.pyz").exists():
                    world.step("off", is_checked=False)
                self.assertEqual(([homes[0] / "settings.json"], []), tuple(list(home.iterdir()) for home in homes), step)
                self.assertEqual(b'{"a": 1}', (homes[0] / "settings.json").read_bytes(), step)
            finally:
                world.close()
            return is_through

        self.assertGreater(kills(kill_at), 20)

    def test_off_on_a_full_disk_forgets_no_home_and_the_same_command_finishes_it(self):
        said = []

        def fill_at(step):
            world = World()
            try:
                homes = [world.user / "cl", world.user / "co"]
                for home, name in zip(homes, ("settings.json", "AGENTS.md")):
                    home.mkdir()
                    (home / name).write_bytes(b'{"a": 1}')
                world.step(*FIRST, "--claude", homes[0], "--codex", homes[1])
                result = world.step_full_at(step, "off")
                if result:
                    self.assertNotIn("Traceback", result.stderr)
                    is_left = any(b"shared.pyz" in file.read_bytes() for home in homes for file in home.iterdir())
                    self.assertEqual(is_left, "is not switched off yet" in result.stderr, step)
                    if is_left:
                        said.append(step)
                        self.assertEqual(1, result.returncode)
                        self.assertTrue((world.root / "chosen.json").exists() and (world.root / "shared.pyz").exists())
                    world.step("off")
                self.assertEqual([b'{"a": 1}'] * 2, [file.read_bytes() for home in homes for file in home.iterdir()], step)
                self.assertFalse((world.root / "chosen.json").exists() or (world.root / "shared.pyz").exists(), step)
            finally:
                world.close()
            return result is None

        self.assertGreater(kills(fill_at), 10)
        self.assertTrue(said)

    def hold(self, home, file):
        """So that nobody can change this file, until the function that comes back is called."""
        self.world.constants["files.BLOCKED_SECONDS"] = 0.2
        if os.name == "nt":
            reader = file.open("rb")
            self.addCleanup(reader.close)
            return reader.close
        home.chmod(0o500)
        self.addCleanup(home.chmod, 0o700)
        if os.getuid() == 0:
            self.skipTest("this user can write everything")
        return lambda: home.chmod(0o700)

    def test_off_ends_when_it_cannot_change_a_file_and_goes_through_when_our_entry_is_out(self):
        for is_by_hand in (False, True):
            with self.subTest(is_by_hand=is_by_hand):
                home, = self.homes(f"cl {is_by_hand}")
                file = home / "settings.json"
                file.write_bytes(b'{"a": 1}')
                self.on("--claude", home)
                release = self.hold(home, file)
                for _ in range(2):
                    result = self.world.step("off", is_checked=False)
                    self.assertEqual(1, result.returncode)
                    self.assertIn(f"{file} could not be changed", result.stdout)
                    self.assertNotIn("Shared work is switched off", result.stdout)
                    self.assertIn("give this again", result.stderr)
                    self.assertTrue(self.file.exists() and (self.world.root / "shared.pyz").exists())
                if is_by_hand:
                    file.write_bytes(b'{"a": 1}')
                else:
                    release()
                self.assertIn("Shared work is switched off", self.world.step("off").stdout)
                release()
                self.assertEqual(b'{"a": 1}', file.read_bytes())
                self.assertFalse(self.file.exists() or (self.world.root / "shared.pyz").exists())

    def test_off_ends_at_a_file_that_is_read_only_and_goes_through_when_it_is_writable(self):
        if os.name != "nt" and os.getuid() == 0:
            self.skipTest("this user can write everything")
        home, = self.homes("work-profile")
        self.on("--claude", home, "--folder", self.shop)
        settings = home / "settings.json"
        there = settings.read_bytes()
        settings.chmod(0o444)
        self.addCleanup(lambda: settings.exists() and settings.chmod(0o600))
        shown = self.world.step("off", is_checked=False)
        self.assertEqual(1, shown.returncode, shown.stdout)
        self.assertIn(f"{settings} could not be changed, so our entry may still stand there: it is read-only",
                      shown.stdout + shown.stderr)
        self.assertEqual(there, settings.read_bytes())
        for name in ("chosen.json", "for-new-chats.json", "shared.pyz"):
            self.assertTrue((self.world.root / name).exists(), name)
        settings.chmod(0o600)
        self.world.step("off")
        self.assertFalse(settings.exists() or self.file.exists() or (self.world.root / "shared.pyz").exists())

    def test_off_ends_when_it_cannot_change_a_file_also_without_our_folder(self):
        home, = self.homes(".claude")
        self.on("--claude", home)
        shutil.rmtree(self.world.root)
        release = self.hold(home, home / "settings.json")
        result = self.world.step("off", is_checked=False)
        self.assertEqual(1, result.returncode)
        self.assertIn("give this again", result.stderr)
        release()
        self.world.step("off")
        self.assertEqual([], list(home.iterdir()))

    def test_off_beside_the_running_program_changes_nothing(self):
        self.on("--folder", self.shop)
        self.world.start()
        self.assertIn("the program is running", self.world.step("off", is_checked=False).stderr)
        self.assertTrue(self.file.exists())

    def test_the_same_command_finishes_a_killed_off(self):
        def kill_at(step):
            world = World()
            try:
                shop = world.folder / "shop"
                shop.mkdir()
                world.step(*FIRST, "--folder", shop)
                is_through = world.step_killed_at(step, "off")
                world.step("off")
                self.assertFalse((world.root / "chosen.json").exists(), step)
                self.assertFalse((world.root / "shared.pyz").exists(), step)
            finally:
                world.close()
            return is_through

        self.assertGreater(kills(kill_at), 3)


if __name__ == "__main__":
    unittest.main()
