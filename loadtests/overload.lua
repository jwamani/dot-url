-- Arguments: "patient" or "impatient", then "redirect <first> <last>", "signup [tag for new emails]" or "create <API key>".
-- Patient clients wait a second after a refusal, as Retry-After asks. Counts the answers by kind.
local threads = {}

function setup(thread)
  thread:set("id", #threads + 1)
  table.insert(threads, thread)
end

function init(args)
  patient, kind, first, last = args[1] == "patient", args[2], tonumber(args[3]), tonumber(args[4])
  key = args[3]
  waits = 0
  good, refused, failed, sent = 0, 0, 0, 0
  math.randomseed(id * 7919)
end

function request()
  if kind == "redirect" then
    return wrk.format("GET", "/api/c" .. math.random(first, last))
  end
  sent = sent + 1
  if kind == "create" then
    local headers = {["Content-Type"] = "application/json", ["Authorization"] = "Bearer " .. key}
    return wrk.format("POST", "/api/link", headers, '{"original_url": "https://example.com/new"}')
  end
  -- A different address each time, like a flood from many machines.
  local headers = {
    ["Content-Type"] = "application/json",
    ["X-Forwarded-For"] = string.format("10.%d.%d.%d", id, math.floor(sent / 250), sent % 250 + 1),
  }
  local body = string.format('{"email": "u%s%d-%d@example.com", "password": "long-password"}', key or "", id, sent)
  return wrk.format("POST", "/api/users", headers, body)
end

-- wrk asks this before each request.
function delay()
  if patient and waits > 0 then
    waits = waits - 1
    return 1000
  end
  return 0
end

function response(status)
  if status == 302 or status == 200 or status == 201 then
    good = good + 1
  elseif status == 429 or status == 503 then
    refused = refused + 1
    waits = waits + 1
  else
    failed = failed + 1
  end
end

function done(summary, latency)
  local total = {good = 0, refused = 0, failed = 0}
  for _, thread in ipairs(threads) do
    for name in pairs(total) do
      total[name] = total[name] + thread:get(name)
    end
  end
  local e = summary.errors
  io.write(string.format(
    '\nRESULT {"good": %d, "refused": %d, "failed": %d, "seconds": %f, "p50_ms": %f, "p99_ms": %f}\n',
    total.good, total.refused, total.failed + e.connect + e.read + e.write + e.timeout,
    summary.duration / 1e6, latency:percentile(50) / 1e3, latency:percentile(99) / 1e3))
end
