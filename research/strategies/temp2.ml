(* Donchian breakout in the direction of the 65-bar EMA, with a 2-ATR stop
   that hands over to a chandelier trail.

   - Entry: stop at the 10-bar high (long) or low (short), only on the side
     of the EMA. The opposite entry reverses the position.
   - Size: risk 0.30% of 3x-levered equity per 2-ATR stop, capped at 3x
     notional, at least 1 lot.
   - Stop: 2 ATR from entry (ATR as of entry). Once the 22-bar chandelier
     trail rises above entry - 1 ATR, it replaces the 2-ATR stop. On bars
     where the trail is already past the close, the 2-ATR stop stays
     instead: a stop past the close would fill at once, like a market
     order. *)

let strategy (module S : RheoTrading.Strategy.S) =
  let open S in
  let open S.Ops in
  let echannel = 10 in
  let ma_period = 65 in
  let atr_period = 20 in
  let trail_period = 22 in
  let stop_atrs = 2.0 in
  let trail_atrs = 2.0 in
  let trail_start = 1.0 in
  let risk = 0.0030 in
  let leverage = 3.0 in
  let le = Ta.highest echannel high + !0.05 in
  let se = Ta.lowest echannel low - !0.05 in
  let mov = Ta.ema ma_period close in
  let atr = Ta.ema atr_period (Ta.sma atr_period Ta.tr) in
  let equity =
    (Account.initial_balance + Account.realised_pnl) * !leverage
  in
  let risk_lots = equity * !risk / (!stop_atrs * atr * lot_size) in
  let notional_lots = equity / (le * lot_size) in
  let lots = max !1. (floor (min risk_lots notional_lots)) in
  let entry = Position.entry_price in
  let entry_atr = value_when Position.entered_trade atr in
  let trail_l = Ta.highest trail_period high - (!trail_atrs * atr) in
  let trail_s = Ta.lowest trail_period low + (!trail_atrs * atr) in
  let stop_l =
    cond
      (trail_l < close && trail_l > entry - (!trail_start * entry_atr))
      trail_l
      (entry - (!stop_atrs * entry_atr))
  in
  let stop_s =
    cond
      (trail_s > close && trail_s < entry + (!trail_start * entry_atr))
      trail_s
      (entry + (!stop_atrs * entry_atr))
  in
  exit_long "stop L" (Stop stop_l) Position.is_long;
  exit_short "stop S" (Stop stop_s) Position.is_short;
  enter_long "LE" lots (Stop le) (close > mov);
  enter_short "SE" lots (Stop se) (close < mov);
  observe mov "mov";
  observe le "le";
  observe se "se";
  observe stop_l "stop_l";
  observe stop_s "stop_s";
  observe lots "lots"
;;

let () = Command.run strategy
