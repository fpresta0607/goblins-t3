"""Fifteen chats at once while the program is killed again and again."""

import unittest

from shared_crowd import Crowd
from shared_replay import Replay
from shared_world import World


class CrowdTest(unittest.TestCase):
    maxDiff = None

    def test_many_chats_lose_nothing_and_hear_nothing_wrong_while_the_program_is_killed(self):
        world = World()
        self.addCleanup(world.close)
        projects = ("harbor", "mill", "farm")
        for project in projects:
            world.add_project(project)
        world.program = world.root / "shared.pyz"
        world.start()
        crowd = Crowd(world, projects, chats=15, commands=300, kills=6, rule_changes=2)
        crowd.play()
        world.kill()
        database = world.database()
        self.addCleanup(database.close)
        replay = Replay(crowd, database)
        self.assertEqual([], crowd.strange)
        self.assertEqual({name: [] for name in replay.problems}, replay.problems)
        self.assertEqual(6, len(crowd.kills))


if __name__ == "__main__":
    unittest.main()
