"""Finding the game among made-up programs, and the places in which the launchers keep theirs."""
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

    def test_a_launcher_entry_never_covers_the_whole_pc(self):
        """Anybody on the PC can write Epic's list, and a folder like C:\\Users in it would make every program in there a game."""
        env = {"PROGRAMDATA": "C:\\NoSuchFolder", "ProgramFiles": "C:\\Program Files", "ProgramFiles(x86)": "C:\\Program Files (x86)",
               "SystemRoot": "C:\\Windows", "USERPROFILE": "C:\\Users\\Someone", "LOCALAPPDATA": "C:\\Users\\Someone\\AppData\\Local"}
        for d in ("C:\\", "C:\\\\", "D:\\.", "C:\\Users\\..", "C:/Users/", "C:\\Users\\Someone", "C:\\Windows", "C:\\NoSuchFolder\\", "C:\\Program Files", ".", ""):
            with self.subTest(d), mock.patch.dict(os.environ, env), mock.patch.object(games, "_installed", lambda: {d: "X", "D:\\Game": "Mine"}):
                dirs, names = games._libraries()
                self.assertEqual((sorted(names.values()), names.get("d:\\game\\")), (["Mine", "Roblox"], "Mine"))
                self.assertFalse([x for x in dirs if "c:\\windows\\".startswith(x) or "c:\\users\\someone\\".startswith(x)])

    def test_a_game_that_closed_its_window_is_over_until_it_is_back(self):
        self.assertEqual(self.pid({1000: 90}, {1000: 3e9}, fg=1000, covers=True), 1000)
        self.f.end(self.procs[1000])
        for now in (1, 50):                             # still in memory, and nothing else to take its place
            self.assertIsNone(self.pid({1000: 0}, {1000: 9e8}, now=now))
        self.assertEqual(self.pid({1000: 0}, {1000: 9e8}, fg=1000, now=51), 1000)       # at once, before it draws again
        self.f.end(self.procs[1000])
        self.assertIsNone(self.pid({}, {1000: 9e8}))
        self.f.configure((), (), "Portal")             # the user says that it is a game
        self.assertEqual(self.pid({}, {1000: 9e8}), 1000)
        self.f.end(self.procs[1000])
        self.procs[1000] = proc(1000, created=2)        # started again
        self.assertEqual(self.pid({1000: 60}, {1000: 3e9}, fg=1000), 1000)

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


STEAM = "c:\\steam\\steamapps\\common\\"
EPIC = "c:\\epic games\\"
BNET = "c:\\battle.net\\"
EA = "c:\\ea games\\"
UBI = "c:\\ubisoft\\"
GOG = "c:\\gog games\\"
RIOT = "c:\\riot games\\"
XBOX = "c:\\xboxgames\\"
HOYO = "c:\\hoyoplay\\games\\"
GAMES = "c:\\games\\"

