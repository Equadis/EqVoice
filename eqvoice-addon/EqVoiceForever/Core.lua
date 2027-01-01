-- EqVoiceForever / Core.lua
-- On this client an addon can be told nothing from outside: no files, no DLLs. So it only tells. Ten times a second it reads where
-- you are, which way you face and who shares your battleground or dungeon, and paints that as a small strip of coloured squares at
-- the top of the screen, which the EqVoice program reads off the screen like a barcode.
--
-- In the open world the program sends your position to the players near you, and each side works out the distance. In a battleground
-- or a group instance positions are neither available nor needed: everyone named here is heard at full volume.

local _, EV = ...
local Frame = EV.Frame

EV.EVERY       = 0.1       -- seconds between looks
EV.AT_LEAST    = 1         -- a frame is painted this often even when nothing changed: that is how the program knows the game is alive
EV.PAGE_EVERY  = 0.2       -- a list of names that does not fit one frame: how long each part is shown (the program looks every 0.1 s)
EV.GROUP_EVERY = 1
EV.SCORE_EVERY = 10
EV.CELL        = 4         -- size of a square, in pixels of the screen
EV.INSET       = 24        -- the left edge of the screen is darkened by the game, which would change the colours

-- ------------------------------------------------------------------ reading

-- A value an addon may use, or nil: this client hides some values from addons at some times ("secret"), and even comparing one raises.
local function plain(v)
	if issecretvalue and issecretvalue(v) then return nil end
	return v
end

local function ask(fn, ...)
	if type(fn) ~= "function" then return nil end
	local ok, a, b, c, d = pcall(fn, ...)
	if not ok then return nil end
	return plain(a), plain(b), plain(c), plain(d)
end

local function number(v)
	return type(v) == "number" and v == v and v or nil
end

local function bare(realm)
	return (string.gsub(realm, "[ '%-]", ""))
end

-- Another player's name without their realm, or nil for a player of another realm: the voice server keeps realms apart.
local function localName(name, realm)
	if type(name) ~= "string" or name == "" then return nil end
	local short, suffix = string.match(name, "^([^%-]+)%-(.+)$")
	realm = suffix or realm
	if type(realm) == "string" and realm ~= "" and bare(realm) ~= bare(EV.realm) then return nil end
	return short or name
end

local function place()
	local inside, kind = ask(IsInInstance)
	if not inside then return nil end
	if kind == "pvp" then return "battleground" end
	if kind == "party" or kind == "raid" or kind == "arena" or kind == "scenario" then return "group" end
	return nil
end

local function add(name, realm)
	name = localName(name, realm)
	if name and name ~= EV.character then EV.together[name] = true end
end

local function readGroup()
	local raid = ask(IsInRaid)
	local size = number(ask(GetNumGroupMembers)) or 0
	if EV.place == "group" then
		-- a member whose name is being withheld keeps the place they had
		local known = true
		for i = 1, raid and size or size - 1 do
			if not ask(UnitName, (raid and "raid" or "party") .. i) then known = false end
		end
		if known then EV.together = {} end
	end
	for i = 1, raid and size or size - 1 do add(ask(UnitName, (raid and "raid" or "party") .. i)) end
end

-- The scoreboard lists both factions. Names are kept until you leave: its faction tabs hide half of them from addons while one is selected.
local function readScores()
	if EV.place ~= "battleground" then return end
	for i = 1, number(ask(GetNumBattlefieldScores)) or 0 do
		local info = ask(C_PvP and C_PvP.GetScoreInfo, i)
		if type(info) == "table" then add(plain(info.name)) end
	end
end

function EV.Reset()
	EV.place, EV.together = nil, {}
	EV.groupAt, EV.scoreAt = -100, -100
end

