-- EqVoiceForever / Frame.lua
-- Bridge frame "BF3": what this addon knows, as bytes, as colour cells. Pure functions, no WoW API. The Python half is
-- eqvoice_client/bridge/forever.py; protocol/forever_vectors.json, generated from this file, keeps the two in step.
--
-- The envelope and the cells are those of BF2 (EqVoice/Frame.lua): version, counter (u16), payload length (u16), payload, CRC-16.
-- Payload, all numbers big endian:
--   0       flags: 1 position known, 2 facing known, 4 in a battleground or a group instance
--   1..4    login id: random per addon load
--   5..6    map id (which continent)
--   7..10   yards north, signed, in tenths
--   11..14  yards west, signed, in tenths
--   15..16  facing, counter-clockwise from north, in 1/65536 turns
--   17      character name length, then the name
--   ..      realm name length, then the name
--   ..      number of names, then each: length, name. Who shares your battleground or instance. As many as fit: a longer list is
--           shown a part at a time, one part per frame, round and round

local _, EV = ...
local Frame = {}
EV.Frame = Frame

Frame.VERSION   = 3
Frame.NCELLS    = 320
Frame.COLS      = 32
Frame.ROWS      = 10
Frame.ANCHOR    = { 63, 0, 48, 12, 3, 60, 15, 51 }
Frame.MAX_BYTES = 234
Frame.NAME_MAX  = 24
Frame.REALM_MAX = 32

Frame.FLAG_POSITION = 1
Frame.FLAG_FACING   = 2
Frame.FLAG_INSTANCE = 4

local floor, char, byte, sub = math.floor, string.char, string.byte, string.sub
local bxor = bit.bxor

local crcTable = {}
for i = 0, 255 do
	local crc = i * 256
	for _ = 1, 8 do
		crc = crc >= 32768 and bxor(crc * 2 % 65536, 0x1021) or crc * 2 % 65536
	end
	crcTable[i] = crc
end

function Frame.CRC16(s)
	local crc = 65535
	for i = 1, #s do
		crc = bxor(crc * 256 % 65536, crcTable[bxor(floor(crc / 256), byte(s, i))])
	end
	return crc
end

local function u16(n)
	return char(floor(n / 256) % 256, n % 256)
end

local function u32(n)
	n = n % 4294967296
	return u16(floor(n / 65536)) .. u16(n % 65536)
end

local function lstr(s, max)
	s = sub(s or "", 1, max)
	return char(#s) .. s
end

-- state = { counter, flags, loginId, map, north, west (yards), facing (radians), character, realm, names = { ... } }
-- first: which of the names to begin with. Returns the bytes, and where the next frame has to begin.
function Frame.Encode(state, first)
	local turn = (state.facing or 0) / (2 * math.pi)
	local head = char(state.flags) .. u32(state.loginId) .. u16(state.map or 0) ..
		u32(floor((state.north or 0) * 10 + 0.5)) .. u32(floor((state.west or 0) * 10 + 0.5)) ..
		u16(floor(turn * 65536 + 0.5) % 65536) .. lstr(state.character, Frame.NAME_MAX) .. lstr(state.realm, Frame.REALM_MAX)
	local names, total = state.names or {}, #(state.names or {})
	local room = Frame.MAX_BYTES - 5 - #head - 1 - 2
	local out, count, at = {}, 0, (first or 1) <= total and first or 1
	while count < total do
		local e = lstr(names[at], Frame.NAME_MAX)
		if #e > room then break end
		room = room - #e
		count = count + 1
		out[count] = e
		at = at % total + 1
	end
	local payload = head .. char(count) .. table.concat(out)
	local frame = char(Frame.VERSION) .. u16(state.counter % 65536) .. u16(#payload) .. payload
	return frame .. u16(Frame.CRC16(frame)), count < total and at or 1
end

-- bytes -> 320 values of six bits; the first eight are the anchor a reader finds the grid by
function Frame.ToCells(bytes)
	local cells = {}
	for i = 1, Frame.NCELLS do cells[i] = Frame.ANCHOR[i] or 0 end
	local at, acc, nbits = 9, 0, 0
	for i = 1, #bytes do
		acc = acc * 256 + byte(bytes, i)
		nbits = nbits + 8
		while nbits >= 6 do
			nbits = nbits - 6
			local v = floor(acc / 2 ^ nbits)
			acc = acc - v * 2 ^ nbits
			cells[at] = v
			at = at + 1
		end
	end
	if nbits > 0 then cells[at] = acc * 2 ^ (6 - nbits) end
	return cells
end
