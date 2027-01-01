-- The Forever addon, run by run.lua. What its frames mean is checked by the Python half against protocol/forever_vectors.json and
-- against the addon itself (eqvoice-client/tests/test_forever_bridge.py); here: what it reads, when it paints, what it survives.

return function(_, sec, check, eq)
	local Stub = require("forever_stub")
	local game = { name = "Alice", realm = "Y'Shaarj", pos = { -10.1, -936.8, 0 }, facing = 2.8689 }
	local function boot(changes)
		local g = {}
		for k, v in pairs(game) do g[k] = v end
		for k, v in pairs(changes or {}) do g[k] = v end
		return Stub.Boot(g)
	end
	local function names(EV)
		local out = {}
		for n in pairs(EV.together) do table.insert(out, n) end
		table.sort(out)
		return table.concat(out, ",")
	end

	sec("forever: painting")
	do
		local EV = boot()
		Stub.Advance(0.2)
		eq(EV.strip.scale, 768 / 1440, "one unit is one pixel of the screen")
		eq(EV.strip.point[4], 24, "clear of the darkened edge")
		local screen = Stub.Screen()
		eq(#screen, 320, "every square is painted")
		eq(table.concat(screen, ",", 1, 8), "63,0,48,12,3,60,15,51", "the anchor")
		local c, p = EV.counter, Stub.paints
		Stub.Advance(0.8)
		eq(EV.counter, c, "nothing new, nothing painted")
		Stub.Advance(0.4)
		eq(EV.counter, c + 1, "but once a second it is")
		check(Stub.paints - p < 20, "and only the squares that changed")
		Stub.game.pos = { -11, -936.8, 0 }
		Stub.Advance(0.15)
		eq(EV.counter, c + 2, "a step is painted at once")
		Stub.game.pos = nil
		eq(EV.Read(Stub.now).flags, 2, "no position known, and it says so")
		Stub.game.facing = Stub.SECRET
		eq(EV.Read(Stub.now).flags, 0, "a secret facing is no facing")
	end

	sec("forever: who shares your instance")
	do
		local EV = boot({ party = { "Bobby", { "Carol", "Y'Shaarj" }, { "Dave", "Elsewhere" } } })
		Stub.Advance(2)
		eq(names(EV), "", "in the open world distance decides, also for your party")
		Stub.game.instance = "party"
		Stub.Advance(0.2)
		eq(names(EV), "Bobby,Carol", "in a dungeon: your party, without the player of another realm")
		eq(EV.Read(Stub.now).flags, 4, "an instance, no position, no facing")
		Stub.game.party[1] = Stub.SECRET
		Stub.Advance(1.2)
		eq(names(EV), "Bobby,Carol", "a name that is withheld for a while is not forgotten")
		Stub.game.party = { "Carol" }
		Stub.Advance(1.2)
		eq(names(EV), "Carol", "someone who leaves the group is")
		Stub.game.instance = nil
		Stub.Advance(0.2)
		eq(names(EV), "", "outside again")

		local raid = {}
		for i = 1, 39 do raid[i] = "Raider" .. string.char(96 + math.ceil(i / 26), 97 + i % 26) end
		raid[40] = "Alice"
		EV = boot({ raid = raid, instance = "raid" })
		Stub.Advance(0.2)
		local n = 0
		for _ in pairs(EV.together) do n = n + 1 end
		eq(n, 39, "a whole raid of forty, every subgroup, without yourself")
	end

	sec("forever: battleground")
	do
		local EV = boot({ raid = { "Alice", "Bobby" }, instance = "pvp", scores = { "Alice", "Bobby", "Grom", "Thrall-YShaarj", "Jaina-Elsewhere" } })
		Stub.Advance(0.2)
		eq(Stub.asked, 1, "the scoreboard is asked for")
		eq(names(EV), "Bobby", "your own raid before it arrives")
		Stub.Fire("UPDATE_BATTLEFIELD_SCORE")
		eq(names(EV), "Bobby,Grom,Thrall", "both factions")
		Stub.game.scores = { "Alice", Stub.SECRET }
		Stub.Fire("UPDATE_BATTLEFIELD_SCORE")
		eq(names(EV), "Bobby,Grom,Thrall", "a scoreboard that hides a faction, or a name, takes nobody away")
		Stub.Advance(10.2)
		eq(Stub.asked, 2, "asked again every ten seconds")
		Stub.game.instance = nil
		Stub.Advance(0.2)
		eq(names(EV), "", "over")
	end

	sec("forever: functions that raise or are missing")
	do
		local EV = boot({ instance = "pvp", scores = { "Grom" } })
		_G.C_PvP = { GetScoreInfo = function() error("boom") end }
		Stub.Fire("UPDATE_BATTLEFIELD_SCORE")
		for _, f in ipairs({ "UnitPosition", "GetPlayerFacing", "GetNumGroupMembers", "IsInRaid" }) do _G[f] = function() error("boom") end end
		Stub.Advance(1.2)
		for _, f in ipairs({ "UnitPosition", "GetPlayerFacing", "GetNumGroupMembers", "IsInRaid", "IsInInstance", "C_PvP", "issecretvalue",
			"GetNumBattlefieldScores", "RequestBattlefieldScoreData", "GetPhysicalScreenSize" }) do _G[f] = nil end
		Stub.Fire("UPDATE_BATTLEFIELD_SCORE")
		Stub.Fire("UI_SCALE_CHANGED")
		Stub.Advance(1.2)
		eq(EV.Read(Stub.now).flags, 0, "nothing is known, and nothing breaks")
	end
end