function EV.Read(now)
	local at = place()
	if at ~= EV.place then
		EV.Reset()
		EV.place = at
	end
	if at and now - EV.groupAt >= EV.GROUP_EVERY then
		EV.groupAt = now
		readGroup()
	end
	if at == "battleground" and now - EV.scoreAt >= EV.SCORE_EVERY then
		EV.scoreAt = now
		ask(RequestBattlefieldScoreData)
	end

	local state = { flags = 0, loginId = EV.loginId, character = EV.character, realm = EV.realm, names = {} }
	for name in pairs(EV.together) do table.insert(state.names, name) end
	table.sort(state.names)
	if at then
		state.flags = Frame.FLAG_INSTANCE
		return state
	end
	local north, west, _, map = ask(UnitPosition, "player")
	north, west, map = number(north), number(west), number(map)
	if north and west and map then
		state.flags = state.flags + Frame.FLAG_POSITION
		state.north, state.west, state.map = north, west, map
	end
	local facing = number(ask(GetPlayerFacing))
	if facing then
		state.flags = state.flags + Frame.FLAG_FACING
		state.facing = facing
	end
	return state
end

-- ----------------------------------------------------------------- painting

local LEVEL = { [0] = 0, 85 / 255, 170 / 255, 1 }

local function build()
	-- No parent: the strip stays when the interface is hidden (Alt+Z), so that the voices stay too.
	local f = CreateFrame("Frame")
	f:SetFrameStrata("TOOLTIP")
	f:SetSize(Frame.COLS * EV.CELL, Frame.ROWS * EV.CELL)
	EV.cells, EV.shown = {}, {}
	for i = 1, Frame.NCELLS do
		local t = f:CreateTexture(nil, "OVERLAY")
		t:SetSize(EV.CELL, EV.CELL)
		t:SetPoint("TOPLEFT", f, "TOPLEFT", (i - 1) % Frame.COLS * EV.CELL, -math.floor((i - 1) / Frame.COLS) * EV.CELL)
		EV.cells[i] = t
	end
	EV.strip = f
end

-- One unit of the strip is one pixel of the screen, whatever the interface scale.
local function fit()
	local _, height = ask(GetPhysicalScreenSize)
	EV.strip:SetScale(768 / (number(height) and height > 0 and height or 768))
	EV.strip:ClearAllPoints()
	EV.strip:SetPoint("TOPLEFT", UIParent, "TOPLEFT", EV.INSET, 0)
end

local function paint(bytes)
	local values = Frame.ToCells(bytes)
	for i = 1, Frame.NCELLS do
		local v = values[i]
		if EV.shown[i] ~= v then
			EV.shown[i] = v
			EV.cells[i]:SetColorTexture(LEVEL[math.floor(v / 16)], LEVEL[math.floor(v / 4) % 4], LEVEL[v % 4], 1)
		end
	end
end

-- ------------------------------------------------------------------ running

function EV.Update(now)
	local state = EV.Read(now)
	if now - EV.pageAt >= EV.PAGE_EVERY then
		EV.pageAt, EV.page = now, EV.nextPage
	end
	state.counter = EV.counter
	local bytes
	bytes, EV.nextPage = Frame.Encode(state, EV.page)
	if bytes == EV.painted and now - EV.paintedAt < EV.AT_LEAST then return end
	EV.counter = (EV.counter + 1) % 65536
	state.counter = EV.counter
	EV.painted, EV.paintedAt = Frame.Encode(state, EV.page), now
	paint(EV.painted)
end

local function start()
	EV.character, EV.realm = ask(UnitName, "player"), ask(GetRealmName) or ""
	if not EV.character then return end
	EV.loginId = math.random(1, 2147483647)
	EV.counter, EV.paintedAt, EV.pageAt, EV.page, EV.nextPage = 0, -100, -100, 1, 1
	EV.Reset()
	build()
	fit()
	local since = EV.EVERY
	EV.strip:SetScript("OnUpdate", function(_, elapsed)
		since = since + elapsed
		if since < EV.EVERY then return end
		since = 0
		EV.Update(GetTime())
	end)
end

local events = CreateFrame("Frame")
for _, event in ipairs({ "PLAYER_LOGIN", "PLAYER_ENTERING_WORLD", "UPDATE_BATTLEFIELD_SCORE", "UI_SCALE_CHANGED", "DISPLAY_SIZE_CHANGED" }) do
	pcall(events.RegisterEvent, events, event)
end
events:SetScript("OnEvent", function(_, event)
	if event == "PLAYER_LOGIN" then
		start()
	elseif not EV.strip then
		return
	elseif event == "PLAYER_ENTERING_WORLD" then
		EV.Reset()
	elseif event == "UPDATE_BATTLEFIELD_SCORE" then
		readScores()
	else
		fit()
	end
end)
