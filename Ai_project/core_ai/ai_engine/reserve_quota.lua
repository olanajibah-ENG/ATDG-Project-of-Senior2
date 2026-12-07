-- KEYS: daily counter hash, pending reservation hash, recovery deadline index.
-- ARGV: day start/end (ms), recovery horizon (ms), input estimate, output budget,
--       request/input/output limits (empty means unlimited), UTC window date,
--       owner, effective scope type, effective scope value.
local clock = redis.call("TIME")
local now = clock[1] * 1000 + math.floor(clock[2] / 1000)
local window_end = tonumber(ARGV[2])
if now < tonumber(ARGV[1]) or now >= window_end then
    return "window_changed"
end

local increments = {"1", ARGV[4], ARGV[5]}
local current, projected = {}, {}
for i, field in ipairs(quota_fields) do
    current[i] = redis.call("HGET", KEYS[1], field) or "0"
    if not valid_counter(current[i]) then
        return "invalid_counter"
    end
    projected[i] = add(current[i], increments[i])
    local limit = ARGV[5 + i]
    if limit ~= "" and greater(projected[i], limit) then
        return field
    end
    if greater(projected[i], "9223372036854775807") then
        return "invalid_counter"
    end
end

if redis.call("EXISTS", KEYS[2]) ~= 0 then return "duplicate_reservation" end
local index_type = redis.call("TYPE", KEYS[3]).ok
if index_type ~= "none" and index_type ~= "zset" then return "invalid_index" end
local pending = pending_totals(KEYS[1], KEYS[3])
if not pending then return "invalid_counter" end
for i = 1, #quota_fields do
    if greater(pending[i], current[i]) then return "invalid_counter" end
    pending[i] = add(pending[i], increments[i])
end

local horizon = tonumber(ARGV[3])
local deadline = now + horizon
local ttl = redis.call("PTTL", KEYS[1])
local counter_expiry = window_end + horizon
redis.call("HSET", KEYS[1],
    quota_fields[1], projected[1], quota_fields[2], projected[2], quota_fields[3], projected[3],
    pending_fields[1], pending[1], pending_fields[2], pending[2], pending_fields[3], pending[3])
if ttl < counter_expiry - now then
    redis.call("PEXPIREAT", KEYS[1], counter_expiry)
end
redis.call("HSET", KEYS[2], "state", "pending", "owner_id", ARGV[10],
    "window_date", ARGV[9], "counter_key", KEYS[1], "deadline_ms", deadline,
    "scope_type", ARGV[11], "scope_value", ARGV[12], "window_end_ms", ARGV[2],
    "limit_requests", ARGV[6], "limit_input_tokens", ARGV[7], "limit_output_tokens", ARGV[8],
    quota_fields[1], increments[1], quota_fields[2], increments[2], quota_fields[3], increments[3])
redis.call("ZADD", KEYS[3], deadline, KEYS[2])
return "reserved"
