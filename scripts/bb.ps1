# scripts/bb.ps1 — minimal PowerShell wrapper for the balatrobot JSON-RPC API.
# Dot-source this from any PS shell: . C:\Codes\BalatroBot\scripts\bb.ps1
# Then call: bb-state, bb-play 0 1 2 3 4, bb-cash-out, etc.
#
# Used when a human (or Claude in Claude Code) plays Balatro turn-by-turn instead
# of running the bot via uvx + Python.

$script:BB_URL = "http://127.0.0.1:12346"

function bb-rpc {
    param(
        [Parameter(Mandatory = $true)][string]$Method,
        [hashtable]$Params = @{}
    )
    $body = @{ jsonrpc = "2.0"; method = $Method; params = $Params; id = 1 } | ConvertTo-Json -Depth 20 -Compress
    $r = Invoke-RestMethod -Uri $script:BB_URL -Method Post -Body $body -ContentType "application/json" -TimeoutSec 60
    if ($r.error) { throw "RPC $Method failed: $($r.error.message)" }
    return $r.result
}

# --- Core ---
function bb-state    { bb-rpc gamestate }
function bb-health   { bb-rpc health }
function bb-menu     { bb-rpc menu }
function bb-start    {
    param([string]$Deck = "RED", [string]$Stake = "WHITE", [string]$Seed = $null)
    $p = @{ deck = $Deck; stake = $Stake }
    if ($Seed) { $p.seed = $Seed }
    bb-rpc start $p
}

# --- Round & blind ---
function bb-select     { bb-rpc select }
function bb-skip       { bb-rpc skip }
function bb-play       { bb-rpc play     @{ cards = @($args | ForEach-Object { [int]$_ }) } }
function bb-discard    { bb-rpc discard  @{ cards = @($args | ForEach-Object { [int]$_ }) } }
function bb-cash-out   { bb-rpc cash_out }
function bb-next-round { bb-rpc next_round }

# --- Shop ---
function bb-reroll          { bb-rpc reroll }
function bb-buy-card        { bb-rpc buy  @{ card    = [int]$args[0] } }
function bb-buy-voucher     { bb-rpc buy  @{ voucher = [int]$args[0] } }
function bb-buy-pack        { bb-rpc buy  @{ pack    = [int]$args[0] } }
function bb-sell-joker      { bb-rpc sell @{ joker      = [int]$args[0] } }
function bb-sell-consumable { bb-rpc sell @{ consumable = [int]$args[0] } }

# --- Pack (when one is open) ---
function bb-pack-skip { bb-rpc pack @{ skip = $true } }
function bb-pack-card { bb-rpc pack @{ card = [int]$args[0] } }
function bb-pack-use  {
    # First int = card index in the pack; remaining ints = target hand-card indices
    $card = [int]$args[0]
    $targets = @($args[1..($args.Length - 1)] | ForEach-Object { [int]$_ })
    bb-rpc pack @{ card = $card; targets = $targets }
}

# --- Consumables ---
function bb-use {
    # First int = consumable index; remaining ints (optional) = hand card targets
    $consumable = [int]$args[0]
    $p = @{ consumable = $consumable }
    if ($args.Length -gt 1) { $p.cards = @($args[1..($args.Length - 1)] | ForEach-Object { [int]$_ }) }
    bb-rpc use $p
}

# --- Pretty-print just the parts a player needs ---
function bb-show {
    $s = bb-state
    Write-Host "=== phase=$($s.state) ante=$($s.ante_num) round=$($s.round_num) money=`$$($s.money) ===" -ForegroundColor Cyan
    if ($s.round) {
        Write-Host "  hands_left=$($s.round.hands_left) discards_left=$($s.round.discards_left) chips=$($s.round.chips)/required reroll=`$$($s.round.reroll_cost)"
    }
    if ($s.blinds) {
        foreach ($k in @("small", "big", "boss")) {
            $b = $s.blinds.$k
            if ($b) { Write-Host "  $k`: $($b.name) [$($b.status)] score=$($b.score) effect=`"$($b.effect)`" tag=$($b.tag_name)" }
        }
    }
    if ($s.hand -and $s.hand.cards) {
        Write-Host "  HAND ($($s.hand.cards.Count)):" -ForegroundColor Yellow
        for ($i = 0; $i -lt $s.hand.cards.Count; $i++) {
            $c = $s.hand.cards[$i]; Write-Host "    [$i] $($c.value.rank)$($c.value.suit)   $($c.label)"
        }
    }
    if ($s.jokers -and $s.jokers.cards) {
        Write-Host "  JOKERS ($($s.jokers.count)/$($s.jokers.limit)):" -ForegroundColor Magenta
        for ($i = 0; $i -lt $s.jokers.cards.Count; $i++) {
            $c = $s.jokers.cards[$i]; Write-Host "    [$i] $($c.label)   sell=`$$($c.cost.sell)"
        }
    }
    if ($s.consumables -and $s.consumables.cards) {
        Write-Host "  CONSUMABLES ($($s.consumables.count)/$($s.consumables.limit)):" -ForegroundColor Green
        for ($i = 0; $i -lt $s.consumables.cards.Count; $i++) {
            $c = $s.consumables.cards[$i]; Write-Host "    [$i] $($c.label) [$($c.set)]"
        }
    }
    if ($s.shop -and $s.shop.cards) {
        Write-Host "  SHOP cards:" -ForegroundColor White
        for ($i = 0; $i -lt $s.shop.cards.Count; $i++) {
            $c = $s.shop.cards[$i]; Write-Host "    [$i] $($c.label) [$($c.set)]  buy=`$$($c.cost.buy)"
        }
    }
    if ($s.vouchers -and $s.vouchers.cards) {
        Write-Host "  VOUCHERS:" -ForegroundColor White
        for ($i = 0; $i -lt $s.vouchers.cards.Count; $i++) {
            $c = $s.vouchers.cards[$i]; Write-Host "    [$i] $($c.label)  buy=`$$($c.cost.buy)"
        }
    }
    if ($s.packs -and $s.packs.cards) {
        Write-Host "  PACKS:" -ForegroundColor White
        for ($i = 0; $i -lt $s.packs.cards.Count; $i++) {
            $c = $s.packs.cards[$i]; Write-Host "    [$i] $($c.label)  buy=`$$($c.cost.buy)"
        }
    }
    if ($s.pack -and $s.pack.cards) {
        Write-Host "  OPENED PACK ($($s.pack.cards.Count)):" -ForegroundColor White
        for ($i = 0; $i -lt $s.pack.cards.Count; $i++) {
            $c = $s.pack.cards[$i]; Write-Host "    [$i] $($c.label) [$($c.set)]"
        }
    }
    if ($s.hands) {
        $top = $s.hands.PSObject.Properties | Sort-Object { -$_.Value.played } | Select-Object -First 5
        Write-Host "  TOP HANDS (by played):"
        foreach ($h in $top) {
            $hv = $h.Value; Write-Host "    $($h.Name): lvl=$($hv.level) chips=$($hv.chips) mult=$($hv.mult) played=$($hv.played)"
        }
    }
}
