-- A pretend Forever client (the modern API, as far as EqVoiceForever uses it) for forever_tests.lua and forever_game.lua.

local here = string.gsub(debug.getinfo(1, "S").source, "^@", "")
here = string.match(here, "^(.*)[/\\]") or "."
local Stub = { root = here .. "/../EqVoiceForever" }

local SECRET = setmetatable({}, { __eq = function() error("compared a secret value") end })
Stub.SECRET = SECRET

local function unit(token)
	if token == "player" then return Stub.game.name end
	local kind, i = string.match(token, "^(%a+)(%d+)$")
	local list = kind == "raid" and Stub.game.raid or kind == "party" and Stub.game.party
	local m = list and list[tonumber(i)]
	if type(m) == "table" and m ~= SECRET then return m[1], m[2] end
	return m
end

-- game = { name, realm, pos = { north, west, map } or nil, facing, instance = "pvp" | "party" | ... or nil, party = {...}, raid = {...}, scores = {...} }
function Stub.Boot(game)
	Stub.game, Stub.now, Stub.frames, Stub.paints, Stub.asked = game, 1000, {}, 0, 0
	_G.issecretvalue = function(v) return rawequal(v, SECRET) end
	_G.UnitName = unit
	_G.GetRealmName = function() return Stub.game.realm end
	_G.GetTime = function() return Stub.now end
	_G.IsInInstance = function() return Stub.game.instance ~= nil, Stub.game.instance or "none" end
	_G.IsInRaid = function() return Stub.game.raid ~= nil end
	_G.GetNumGroupMembers = function()
		if Stub.game.raid then return #Stub.game.raid end
		return Stub.game.party and #Stub.game.party + 1 or 0
	end
	_G.UnitPosition = function()
		local p = Stub.game.pos
		if Stub.game.instance or not p then return nil, nil, nil, 36 end
		return p[1], p[2], 0, p[3]
	end
	_G.GetPlayerFacing = function() return Stub.game.facing end
	_G.RequestBattlefieldScoreData = function() Stub.asked = Stub.asked + 1 end
	_G.GetNumBattlefieldScores = function() return Stub.game.scores and #Stub.game.scores or 0 end
	_G.C_PvP = { GetScoreInfo = function(i) return { name = Stub.game.scores[i] } end }
	_G.GetPhysicalScreenSize = function() return 3440, 1440 end
	_G.UIParent = {}
	_G.CreateFrame = function()
		local f = { scripts = {}, events = {}, textures = {} }
		function f:SetFrameStrata() end
		function f:SetSize(w, h) self.w, self.h = w, h end
		function f:SetScale(s) self.scale = s end
		function f:ClearAllPoints() end
		function f:SetPoint(...) self.point = { ... } end
		function f:RegisterEvent(e) self.events[e] = true end
		function f:SetScript(what, fn) self.scripts[what] = fn end
		function f:CreateTexture()
			local t = {}
			function t:SetSize() end
			function t:SetPoint(_, _, _, x, y) self.x, self.y = x, y end
			function t:SetColorTexture(r, g, b) self.rgb = { r, g, b }; Stub.paints = Stub.paints + 1 end
			table.insert(self.textures, t)
			return t
		end
		table.insert(Stub.frames, f)
		return f
	end
	local EV = {}
	assert(loadfile(Stub.root .. "/Frame.lua"))("EqVoiceForever", EV)
	assert(loadfile(Stub.root .. "/Core.lua"))("EqVoiceForever", EV)
	Stub.EV = EV
	Stub.Fire("PLAYER_LOGIN")
	Stub.Fire("PLAYER_ENTERING_WORLD")
	return EV
end

function Stub.Fire(event)
	for _, f in ipairs({ unpack(Stub.frames) }) do
		if f.events[event] and f.scripts.OnEvent then f.scripts.OnEvent(f, event) end
	end
end

function Stub.Advance(seconds)
	for _ = 1, math.floor(seconds / 0.05 + 0.5) do
		Stub.now = Stub.now + 0.05
		for _, f in ipairs(Stub.frames) do
			if f.scripts.OnUpdate then f.scripts.OnUpdate(f, 0.05) end
		end
	end
end

-- What is on the screen: the strip's 320 squares as six-bit values, read back from their colours in reading order.
function Stub.Screen()
	local strip = Stub.EV.strip
	local cells = {}
	for _, t in ipairs(strip.textures) do
		local cell = Stub.EV.CELL
		local i = -t.y / cell * 32 + t.x / cell + 1
		local function level(v) return math.floor(v * 3 + 0.5) end
		cells[i] = level(t.rgb[1]) * 16 + level(t.rgb[2]) * 4 + level(t.rgb[3])
	end
	return cells
end

return Stub
