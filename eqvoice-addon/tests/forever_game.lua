-- The real EqVoiceForever addon in a pretend client, played from another program (eqvoice-client/tests/forever_game.py): a line of Lua that
-- changes the game comes in, 0.1 s passes, and the strip on the screen goes out as hexadecimal, two digits a square.
--   luajit forever_game.lua <character> <realm>

local here = string.match(arg[0], "^(.*)[/\\]") or "."
package.path = here .. "/?.lua;" .. package.path
local Stub = require("forever_stub")
math.randomseed(os.time() + #arg[1] * 7919 + string.byte(arg[1]) * 31)
Stub.Boot({ name = arg[1], realm = arg[2] })
io.stdout:setvbuf("no")
for line in io.lines() do
	assert(loadstring("local game, Stub = ... " .. line))(Stub.game, Stub)
	Stub.Advance(0.1)
	local out = {}
	for i, v in ipairs(Stub.Screen()) do out[i] = string.format("%02x", v) end
	print(table.concat(out))
end
