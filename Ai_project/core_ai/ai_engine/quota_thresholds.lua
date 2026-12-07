local function reached(usage, limit, threshold)
    if threshold == 100 then return not greater(limit, usage) end
    -- 80% means 5 * usage >= 4 * limit. Compare exact decimal strings.
    local twice_usage, twice_limit = add(usage, usage), add(limit, limit)
    local five_usage = add(add(twice_usage, twice_usage), usage)
    return not greater(add(twice_limit, twice_limit), five_usage)
end

local function enqueue_thresholds(counter_key, reservation_key, outbox, before, after)
    local owner, scope, value, date, reset = unpack(redis.call(
        "HMGET", reservation_key, "owner_id", "scope_type", "scope_value", "window_date", "window_end_ms"
    ))
    if not owner or not owner:match("^%d+$") then return true end
    if scope ~= "user" and scope ~= "role" and scope ~= "global" then return true end
    local limits = redis.call("HMGET", reservation_key, "limit_requests", "limit_input_tokens", "limit_output_tokens")
    local ok = true
    for _, threshold in ipairs({80, 100}) do
        local marker = "alert:" .. scope .. ":" .. value .. ":" .. threshold
        if redis.call("HEXISTS", counter_key, marker) == 0 then
            for i, limit in ipairs(limits) do
                if valid_counter(limit) and limit ~= "0" and not reached(before[i], limit, threshold)
                    and reached(after[i], limit, threshold) then
                    local event = redis.pcall("XADD", outbox, "*",
                        "user_id", owner, "scope_type", scope, "scope_value", value,
                        "window_date", date, "resets_at_ms", reset, "threshold", threshold)
                    if type(event) ~= "table" then
                        redis.call("HSET", counter_key, marker, "1")
                    else
                        ok = false
                    end
                    break
                end
            end
        end
    end
    return ok
end
