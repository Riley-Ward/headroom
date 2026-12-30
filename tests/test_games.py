import os
import tempfile
import unittest
from unittest import mock
from app import games
from app.winapi import Proc

LIB = "c:\\steam\\steamapps\\common\\"
PATHS = {1000: LIB + "Portal\\portal.exe", 1001: LIB + "Portal\\CrashHandler.exe", 1002: "C:\\x\\brave.exe",
         1003: "C:\\odd\\mygame.exe", 1004: "C:\\Riot Games\\League of Legends\\LeagueClientUx.exe",
         1005: LIB + "Crash Bandicoot\\CrashBandicoot.exe", 1006: LIB + "Slay the Spire\\SlayTheSpire.exe",
         1007: LIB + "wallpaper_engine\\bin\\webwallpaper32.exe", 1008: "D:\\Epic\\dg\\Binaries\\Win64\\DG.exe",
         1009: LIB + "RPG\\Game.exe", 1010: LIB + "RPG\\Game.exe"}


def proc(pid, created=1):
    return Proc(pid, PATHS[pid].rsplit("\\", 1)[1], 0, created, 0, 0, None)


class Find(unittest.TestCase):
    def setUp(self):
        self.f = games.Finder(PATHS.get)
        self.f.libs, self.f.known = [LIB, "c:\\riot games\\"], {PATHS[1004].lower()}
        self.procs = {p: proc(p) for p in PATHS}

    def pid(self, load, vram=None, fg=0, covers=False, now=0):
        p = self.f.find(self.procs, load, vram or {}, fg, covers, now)
        return p.pid if p else None

    def test_library_game(self):
        self.assertIsNone(self.pid({1000: 0.5}, {1000: 5e7}))
        self.assertEqual(self.pid({1000: 40}), 1000)
        self.assertEqual(self.pid({}), 1000)                             # stays with it while it loads
        self.assertEqual(self.f.title(self.procs[1000]), "Portal")
        self.procs[1000] = proc(1000, created=2)                         # same number, another program
        self.assertIsNone(self.pid({}))

    def test_helpers_and_launchers(self):
        self.assertIsNone(self.pid({1001: 50, 1002: 90, 1004: 50}, {1002: 2e9}, 1002, True))
        self.assertEqual(self.pid({1005: 50}), 1005)                     # "Crash" in a name is not a crash handler

    def test_unknown_full_screen_program(self):
        a = ({1003: 80}, {1003: 2e9}, 1003, True)
        self.assertIsNone(self.pid(*a, now=0))
        self.assertIsNone(self.pid(*a, now=5))
        self.assertEqual(self.pid(*a, now=9), 1003)

    def test_unknown_game_on_built_in_graphics(self):
        a = (self.procs, {1003: 90}, {1003: 1.3e8}, 1003, True)         # hardly any memory is the graphics' own
        self.assertEqual([getattr(self.f.find(*a, t, {1003: 9e8}), "pid", None) for t in (0, 9)], [None, 1003])
        self.f.current = None
        self.assertEqual([self.f.find(*a, t, {1003: 2e8}) for t in (20, 29)], [None, None])

    def test_what_a_name_gives_away(self):
        listed = lambda path: self.f.listed(Proc(self.at(path), path.rsplit("\\", 1)[1], 0, 1, 0, 0, None))
        for path in (LIB + "Totally Reliable\\TotallyReliableDeliveryService.exe", LIB + "SlayTheSpire\\jre\\bin\\javaw.exe",
                     "C:\\Users\\u\\AppData\\Roaming\\PrismLauncher\\java\\bin\\javaw.exe", "C:\\Users\\u\\.minecraft\\bin\\java.exe"):
            self.assertTrue(listed(path), path)
        for path in (LIB + "X\\CrashReporter.exe", LIB + "X\\BugReport.exe", LIB + "X\\ErrorHandler.exe", LIB + "X\\GameLauncher.exe",
                     "C:\\Program Files\\Java\\bin\\javaw.exe", LIB + "RobloxStudioBeta.exe"):
            self.assertFalse(listed(path), path)

    def at(self, path):
        PATHS[pid := 5000 + len(PATHS)] = path
        self.addCleanup(PATHS.pop, pid)
        return pid

    def test_a_named_game_that_closed_does_not_come_back_over_the_next(self):
        self.assertEqual(self.pid({1000: 40}), 1000)
        self.f.always, self.f.wanted = {"mygame"}, "mygame"
        self.assertEqual(self.pid({1000: 40, 1003: 30}), 1003)
        gone = self.procs.pop(1003)                     # closed within the same second
        self.assertEqual(self.pid({1005: 60}, fg=1005), 1005)
        self.procs[1003] = gone                         # open again, in the background
        self.assertEqual(self.pid({1005: 60, 1003: 5}, fg=1005), 1005)

    def test_odd_entries_of_launchers(self):
        with tempfile.TemporaryDirectory() as d:
            folder = os.path.join(d, "Epic", "EpicGamesLauncher", "Data", "Manifests")
            os.makedirs(folder)
            for i, text in enumerate(('{"InstallLocation": 5, "DisplayName": 7}', '{"InstallLocation": "D:\\\\Epic\\\\Real", "DisplayName": "Real"}', "[]", "{")):
                with open(os.path.join(folder, "%d.item" % i), "w", encoding="utf-8") as f:
                    f.write(text)
            env = {"PROGRAMDATA": d, "ProgramFiles": "E:\\Programs", "ProgramFiles(x86)": "E:\\Programs (x86)", "LOCALAPPDATA": "E:\\Local"}
            with mock.patch.dict(os.environ, env), mock.patch.object(games, "_installed", lambda: {"E:\\Programs\\": "Some Game", "E:\\Riot\\X": "X"}):
                dirs, names = games._libraries()
        self.assertEqual((names.get("d:\\epic\\real\\"), names.get("e:\\local\\roblox\\versions\\"), names.get("e:\\riot\\x\\")), ("Real", "Roblox", "X"))
        self.assertNotIn("e:\\programs\\", dirs)       # it would make every program a game
        self.assertIn("e:\\programs\\rockstar games\\", dirs)

    def test_the_named_game_replaces_the_wrong_one(self):
        self.assertEqual(self.pid({1000: 40}), 1000)
        self.f.always, self.f.wanted = {"mygame"}, "mygame"
        self.assertEqual(self.pid({1000: 40, 1003: 30}), 1003)
        self.assertEqual(self.pid({1000: 90, 1003: 1}), 1003)            # and stays

    def test_a_named_program_without_load_is_not_in_the_way(self):
        self.f.always, self.f.wanted = {"brave"}, "brave"                # named by mistake, or only its launcher is open
        a = ({1003: 80}, {1003: 2e9, 1002: 1.5e8}, 1003, True)
        self.assertEqual([self.pid(*a, now=t) for t in (0, 8, 9, 60)], [None, 1003, 1003, 1003])
        self.assertEqual(self.pid({1003: 80, 1002: 9}, {1003: 2e9}, 1003, True, now=61), 1002)       # now it is one
        self.assertEqual(self.pid({1003: 80, 1002: 9}, {1003: 2e9}, 1002, now=62), 1002)
        self.assertIsNone(self.f.wanted)

    def test_the_game_in_front_replaces_one_left_open(self):
        a = ({1006: 4, 1000: 97}, {1006: 5e8, 1000: 8e9}, 1000, True)
        self.assertEqual(self.pid({1006: 4}, fg=1006), 1006)
        self.assertEqual([self.pid(*a, now=t) for t in (0, 5)], [1006, 1006])         # a glance is not a change
        self.assertEqual(self.pid({1006: 40, 1000: 3}, fg=1006, now=7), 1006)
        self.assertEqual([self.pid(*a, now=t) for t in (8, 15, 16)], [1006, 1006, 1000])
        self.assertEqual(self.pid(*a, now=90), 1000)

    def test_what_does_not_replace_an_open_game(self):
        self.assertEqual(self.pid({1000: 40}, fg=1000), 1000)
        tool = ({1000: 40, 1006: 5}, {1006: 5e8}, 1006, False)                        # a small window, little load
        video = ({1000: 40, 1002: 60}, {1002: 2e9}, 1002, True)                       # a browser
        other = ({1000: 40, 1003: 60}, {1003: 2e9}, 1003, True)                       # full screen, but unknown
        for what, end in ((tool, 1000), (video, 1000), (other, 1003)):
            self.assertEqual([self.pid(*what, now=t) for t in (100, 129)], [1000, 1000])
            self.assertEqual(self.pid(*what, now=130), end)

    def test_wallpapers_from_steam_are_no_game(self):
        self.assertIsNone(self.pid({1007: 30}, {1007: 9e8}))

    def test_window_and_drawing_in_two_processes(self):
        self.assertEqual(self.pid({1010: 35}, fg=1009), 1010)
        self.assertTrue(self.f.same(self.procs[1009], self.procs[1010]))
        self.assertFalse(self.f.same(self.procs[1000], self.procs[1010]))
        self.assertEqual(self.pid({1010: 35, 1000: 2}, fg=1009, covers=True, now=99), 1010)

    def test_titles(self):
        self.f.names = {"d:\\epic\\dg\\": "Death's Gambit"}
        self.assertEqual(self.f.title(self.procs[1008]), "Death's Gambit")
        self.assertEqual(self.f.title(self.procs[1003]), "mygame")

    def test_folders_on_every_drive(self):
        real = games.winapi.fixed_drives
        self.addCleanup(setattr, games.winapi, "fixed_drives", real)
        games.winapi.fixed_drives = lambda: ["C:\\", "D:\\"]
        dirs, names = games._libraries()
        for d in ("c:\\xboxgames\\", "d:\\xboxgames\\", "d:\\riot games\\"):
            self.assertIn(d, dirs)
        self.assertFalse([d for d in list(dirs) + list(names) if len(d) < 4 or not d.endswith("\\")])    # never a whole drive
        self.assertIn("C:\\", real())

    def test_the_users_word_wins(self):
        self.f.never = {"portal"}
        self.assertIsNone(self.pid({1000: 40}))
        self.f.always = {"brave"}
        self.assertEqual(self.pid({1002: 40}), 1002)


if __name__ == "__main__":
    unittest.main()
