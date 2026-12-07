-- Redis counters support signed 64-bit integers. Keep decimal arithmetic exact
-- instead of converting token counts to Lua's double-precision numbers.
local function greater(left, right)
    if #left ~= #right then return #left > #right end
    return left > right
end

local function valid_counter(value)
    return value and string.match(value, "^%d+$")
        and (#value == 1 or value:sub(1, 1) ~= "0")
        and not greater(value, "9223372036854775807")
end

local function add(left, right)
    local digits, carry = {}, 0
    local i, j = #left, #right
    while i > 0 or j > 0 or carry > 0 do
        local a = i > 0 and string.byte(left, i) - 48 or 0
        local b = j > 0 and string.byte(right, j) - 48 or 0
        local sum = a + b + carry
        table.insert(digits, 1, tostring(sum % 10))
        carry = math.floor(sum / 10)
        i, j = i - 1, j - 1
    end
    return table.concat(digits)
end

local function subtract(left, right)
    local digits, borrow = {}, 0
    local j = #right
    for i = #left, 1, -1 do
        local a = string.byte(left, i) - 48
        local b = j > 0 and string.byte(right, j) - 48 or 0
        local digit = a - b - borrow
        borrow = digit < 0 and 1 or 0
        table.insert(digits, 1, tostring(digit + borrow * 10))
        j = j - 1
    end
    local result = table.concat(digits):gsub("^0+", "")
    return result == "" and "0" or result
end
