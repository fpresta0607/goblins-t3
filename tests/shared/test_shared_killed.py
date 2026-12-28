"""The real program is killed at every step of one request. Check 4 does the same with a whole job."""

import contextlib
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

    def test_a_kill_at_any_step_takes_a_fact_out_of_use_and_brings_it_back_once(self):
        world = World()
        self.addCleanup(world.close)
        _, member = world.add_project("harbor")
        world.start()
        chat = world.chat(member, "chat", wait=40)
        chat.read()
        facts = [chat.ask("add_fact", text=f"pier {number}") for number in range(40)]
        world.kill()

        def lies_in(table):
            with contextlib.closing(world.database()) as database:
                return sorted(row[0] for row in database.execute(f"SELECT text FROM {table}"))

        for op, name, out_of_use in (("retire_fact", "reason", True), ("change_fact", "text", False)):
            done = []

            def job(step):
                fact = facts[step]
                saved = chat.request(op, item=fact["item"], version=fact["version"], **{name: f"ours {step}"})
                (_, first), = chat.send([saved])
                (_, again), = chat.send([saved])
                self.assertEqual(("saved", first), (first["state"], again))
                facts[step] = first
                done.append(f"pier {step}")

            killed = kill_at_every_step(world, job)
            self.assertIn("before COMMIT", " ".join(killed))
            others = [f"pier {number}" for number in range(40) if f"pier {number}" not in done]
            if out_of_use:
                self.assertEqual((sorted(done), sorted(others)), (lies_in("aside"), lies_in("found")))
            else:
                self.assertEqual(sorted([*others, *(text.replace("pier", "ours") for text in done)]), sorted([*lies_in("aside"), *lies_in("found")]))
        with contextlib.closing(world.database()) as database:
            count, = database.execute("SELECT max(count) FROM (SELECT count(*) AS count FROM versions GROUP BY item)").fetchone()
        self.assertEqual(3, count)

    def test_a_kill_at_any_step_finishes_a_task_and_its_result_is_found_once(self):
        world = World()
        self.addCleanup(world.close)
        _, member = world.add_project("harbor")
        world.start()
        chat = world.chat(member, "chat", wait=40)
        chat.read()
        tasks = [chat.ask("add_task", title=f"pier {number}")["task"] for number in range(40)]
        claims = [chat.ask("claim", task=task)["claim"] for task in tasks]
        world.kill()

        def job(step):
            saved = chat.request("finish", claim=claims[step], result=f"done {step}")
            (_, first), = chat.send([saved])
            (_, again), = chat.send([saved])
            self.assertEqual(("saved", first), (first["state"], again))

        killed = kill_at_every_step(world, job)
        self.assertIn("before COMMIT", " ".join(killed))
        with contextlib.closing(world.database()) as database:
            found, done = (sorted(map(tuple, database.execute(rows))) for rows in (
                "SELECT item, text FROM aside", "SELECT id, title || char(10) || result FROM tasks WHERE state='done'"))
        self.assertGreater(len(done), 5)
        self.assertEqual(done, found)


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