# (path, is it a game?). What counts is the program's name; many of the folders are only examples.
CASES = [
    # Steam
    (STEAM + "Counter-Strike Global Offensive\\game\\bin\\win64\\cs2.exe", True),
    (STEAM + "dota 2 beta\\game\\bin\\win64\\dota2.exe", True),
    (STEAM + "Deadlock\\game\\bin\\win64\\project8.exe", True),
    (STEAM + "Team Fortress 2\\tf_win64.exe", True),
    (STEAM + "Left 4 Dead 2\\left4dead2.exe", True),
    (STEAM + "ELDEN RING\\Game\\eldenring.exe", True),
    (STEAM + "Sekiro\\sekiro.exe", True),
    (STEAM + "DARK SOULS III\\Game\\DarkSoulsIII.exe", True),
    (STEAM + "ARMORED CORE VI\\Game\\armoredcore6.exe", True),
    (STEAM + "BlackMythWukong\\b1\\Binaries\\Win64\\b1-win64-shipping.exe", True),
    (STEAM + "Helldivers 2\\bin\\helldivers2.exe", True),
    (STEAM + "GodOfWar\\GoW.exe", True),
    (STEAM + "Ghost of Tsushima DIRECTOR'S CUT\\GhostOfTsushima.exe", True),
    (STEAM + "Horizon Forbidden West Complete Edition\\HorizonForbiddenWest.exe", True),
    (STEAM + "The Last of Us Part I\\tlou-i.exe", True),
    (STEAM + "SILENT HILL 2\\SHProto\\Binaries\\Win64\\SHProto-Win64-Shipping.exe", True),
    (STEAM + "Dead by Daylight\\DeadByDaylight\\Binaries\\Win64\\DeadByDaylight-Win64-Shipping.exe", True),
    (STEAM + "Arc Raiders\\PioneerGame\\Binaries\\Win64\\PioneerGame.exe", True),
    (STEAM + "THE FINALS\\Discovery\\Binaries\\Win64\\discovery.exe", True),
    (STEAM + "MarvelRivals\\MarvelGame\\Binaries\\Win64\\Marvel.exe", True),
    (STEAM + "MarvelRivals\\Marvel\\Binaries\\Win64\\Marvel-Win64-Shipping.exe", True),
    (STEAM + "MonsterHunterWilds\\MonsterHunterWilds.exe", True),
    (STEAM + "PUBG\\TslGame\\Binaries\\Win64\\TslGame.exe", True),
    (STEAM + "Rust\\RustClient.exe", True),
    (STEAM + "Warframe\\Warframe.x64.exe", True),
    (STEAM + "Destiny 2\\destiny2.exe", True),
    (STEAM + "Path of Exile\\PathOfExileSteam.exe", True),
    (STEAM + "Path of Exile 2\\PathOfExile.exe", True),
    (STEAM + "War Thunder\\win64\\aces.exe", True),
    (STEAM + "World of Tanks\\WorldOfTanks.exe", True),
    (STEAM + "FINAL FANTASY XIV Online\\game\\ffxiv_dx11.exe", True),
    (STEAM + "Guild Wars 2\\Gw2-64.exe", True),
    (STEAM + "Zenimax Online\\The Elder Scrolls Online\\game\\client\\eso64.exe", True),
    (STEAM + "Deep Rock Galactic\\FSD.exe", True),
    (STEAM + "Satisfactory\\FactoryGameSteam.exe", True),
    (STEAM + "Cities Skylines II\\Cities2.exe", True),
    (STEAM + "XCOM 2\\Binaries\\Win64\\XCom2.exe", True),
    (STEAM + "Valheim\\valheim.exe", True),
    (STEAM + "Subnautica\\Subnautica.exe", True),
    (STEAM + "Hades\\x64\\Hades.exe", True),
    (STEAM + "Hades II\\Ship\\Hades2.exe", True),
    (STEAM + "Balatro\\Balatro.exe", True),
    (STEAM + "Phasmophobia\\Phasmophobia.exe", True),
    (STEAM + "Cuphead\\Cuphead.exe", True),
    (STEAM + "Outer Wilds\\OuterWilds.exe", True),
    (STEAM + "Slay the Spire\\SlayTheSpire.exe", True),
    (STEAM + "Valley\\Valley.exe", True),
    (STEAM + "Stardew Valley\\Stardew Valley.exe", True),
    (STEAM + "Monument Valley\\Monument Valley.exe", True),
    (STEAM + "Neon White\\Neon White.exe", True),
    (STEAM + "Heavenly Bodies\\Heavenly Bodies.exe", True),
    (STEAM + "Agent A\\AgentA.exe", True),
    (STEAM + "Hollow Knight\\hollow_knight.exe", True),
    (STEAM + "Hollow Knight Silksong\\Hollow Knight Silksong.exe", True),
    (STEAM + "Terraria\\Terraria.exe", True),
    (STEAM + "S.T.A.L.K.E.R. 2 Heart of Chornobyl\\Stalker2\\Binaries\\Win64\\Stalker2-Win64-Shipping.exe", True),
    (STEAM + "Space Marine 2\\client_pc\\root\\bin\\pc\\Warhammer 40000 Space Marine 2 - Retail.exe", True),
    (STEAM + "Expedition 33\\Sandfall\\Binaries\\Win64\\Sandfall-Win64-Shipping.exe", True),
    (STEAM + "Delta Force\\DeltaForce\\Binaries\\Win64\\DeltaForceClient-Win64-Shipping.exe", True),
    (STEAM + "Hellblade\\HellbladeGame\\Binaries\\Win64\\HellbladeGame-Win64-Shipping.exe", True),
    (STEAM + "P5R\\P5R.exe", True),
    (STEAM + "No Man's Sky\\Binaries\\NMS.exe", True),
    (STEAM + "Skyrim Special Edition\\SkyrimSE.exe", True),
    (STEAM + "Fallout 4\\Fallout4.exe", True),
    (STEAM + "KingdomComeDeliverance2\\Bin\\Win64MasterMasterSteamPGO\\KingdomCome.exe", True),
    (STEAM + "GarrysMod\\gmod.exe", True),
    (STEAM + "Factorio\\bin\\x64\\factorio.exe", True),
    (STEAM + "RimWorld\\RimWorldWin64.exe", True),
    (GAMES + "EFT\\EscapefromTarkov.exe", True),
    (GAMES + "osu!\\osu!.exe", True),
    (GAMES + "Roblox\\RobloxPlayerBeta.exe", True),
    # Epic & HoYoPlay
    (EPIC + "Fortnite\\FortniteGame\\Binaries\\Win64\\FortniteClient-Win64-Shipping.exe", True),
    (EPIC + "RocketLeague\\Binaries\\Win64\\RocketLeague.exe", True),
    (EPIC + "AlanWake2\\AlanWake2.exe", True),
    (EPIC + "FallGuys\\FallGuys_client_game.exe", True),
    (EPIC + "GTAV\\GTA5.exe", True),
    (EPIC + "GTAVEnhanced\\GTA5_Enhanced.exe", True),
    (EPIC + "RedDeadRedemption2\\RDR2.exe", True),
    (EPIC + "Borderlands3\\OakGame\\Binaries\\Win64\\Borderlands3.exe", True),
    (EPIC + "HITMAN3\\Retail\\HITMAN3.exe", True),
    (EPIC + "DeathStranding\\DeathStranding.exe", True),
    (HOYO + "Genshin Impact Game\\GenshinImpact.exe", True),
    (HOYO + "Star Rail Games\\StarRail.exe", True),
    (HOYO + "ZenlessZoneZero Game\\ZenlessZoneZero.exe", True),
    # Battle.net
    (BNET + "World of Warcraft\\_retail_\\Wow.exe", True),
    (BNET + "World of Warcraft\\_classic_\\WowClassic.exe", True),
    (BNET + "Diablo IV\\Diablo IV.exe", True),
    (BNET + "Diablo III\\x64\\Diablo III64.exe", True),
    (BNET + "Diablo II Resurrected\\D2R.exe", True),
    (BNET + "StarCraft II\\Versions\\Base\\SC2.exe", True),
    (BNET + "Hearthstone\\Hearthstone.exe", True),
    (BNET + "Heroes of the Storm\\Support64\\HeroesSwitcher_x64.exe", True),
    (BNET + "Warcraft III\\_retail_\\x86_64\\Warcraft III.exe", True),
    (BNET + "Call of Duty\\_retail_\\cod.exe", True),
    # EA
    (EA + "EA SPORTS FC 25\\FC25.exe", True),
    (EA + "Battlefield 2042\\BF2042.exe", True),
    (EA + "Apex\\r5apex.exe", True),
    (EA + "Apex\\r5apex_dx12.exe", True),
    (EA + "Jedi Survivor\\SwGame\\Binaries\\Win64\\JediSurvivor.exe", True),
    (EA + "The Sims 4\\Game\\Bin\\TS4_x64.exe", True),
    (EA + "It Takes Two\\Nuts\\Binaries\\Win64\\ItTakesTwo.exe", True),
    (EA + "Dead Space\\Dead Space.exe", True),
    (EA + "Mass Effect Legendary Edition\\Game\\ME1\\Binaries\\Win64\\MassEffect1.exe", True),
    (EA + "F1 24\\F1_24.exe", True),
    (EA + "Excalibur\\NeedForSpeedUnbound.exe", True),
    # Ubisoft
    (UBI + "Assassin's Creed Mirage\\ACMirage.exe", True),
    (UBI + "Assassin's Creed Shadows\\ACShadows.exe", True),
    (UBI + "Assassin's Creed Valhalla\\ACValhalla.exe", True),
    (UBI + "Tom Clancy's Rainbow Six Siege\\RainbowSix.exe", True),
    (UBI + "Tom Clancy's Rainbow Six Siege\\RainbowSix_Vulkan.exe", True),
    (UBI + "Far Cry 6\\bin\\FarCry6.exe", True),
    (UBI + "For Honor\\forhonor.exe", True),
    (UBI + "Tom Clancy's The Division 2\\TheDivision2.exe", True),
    (UBI + "Anno 1800\\Bin\\Win64\\Anno1800.exe", True),
    (UBI + "Ghost Recon Breakpoint\\GRB.exe", True),
    (UBI + "Watch Dogs Legion\\bin\\WatchDogsLegion.exe", True),
    (UBI + "Star Wars Outlaws\\Outlaws_Plus.exe", True),
    (UBI + "The Crew Motorfest\\TheCrewMotorfest.exe", True),
    (UBI + "Trackmania\\Trackmania.exe", True),
    # GOG
    (GOG + "The Witcher 3 Wild Hunt GOTY\\bin\\x64_dx12\\witcher3.exe", True),
    (GOG + "Cyberpunk 2077\\bin\\x64\\Cyberpunk2077.exe", True),
    (GOG + "Baldur's Gate 3\\bin\\bg3.exe", True),
    (GOG + "Baldur's Gate 3\\bin\\bg3_dx11.exe", True),
    (GOG + "Divinity Original Sin 2\\DefEd\\bin\\EoCApp.exe", True),
    (GOG + "Disco Elysium\\disco.exe", True),
    (GOG + "Control\\Control.exe", True),
    # Riot
    (RIOT + "League of Legends\\Game\\League of Legends.exe", True),
    (RIOT + "VALORANT\\live\\ShooterGame\\Binaries\\Win64\\VALORANT-Win64-Shipping.exe", True),
    (RIOT + "LoR\\live\\Game\\LoR.exe", True),
    # Xbox app
    (XBOX + "Forza Horizon 5\\Content\\ForzaHorizon5.exe", True),
    (XBOX + "Halo Infinite\\Content\\HaloInfinite.exe", True),
    (XBOX + "Starfield\\Content\\Starfield.exe", True),
    (XBOX + "Microsoft Flight Simulator\\Content\\FlightSimulator.exe", True),
    (XBOX + "Sea of Thieves\\Content\\Athena\\Binaries\\Win64\\SoTGame.exe", True),
    (XBOX + "Indiana Jones\\Content\\TheGreatCircle.exe", True),
    (XBOX + "DOOMEternal\\Content\\DOOMEternalx64vk.exe", True),
    (XBOX + "Age of Empires IV\\Content\\RelicCardinal.exe", True),
    (XBOX + "Gears 5\\Content\\Gears5.exe", True),
    (XBOX + "Minecraft for Windows\\Content\\Minecraft.Windows.exe", True),
    (XBOX + "Minecraft Dungeons\\Content\\dungeons.exe", True),
    (XBOX + "Minecraft Legends\\Content\\MCLG.exe", True),
    (XBOX + "Oblivion Remastered\\Content\\OblivionRemastered-WinGDK-Shipping.exe", True),
    # Emulators count as games
    (GAMES + "Dolphin\\Dolphin.exe", True),
    (GAMES + "Dolphin\\dolphin-emu.exe", True),
    (GAMES + "RPCS3\\rpcs3.exe", True),
    (GAMES + "yuzu\\yuzu.exe", True),
    (GAMES + "Ryujinx\\Ryujinx.exe", True),
    (GAMES + "PCSX2\\pcsx2-qt.exe", True),
    (GAMES + "PCSX2\\pcsx2.exe", True),
    (GAMES + "Cemu\\Cemu.exe", True),
    (GAMES + "PPSSPP\\PPSSPPWindows64.exe", True),
    (GAMES + "RetroArch\\retroarch.exe", True),
    (GAMES + "DuckStation\\duckstation-qt.exe", True),
    (GAMES + "xenia\\xenia.exe", True),
    (GAMES + "shadPS4\\shadps4.exe", True),
    (GAMES + "mGBA\\mgba.exe", True),
    (GAMES + "Citra\\citra-qt.exe", True),
    (GAMES + "melonDS\\melonDS.exe", True),
    (GAMES + "Azahar\\azahar.exe", True),
    # Non-games (even if placed inside a game library folder)
    (STEAM + "Godot Engine\\godot.windows.opt.tools.64.exe", False),
    (GAMES + "Godot\\godot.exe", False),
    (GAMES + "VMware\\vmware.exe", False),
    (GAMES + "VMware\\vmware-vmx.exe", False),
    (GAMES + "VirtualBox\\VirtualBoxVM.exe", False),
    (GAMES + "VirtualBox\\VirtualBox.exe", False),
    (GAMES + "HyperV\\vmconnect.exe", False),
    (GAMES + "QEMU\\qemu-system-x86_64.exe", False),
    (GAMES + "AnyDesk\\AnyDesk.exe", False),
    (GAMES + "TeamViewer\\TeamViewer.exe", False),
    (GAMES + "RustDesk\\rustdesk.exe", False),
    (GAMES + "NoMachine\\nxplayer.exe", False),
    (GAMES + "RealVNC\\vncviewer.exe", False),
    (GAMES + "TightVNC\\tvnviewer.exe", False),
    (GAMES + "Citrix\\wfica32.exe", False),
    (GAMES + "DCV\\dcvviewer.exe", False),
    (GAMES + "Horizon\\remotemks.exe", False),
    (GAMES + "PSRemotePlay\\RemotePlay.exe", False),
    (GAMES + "Chiaki\\chiaki.exe", False),
    (STEAM + "Steam Link\\SteamLink.exe", False),
    (GAMES + "Sunshine\\sunshine.exe", False),
    (GAMES + "Adobe\\Acrobat.exe", False),
    (GAMES + "Adobe\\AcroRd32.exe", False),
    (GAMES + "Figma\\Figma.exe", False),
    (GAMES + "SOLIDWORKS\\SLDWORKS.exe", False),
    (GAMES + "MATLAB\\bin\\matlab.exe", False),
    (GAMES + "AutoCAD\\acad.exe", False),
    (GAMES + "Revit\\Revit.exe", False),
    (GAMES + "Inventor\\inventor.exe", False),
    (GAMES + "Fusion\\Fusion360.exe", False),
    (GAMES + "Rhino\\Rhino.exe", False),
    (GAMES + "SketchUp\\SketchUp.exe", False),
    (GAMES + "FreeCAD\\FreeCAD.exe", False),
    (GAMES + "ZBrush\\ZBrush.exe", False),
    (GAMES + "Cinema 4D\\Cinema 4D.exe", False),
    (GAMES + "CATIA\\cnext.exe", False),
    (GAMES + "NX\\ugraf.exe", False),
    (GAMES + "Creo\\parametric.exe", False),
    (GAMES + "KiCad\\kicad.exe", False),
    (GAMES + "ParaView\\paraview.exe", False),
    (GAMES + "KeyShot\\keyshot.exe", False),
    (GAMES + "Lumion\\lumion.exe", False),
    (GAMES + "Twinmotion\\TwinmotionCookedEditor-Win64-Shipping.exe", False),
    (STEAM + "Substance 3D Painter\\Adobe Substance 3D Painter.exe", False),
    (GAMES + "Adobe\\Illustrator.exe", False),
    (GAMES + "Adobe\\InDesign.exe", False),
    (GAMES + "Affinity\\AffinityPhoto2.exe", False),
    (GAMES + "Affinity\\AffinityDesigner2.exe", False),
    (GAMES + "ClipStudio\\CLIPStudioPaint.exe", False),
    (GAMES + "Inkscape\\inkscape.exe", False),
    (STEAM + "Aseprite\\Aseprite.exe", False),
    (GAMES + "PaintDotNet\\paintdotnet.exe", False),
    (GAMES + "Kdenlive\\kdenlive.exe", False),
    (GAMES + "Shotcut\\shotcut.exe", False),
    (GAMES + "OpenShot\\openshot.exe", False),
    (GAMES + "HitFilm\\HitFilm.exe", False),
    (GAMES + "Filmora\\Wondershare Filmora.exe", False),
    (GAMES + "Camtasia\\CamtasiaStudio.exe", False),
    (GAMES + "Adobe\\Adobe Media Encoder.exe", False),
    (GAMES + "Topaz\\Topaz Video AI.exe", False),
    (GAMES + "Natron\\Natron.exe", False),
    (GAMES + "GameMaker\\GameMaker.exe", False),
    (STEAM + "Skyrim Special Edition\\CreationKit.exe", False),
    (STEAM + "SourceFilmmaker\\sfm.exe", False),
    (STEAM + "SourceSDK\\hammer.exe", False),
    (GAMES + "Defold\\Defold.exe", False),
    (GAMES + "Cocos\\CocosCreator.exe", False),
    (GAMES + "MPC-HC\\mpc-hc.exe", False),
    (GAMES + "MPC-BE\\mpc-be.exe", False),
    (GAMES + "SMPlayer\\smplayer.exe", False),
    (GAMES + "KMPlayer\\KMPlayer.exe", False),
    (GAMES + "WMP\\wmplayer.exe", False),
    (GAMES + "Stremio\\stremio.exe", False),
    (GAMES + "Jellyfin\\jellyfinmediaplayer.exe", False),
    (GAMES + "Jellyfin\\jellyfin-desktop.exe", False),
    (GAMES + "Plex\\PlexHTPC.exe", False),
    (GAMES + "Rainmeter\\Rainmeter.exe", False),
    (GAMES + "Sucrose\\Sucrose.exe", False),
    (GAMES + "DeskScapes\\DeskScapes.exe", False),
    (GAMES + "DesktopHut\\DesktopHut.exe", False),
    (GAMES + "TranslucentTB\\TranslucentTB.exe", False),
    (GAMES + "FurMark2\\FurMark_GUI.exe", False),
    (GAMES + "FurMark2\\furmark_vk.exe", False),
    (GAMES + "Kombustor\\msi_kombustor.exe", False),
    (STEAM + "3DMark\\dlc\\time-spy-test\\bin\\x64\\3DMarkTimeSpy.exe", False),
    (STEAM + "3DMark\\dlc\\fire-strike-test\\bin\\x64\\3DMarkICFWorkload.exe", False),
    (STEAM + "3DMark\\dlc\\speed-way-test\\bin\\x64\\3DMarkSpeedWay.exe", False),
    (STEAM + "3DMark\\dlc\\steel-nomad-test\\windows\\bin\\x64\\3DMarkSteelNomad.exe", False),
    (STEAM + "3DMark\\dlc\\port-royal-test\\bin\\x64\\3DMarkPortRoyal.exe", False),
    (STEAM + "3DMark\\dlc\\wild-life-test\\bin\\x64\\3DMarkWildLife.exe", False),
    (STEAM + "3DMark\\dlc\\night-raid-test\\bin\\x64\\3DMarkNightRaid.exe", False),
    (STEAM + "3DMark\\dlc\\solar-bay-test\\bin\\x64\\3DMarkSolarBay.exe", False),
    (STEAM + "3DMark\\dlc\\directx-raytracing-feature-test\\bin\\x64\\3DMarkDXRFeatureTest.exe", False),
    (GAMES + "GravityMark\\GravityMark.exe", False),
    (GAMES + "BasemarkGPU\\BasemarkGPU.exe", False),
    (GAMES + "Novabench\\novabench.exe", False),
    (GAMES + "Geekbench\\geekbench6.exe", False),
    (GAMES + "PassMark\\PerformanceTest.exe", False),
    (GAMES + "AIDA64\\aida64.exe", False),
    (GAMES + "HWiNFO\\HWiNFO64.exe", False),
    (GAMES + "GPU-Z\\GPU-Z.exe", False),
    (GAMES + "CPU-Z\\cpuz.exe", False),
    (GAMES + "MSIAfterburner\\MSIAfterburner.exe", False),
    (GAMES + "RTSS\\RTSS.exe", False),
    (GAMES + "CapFrameX\\CapFrameX.exe", False),
    (GAMES + "PresentMon\\PresentMon.exe", False),
    (GAMES + "AMD\\RadeonSoftware.exe", False),
    (GAMES + "AMD\\AMDRSServ.exe", False),
    (GAMES + "AMD\\amdow.exe", False),
    (GAMES + "SteelSeries\\SteelSeriesGG.exe", False),
    (GAMES + "SteelSeries\\SteelSeriesGGClient.exe", False),
    (GAMES + "NZXT\\NZXT CAM.exe", False),
    (GAMES + "Corsair\\iCUE.exe", False),
    (GAMES + "ASUS\\ArmouryCrate.exe", False),
    (GAMES + "GHelper\\G-Helper.exe", False),
    (GAMES + "Playnite\\Playnite.DesktopApp.exe", False),
    (GAMES + "Playnite\\Playnite.FullscreenApp.exe", False),
    (GAMES + "LaunchBox\\LaunchBox.exe", False),
    (GAMES + "LaunchBox\\BigBox.exe", False),
    (GAMES + "Heroic\\Heroic.exe", False),
    (GAMES + "SpecialK\\SKIF.exe", False),
    (GAMES + "Streamlabs\\Streamlabs Desktop.exe", False),
    (GAMES + "Streamlabs\\Streamlabs OBS.exe", False),
    (GAMES + "XSplit\\XSplit.Core.exe", False),
    (GAMES + "Bandicam\\bdcam.exe", False),
    (GAMES + "Fraps\\fraps.exe", False),
    (GAMES + "Medal\\Medal.exe", False),
    (GAMES + "ShareX\\ShareX.exe", False),
    (GAMES + "ScreenToGif\\ScreenToGif.exe", False),
    (GAMES + "NVIDIA Broadcast\\NVIDIA Broadcast.exe", False),
    # Benchmarks sharing a name with a game, plus launchers and helpers
    ("c:\\program files (x86)\\unigine\\valley benchmark 1.0\\bin\\valley.exe", False),
    (GAMES + "Valley Benchmark 1.0\\bin\\valley.exe", False),
    ("c:\\tools\\valley\\bin\\valley.exe", False),
    ("c:\\program files (x86)\\unigine\\heaven benchmark 4.0\\bin\\heaven.exe", False),
    ("c:\\programdata\\battle.net\\agent\\agent.9166\\agent.exe", False),
    ("c:\\program files\\windowsapps\\thebrowsercompany.arc_1.0_x64__abc\\arc.exe", False),
    ("c:\\program files (x86)\\minecraft launcher\\minecraft.exe", False),
    ("c:\\program files (x86)\\minecraft launcher\\minecraftlauncher.exe", False),
    (RIOT + "League of Legends\\LeagueClient.exe", False),
    (STEAM + "Skyrim Special Edition\\SkyrimSELauncher.exe", False),
    (STEAM + "Cyberpunk 2077\\REDprelauncher.exe", False),
    (STEAM + "MarvelRivals\\MarvelRivals_Launcher.exe", False),
    (XBOX + "Microsoft Flight Simulator\\Content\\gamelaunchhelper.exe", False),
    (GAMES + "shadPS4\\shadPS4QTLauncher.exe", False),
    (GAMES + "App\\SomeUpdater.exe", False),
]


