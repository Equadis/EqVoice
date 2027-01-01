-- EqVoice / Together.lua
-- The players who share a battleground or a dungeon with you. They are heard at full volume wherever they stand in it, so their
-- distance is not asked for: Lookup.lua reports them at 0 yards with the R_TOGETHER flag.
--
--   battleground    everyone on its scoreboard (both factions), and your own group
--   dungeon, raid   your own party or raid
--   anywhere else   nobody: distance decides, as it always did
--
-- A name here is only half of it: the hub joins two players when each of them reports the other, so a groupmate who is still
-- outside, or a player who has left the battleground, is not joined to you by your list alone. That is also why a name once seen on
-- the scoreboard is kept until you leave: its faction tabs hide half of the players from every addon while one is selected.

local OV = EqVoice
local Together = {}
OV.Together = Together

Together.SCORE_EVERY = 10       -- seconds between asking the server for the scoreboard
Together.GROUP_EVERY = 1

function Together.Reset()
	Together.names = {}           -- name -> true
	Together.place = nil          -- "battleground", "group" or nil
	Together.askedAt = -100
	Together.groupAt = -100
end
Together.Reset()

-- A call into the game that may be missing, or raise, on some client: its results, or nothing.
local function ask(fn, a)
	if type(fn) ~= "function" then return nil end
	local ok, r1, r2 = pcall(fn, a)
	if ok then return r1, r2 end
	return nil
end

function Together.Place()
	local inside, kind = ask(IsInInstance)
	if inside ~= 1 and inside ~= true then return nil end
	if kind == "pvp" then return "battleground" end
	if kind == "party" or kind == "raid" or kind == "arena" then return "group" end
	return nil
end

local function add(set, name)
	if type(name) == "string" and name ~= "" and name ~= OV.character then set[name] = true end
end

local function addGroup(set)
	local raid = tonumber(ask(GetNumRaidMembers)) or 0
	for i = 1, raid do add(set, (ask(GetRaidRosterInfo, i))) end
	if raid == 0 then
		for i = 1, 4 do add(set, (ask(UnitName, "party" .. i))) end
	end
end

function Together.Update(now)
	local place = Together.Place()
	if place ~= Together.place then
		Together.Reset()
		Together.place = place
	end
	if not place then return end
	if now - Together.groupAt >= Together.GROUP_EVERY then
		Together.groupAt = now
		if place == "group" then Together.names = {} end
		addGroup(Together.names)
	end
	if place == "battleground" and now - Together.askedAt >= Together.SCORE_EVERY then
		Together.askedAt = now
		ask(RequestBattlefieldScoreData)
	end
end

-- UPDATE_BATTLEFIELD_SCORE: the server answered.
function Together.OnScore()
	if Together.place ~= "battleground" then return end
	for i = 1, tonumber(ask(GetNumBattlefieldScores)) or 0 do add(Together.names, (ask(GetBattlefieldScore, i))) end
end
