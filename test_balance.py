"""Run: python3 -m unittest test_balance"""
import unittest

from assign import assign
from balance import balance

n = lambda i, parent=None, target=None: {"id": i, "parent_id": parent, "name": i, "target": target, "ongoing": False}
TREE = {"rest_id": "rest", "day_job_id": "job", "offline_id": "home", "nodes": [
    n("job"), n("home", None, 50), n("fun", None, 50), n("rest", "home", 30), n("friends", "home", 60), n("exercise", "home", 40),
    n("matt", "friends"), n("colin", "friends"), n("kevin", "friends"), n("hobbies", "fun", 100), n("ha", "hobbies"), n("go", "hobbies"), n("rag", "hobbies")]}
had = lambda i, m: {"day": "2026-12-20", "start": "x", "minutes": m, "todoist_id": i, "status": "assigned", "by": None}
blank = lambda m: {"day": "2026-12-20", "start": "x", "minutes": m, "todoist_id": None, "status": "unknown", "by": None}


def look(*rows):
    b = balance(list(rows), TREE)
    return {l["id"]: l for l in b["layers"]}, {c["id"]: c["status"] for l in b["layers"] for c in l["children"]}, b


class BalanceTest(unittest.TestCase):
    def test_one_hobby_is_only_a_problem_inside_hobbies(self):
        layers, s, _ = look(had("ha", 500), had("matt", 300), had("exercise", 200), had("rest", 430))
        self.assertEqual((s["fun"], s["home"], s["rest"]), ("about right",) * 3)
        self.assertEqual((layers["hobbies"]["lopsided"], layers["everything else" if "everything else" in layers else "projects"]["lopsided"]), ("ha", None))

    def test_one_friend_makes_friends_right_but_lopsided(self):
        layers, s, _ = look(had("matt", 300), had("exercise", 200))
        self.assertEqual((s["friends"], layers["friends"]["lopsided"]), ("about right", "matt"))

    def test_rest_is_a_share_of_all_free_time(self):
        self.assertEqual(look(had("rest", 60), had("ha", 940))[1]["rest"], "under")
        self.assertEqual(look(had("rest", 700), had("ha", 300))[1]["rest"], "over")

    def test_the_day_job_is_not_free_time(self):
        _, s, b = look(had("job", 5000), had("rest", 300), had("ha", 700))
        self.assertEqual((s["rest"], b["day_job_minutes"]), ("about right", 5000))

    def test_no_verdict_the_blanks_could_overturn(self):
        self.assertEqual(look(had("ha", 500), blank(500))[1]["rest"], "not known")
        self.assertEqual(look(had("ha", 950), blank(50))[1]["rest"], "under")

    def test_a_blank_at_home_was_never_computer_work(self):
        _, s, _ = look(had("ha", 200), had("home", 600), blank(500))
        self.assertEqual((s["fun"], s["friends"]), ("under", "not known"))
        self.assertEqual(look(had("ha", 200), had("home", 600), {**blank(500), "by": {"site": "a.com"}})[1]["fun"], "not known")

    def test_ids_decide_and_a_gap_names_what_needs_a_link(self):
        sheet = {"day": "2026-12-20", "blocks": [
            {"start": "a", "kind": "computer", "minutes": 60, "place": None, "sport": None, "workspaces": [{"thing_id": 1, "name": "x", "minutes": 40}], "sites": [{"site": "a.com", "minutes": 20}]},
            {"start": "b", "kind": "exercise", "minutes": 30, "place": None, "sport": "Ride", "workspaces": [], "sites": []},
            {"start": "c", "kind": "dinner", "minutes": 50, "place": None, "sport": None, "workspaces": [], "sites": []}]}
        rows = assign([sheet], [{"thing_id": 1, "todoist_id": "ha"}, {"sport": "Ride", "todoist_id": "exercise"}], TREE)
        self.assertEqual([(r["minutes"], r["status"], r["todoist_id"]) for r in rows],
                         [(40, "assigned", "ha"), (20, "unknown", None), (30, "assigned", "exercise"), (50, "outside", None)])
        self.assertEqual(balance(rows, TREE)["needs_a_link"], [{"by": {"site": "a.com"}, "minutes": 20}])

    def test_a_friend_he_wrote_to_counts_once_a_day_and_what_he_said_counts_as_he_said(self):
        mail = {"day": "2026-12-22", "start": "x", "minutes": 5, "todoist_id": "matt", "by": {"gmail": "1a"}}
        told = {"day": "2026-12-22", "blocks": [{"start": "a", "kind": "told", "minutes": 90, "told": {"todoist_id": "colin", "kind": "rest"}}]}
        rows = assign([told], [], TREE, [mail, {**mail, "by": {"gmail": "2b"}}])
        self.assertEqual([(r["todoist_id"], r["project_id"], r["minutes"], r["kind"]) for r in rows], [("colin", "home", 90, "rest"), ("matt", "home", 5, "work")])

    def test_rest_adds_up_on_its_own_but_keeps_its_project(self):
        told = lambda i: {"day": "2026-12-22", "blocks": [{"start": "a", "kind": "told", "minutes": 90, "told": {"todoist_id": i, "kind": "rest"}}]}
        self.assertEqual([(r["project_id"], r["branch_ids"]) for r in assign([told("rest"), told("matt")], [], TREE)],
                         [("home", ["rest"]), ("home", ["matt", "friends", "home"])])


if __name__ == "__main__":
    unittest.main()