class Table(unittest.TestCase):
    def setUp(self):
        self.paths = {2000 + i: path for i, (path, _) in enumerate(CASES)}
        self.f = games.Finder(self.paths.get)
        self.f.libs = [STEAM, EPIC, BNET, EA, UBI, GOG, RIOT, XBOX, HOYO, GAMES]
        self.f.known = {
            "c:\\program files (x86)\\unigine\\valley benchmark 1.0\\bin\\valley.exe",
            "c:\\tools\\valley\\bin\\valley.exe",
        }

    def test_table_of_games_and_other_programs(self):
        for i, (path, expected) in enumerate(CASES):
            pid = 2000 + i
            name = path.rsplit("\\", 1)[1]
            p = Proc(pid, name, 0, 1, 0, 0, None)
            self.assertEqual(self.f.listed(p), expected, path)
            if not expected and (games.stem(name).lower() in games.NOT_GAMES or games.stem(name).lower() == "valley"):
                self.f.current, self.f.since = None, {}
                self.assertIsNone(self.f.find({pid: p}, {pid: 90}, {pid: 2e9}, pid, True, 0), path)
                self.assertIsNone(self.f.find({pid: p}, {pid: 90}, {pid: 2e9}, pid, True, 9), path)

    def test_emulators_outside_game_folders_count_as_games(self):
        for i, exe in enumerate(("Dolphin.exe", "rpcs3.exe", "yuzu.exe", "pcsx2-qt.exe")):
            pid = 3000 + i
            self.paths[pid] = f"c:\\emulators\\{exe}"
            p = Proc(pid, exe, 0, 1, 0, 0, None)
            self.f.current, self.f.since = None, {}
            self.assertIsNone(self.f.find({pid: p}, {pid: 90}, {pid: 2e9}, pid, True, 0), exe)
            self.assertEqual(self.f.find({pid: p}, {pid: 90}, {pid: 2e9}, pid, True, 9), p, exe)

    def test_user_overrides_new_rules(self):
        p = Proc(4000, "godot.exe", 0, 1, 0, 0, None)
        self.paths[4000] = "c:\\tools\\godot.exe"
        self.f.always = {"godot"}
        self.assertTrue(self.f.listed(p))
        v = Proc(4001, "valley.exe", 0, 1, 0, 0, None)
        self.paths[4001] = "c:\\program files (x86)\\unigine\\valley benchmark 1.0\\bin\\valley.exe"
        self.f.always = {"valley"}
        self.assertTrue(self.f.listed(v))
        sv = Proc(4002, "Valley.exe", 0, 1, 0, 0, None)
        self.paths[4002] = STEAM + "Valley\\Valley.exe"
        self.f.always, self.f.never = set(), {"valley"}
        self.assertFalse(self.f.listed(sv))


if __name__ == "__main__":
    unittest.main()
