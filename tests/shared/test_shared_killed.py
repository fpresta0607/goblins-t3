"""The real program is killed at every step of one request. Check 4 does the same with a whole job."""

import unittest

from shared_steps import kill_at_every_step, kills
from shared_world import World


class KilledTest(unittest.TestCase):
    def test_a_kill_at_any_step_loses_nothing_and_doubles_nothing_here(self):
        """The chat waits long enough for the program to start again. Each request is sent twice."""
        world = World()
        self.addCleanup(world.close)
        _, member = world.add_project("harbor")
        world.start()
        chat, observer = world.chat(member, "chat", wait=40), world.chat(member, "observer")
        texts = []

        def job(step):
            saved = chat.request("add_fact", text=f"fact {step}")
            (_, first), = chat.send([saved])
            (_, again), = chat.send([saved])
            self.assertEqual(("saved", first), (first["state"], again))
            texts.append(f"fact {step}")

        observer.read()
        chat.read()
        world.kill()
        kills = " ".join(kill_at_every_step(world, job))
        world.start()
        fields = observer.read_all()["fields"]
        self.assertEqual(sorted(texts), sorted(field["text"] for field in fields.values() if field.get("kind") == "fact"))
        for step in ("before BEGIN", "before COMMIT", "after COMMIT", "after write", "after move", "after remove"):
            self.assertIn(step, kills)


class KilledHelperTest(unittest.TestCase):
    def test_a_kill_of_the_helper_at_any_step_loses_nothing_and_doubles_nothing(self):
        def kill_at(step):
            world = World(is_linked=True)
            try:
                owner, member = world.add_project("harbor")
                far = world.chat(world.new_key(owner), "far", wait=40)
                steps = world.folder / "steps.txt"
                world.start(is_ready=False, HELPER_DIES_AT=str(step), STEPS=str(steps))
                far.read()
                saved = far.request("add_fact", text="One")
                (_, first), = far.send([saved])
                (_, again), = far.send([saved])
                self.assertEqual(("saved", first), (first["state"], again), step)
                fields = world.chat(member, "observer").read_all()["fields"].values()
                self.assertEqual(["One"], [field["text"] for field in fields if field.get("kind") == "fact"], step)
                count = len(steps.read_text(encoding="utf-8").splitlines())
            finally:
                world.close()
            # The question of the next round comes by itself, so nobody waits for a run without a kill.
            return count < step

        self.assertGreater(kills(kill_at, every=3), 10)


if __name__ == "__main__":
    unittest.main()
