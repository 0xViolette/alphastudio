let strategy (module S : RheoTrading.Strategy.S) =
  let open S in
  let open S.Ops in
  let lookback = 180 in
  let adx_period = 60 in
  let max_holding_bars = 60. in
  let entry_z = 8. in
  let exit_z = 0.5 in
  let wilder period signal =
    let alpha = 1. /. Float.of_int period in
    recurrence (fun prev ->
        cond (is_pending prev) (Ta.sma period signal)
          ((signal * !alpha) + (prev * !(1. -. alpha))))
  in
  let stddev period signal =
    let mean = Ta.sma period signal in
    window period signal
    |> List.fold_left
         (fun acc value ->
           let deviation = value - mean in
           acc + (deviation * deviation))
         !0.
    |> fun sum -> sqrt (sum / !(Float.of_int period))
  in
  let mean = Ta.sma lookback close in
  let residuals = close - Ta.sma lookback close in
  let sigma = stddev lookback residuals in
  let z_score = (close - mean) / sigma in
  let up_move = high - pre high in
  let down_move = pre low - low in
  let plus_dm =
    cond (up_move > down_move && up_move > !0.) up_move !0.
  in
  let minus_dm =
    cond (down_move > up_move && down_move > !0.) down_move !0.
  in
  let smoothed_tr = wilder adx_period Ta.tr in
  let smoothed_plus_dm = wilder adx_period plus_dm in
  let smoothed_minus_dm = wilder adx_period minus_dm in
  let plus_di = !100. * smoothed_plus_dm / smoothed_tr in
  let minus_di = !100. * smoothed_minus_dm / smoothed_tr in
  let dx = !100. * abs (plus_di - minus_di) / (plus_di + minus_di) in
  let adx = wilder adx_period dx in
  let lower_entry = mean - (!entry_z * sigma) in
  let upper_entry = mean + (!entry_z * sigma) in
  let long_exit = mean - (!exit_z * sigma) in
  let short_exit = mean + (!exit_z * sigma) in
  let net_equity =
    (Account.initial_balance + Account.realised_pnl) * !2.
  in
  let risk = !0.01 in
  let atr_gunak = !2. in
  let lot_size = !65. in
  let le = Ta.highest 10 high * !1.000004 in
  let se = Ta.lowest 10 low * !0.999996 in
  let atr = Ta.atr 20 in
  let atr_smooth = Ta.ema 20 atr in
  let qty1 = (net_equity * risk) / (atr_smooth * atr_gunak * lot_size) in
  let con1 = floor qty1 in
  let qty2 = net_equity / (le * lot_size) in
  let con2 = floor qty2 in
  let qty3 = net_equity / (se * lot_size) in
  let con3 = floor qty3 in
  let final_con = min con1 (min con2 con3) in
  let trade_con = max final_con !2. in
  let bars_since_entry = Ta.bars_since Position.entered_trade in
  enter_long "revert-entry" trade_con (Limit lower_entry)
    (Position.is_flat && adx < !25. && z_score <= !(-.entry_z));
  enter_short "revert-entry" trade_con (Limit upper_entry)
    (Position.is_flat && adx < !25. && z_score >= !entry_z);
  exit_long "long-exit" (Limit long_exit) Position.is_long;
  exit_short "short-exit" (Limit short_exit) Position.is_short;
  exit_long "long-time-exit" Market
    (Position.is_long && bars_since_entry >= !max_holding_bars);
  exit_short "short-time-exit" Market
    (Position.is_short && bars_since_entry >= !max_holding_bars)

let () = Command.run strategy
