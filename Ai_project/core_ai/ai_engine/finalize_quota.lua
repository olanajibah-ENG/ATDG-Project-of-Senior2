-- KEYS: original counter hash, reservation hash, recovery deadline index, alert outbox.
-- ARGV: terminal state, actual input/output (empty means unknown), tombstone TTL in ms.
local state = redis.call("HGET", KEYS[2], "state")
if not state or state ~= "pending" then return "unchanged" end
if redis.call("HGET", KEYS[2], "counter_key") ~= KEYS[1] then
    return "invalid_reservation"
end
local target = ARGV[1]
if target == "expired" then
    local clock = redis.call("TIME")
    local now = clock[1] * 1000 + math.floor(clock[2] / 1000)
    local deadline = tonumber(redis.call("HGET", KEYS[2], "deadline_ms"))
    if not deadline then return "invalid_reservation" end
    if now < deadline then return "unchanged" end
end
local index_type = redis.call("TYPE", KEYS[3]).ok
if index_type ~= "none" and index_type ~= "zset" then return "invalid_index" end

local outbox_failed = false
if redis.call("EXISTS", KEYS[1]) ~= 0 then
    local actuals = {"1", ARGV[2], ARGV[3]}
    local pending = pending_totals(KEYS[1], KEYS[3])
    if not pending then return "invalid_counter" end
    local projected, finalized_before, finalized_after = {}, {}, {}
    for i, field in ipairs(quota_fields) do
        local current = redis.call("HGET", KEYS[1], field)
        local reserved = redis.call("HGET", KEYS[2], field)
        if not valid_counter(current) or not valid_counter(reserved)
            or greater(reserved, pending[i]) or greater(pending[i], current) then
            return "invalid_counter"
        end
        local actual = "0"
        if target == "settled" then
            actual = actuals[i] ~= "" and actuals[i] or reserved
        end
        projected[i] = add(subtract(current, reserved), actual)
        if not valid_counter(projected[i]) then return "invalid_counter" end
        finalized_before[i] = subtract(current, pending[i])
        pending[i] = subtract(pending[i], reserved)
        finalized_after[i] = subtract(projected[i], pending[i])
    end
    redis.call("HSET", KEYS[1],
        quota_fields[1], projected[1], quota_fields[2], projected[2], quota_fields[3], projected[3],
        pending_fields[1], pending[1], pending_fields[2], pending[2], pending_fields[3], pending[3])
    if target == "settled" then
        outbox_failed = not enqueue_thresholds(KEYS[1], KEYS[2], KEYS[4], finalized_before, finalized_after)
    end
end
redis.call("HSET", KEYS[2], "state", target)
redis.call("PEXPIRE", KEYS[2], ARGV[4])
redis.call("ZREM", KEYS[3], KEYS[2])
return outbox_failed and "finalized_outbox_error" or "finalized"
