-- Requests codes c<first>..c<last> at random and checks every response.
local threads = {}

function setup(thread)
  thread:set("id", #threads + 1)
  table.insert(threads, thread)
end

function init(args)
  first, last = tonumber(args[1]), tonumber(args[2])
  unexpected = 0
  math.randomseed(id * 7919)
end

function request()
  return wrk.format("GET", "/api/c" .. math.random(first, last))
end

function response(status, headers)
  local location = headers["location"] or headers["Location"] or ""
  if status ~= 302 or not location:match("^https://example%.com/%d+$") then
    unexpected = unexpected + 1
  end
end

function done(summary, latency)
  local bad = 0
  for _, thread in ipairs(threads) do
    bad = bad + thread:get("unexpected")
  end
  local e = summary.errors
  io.write(string.format(
    '\nRESULT {"requests": %d, "seconds": %f, "p50_ms": %f, "p99_ms": %f, "failures": %d}\n',
    summary.requests, summary.duration / 1e6,
    latency:percentile(50) / 1e3, latency:percentile(99) / 1e3,
    bad + e.connect + e.read + e.write + e.timeout))
end
