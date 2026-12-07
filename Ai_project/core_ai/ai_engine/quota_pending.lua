local quota_fields = {"requests", "input_tokens", "output_tokens"}
local pending_fields = {"pending_requests", "pending_input_tokens", "pending_output_tokens"}

local function pending_totals(counter_key, recovery_key)
    local totals = redis.call("HMGET", counter_key, unpack(pending_fields))
    if totals[1] or totals[2] or totals[3] then
        for i = 1, #pending_fields do
            if not valid_counter(totals[i]) then return nil end
        end
        return totals
    end

    totals = {"0", "0", "0"}
    if redis.call("EXISTS", counter_key) == 0 then return totals end

    -- Initialize a pre-Q3 window from the pending hashes before changing either
    -- set of totals. The existing recovery index contains all live reservations.
    for _, key in ipairs(redis.call("ZRANGE", recovery_key, 0, -1)) do
        local state, owner_window = unpack(redis.call("HMGET", key, "state", "counter_key"))
        if state == "pending" and owner_window == counter_key then
            local amounts = redis.call("HMGET", key, unpack(quota_fields))
            for i = 1, #quota_fields do
                if not valid_counter(amounts[i]) then return nil end
                totals[i] = add(totals[i], amounts[i])
                if not valid_counter(totals[i]) then return nil end
            end
        end
    end
    return totals
end
