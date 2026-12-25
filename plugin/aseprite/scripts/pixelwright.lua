-- Shared helpers for the pixelwright Aseprite scripts.
local M = {}

local windows = app.fs.pathSeparator == "\\"

-- One argument for the shell behind io.popen: sh, or cmd.exe on Windows.
function M.quote(text)
  text = tostring(text)
  if not windows then return "'" .. text:gsub("'", "'\\''") .. "'" end
  if text:find('[%%"\r\n]') then
    error("pixelwright: cannot pass this to pw on Windows (it has % or \"): " .. text, 0)
  end
  return '"' .. text:gsub("\\+$", "%0%0") .. '"'  -- a last backslash would escape the quote
end

-- The whole command line. cmd.exe drops the first and last quote of a line: add a pair.
function M.command(args, params)
  local program = params.pw
  if program == nil or program == "" then program = "pw" end
  local home, rest = program:match("^(~/)(.+)$")  -- left outside the quotes for sh to expand
  local parts = { (home and not windows) and home .. M.quote(rest) or M.quote(program) }
  for _, a in ipairs(args) do parts[#parts + 1] = M.quote(a) end
  if params.workspace and params.workspace ~= "" then
    parts[#parts + 1] = "--workspace " .. M.quote(params.workspace)
  end
  parts[#parts + 1] = "--json"
  local line = table.concat(parts, " ")
  return windows and '"' .. line .. '"' or line
end

-- Run `pw <args> --json` and return the decoded envelope (errors raise).
function M.pw(args, params)
  local handle = assert(io.popen(M.command(args, params)))
  local out = handle:read("a")
  handle:close()
  -- Aseprite's json.decode returns userdata, not a table: only check that it decoded.
  local ok, env = pcall(json.decode, out)
  if not ok or env == nil then
    error("pw returned no JSON envelope: " .. tostring(out))
  end
  if not env.ok then
    error("pw " .. args[1] .. ": " .. env.error.code .. ": " .. env.error.message)
  end
  return env
end

-- Script parameters (headless) or a small dialog (GUI) for the missing ones.
function M.params(names, title)
  local values = {}
  local missing = false
  for _, name in ipairs(names) do
    values[name] = app.params[name]
    if (values[name] == nil or values[name] == "") and name ~= "note"
        and name ~= "version" and name ~= "workspace" and name ~= "pw" then
      missing = true
    end
  end
  if missing and app.isUIAvailable then
    local dlg = Dialog(title)
    for _, name in ipairs(names) do dlg:entry { id = name, label = name, text = values[name] or "" } end
    dlg:button { id = "ok", text = "OK" }:button { id = "cancel", text = "Cancel" }
    dlg:show()
    if not dlg.data.ok then return nil end
    for _, name in ipairs(names) do values[name] = dlg.data[name] end
  end
  return values
end

-- GUI: a dialog. Headless: raise, so Aseprite exits non-zero and the caller notices.
function M.fail(message)
  if app.isUIAvailable then app.alert(message) else error(message, 0) end
end

return M
