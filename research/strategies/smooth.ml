let strategy (module S : RheoTrading.Strategy.S) =
  let open S in
  let open S.Ops in
  let echannel = 10 in
  let risk = 0.0030 in
  let leverage = 3. in
  let atrgunak = 2. in
  let ma = 65 in
  let atrbars = 20 in
  let le = Ta.highest echannel high + !0.05 in
  let se = Ta.lowest echannel low - !0.05 in
  let entered_trade = Position.entered_trade in
  let atr1 = Ta.sma atrbars Ta.tr in
  let atr = Ta.ema 20 atr1 in
  let mov = Ta.ema ma close in
  let netequity =
    (Account.initial_balance + Account.realised_pnl) * !leverage
  in
  let qty1 = netequity * !risk / (!atrgunak * atr * lot_size) in
  let con1 = floor qty1 in
  let qty2 = netequity / (le * lot_size) in
  let con2 = floor qty2 in
  let qty3 = netequity / (se * lot_size) in
  let con3 = floor qty3 in
  let con4 = !1.0 in
  let finalcon = min con1 (min con2 con3) in
  let tradecon = max finalcon con4 in
  let atr_at_entry =
    cond
      (Ta.bars_since entered_trade <= !50.)
      (value_when entered_trade atr)
      (delay 50 atr)
  in
  let lx2n = Position.entry_price - (!atrgunak * atr_at_entry) in
  let sx2n = Position.entry_price + (!atrgunak * atr_at_entry) in
  let bullish = close > mov
  and bearish = close < mov in
  (* Two-stage ratcheting ATR trailing stop *)
  let init_mult = 2.0 in
  let tight_mult = 1.15 in
  let profit_trigger_atr = 1.5 in
  let in_long = Position.direction > !0.0 in
  let in_short = Position.direction < !0.0 in
  let just_entered = Ta.bars_since entered_trade = !0.0 in
  let peak_high =
    recurrence (fun prev ->
      cond
        (is_pending prev || just_entered || not in_long)
        high
        (max prev high))
  in
  let trough_low =
    recurrence (fun prev ->
      cond
        (is_pending prev || just_entered || not in_short)
        low
        (min prev low))
  in
  let long_reached_target =
    close
    >= Position.entry_price + (!profit_trigger_atr * atr_at_entry)
  in
  let short_reached_target =
    close
    <= Position.entry_price - (!profit_trigger_atr * atr_at_entry)
  in
  let long_mult = cond long_reached_target !tight_mult !init_mult in
  let short_mult = cond short_reached_target !tight_mult !init_mult in
  let raw_trail_l = peak_high - (long_mult * atr) in
  let raw_trail_s = trough_low + (short_mult * atr) in
  let ratchet_l =
    recurrence (fun prev ->
      cond
        (is_pending prev || just_entered || not in_long)
        raw_trail_l
        (max prev raw_trail_l))
  in
  let ratchet_s =
    recurrence (fun prev ->
      cond
        (is_pending prev || just_entered || not in_short)
        raw_trail_s
        (min prev raw_trail_s))
  in
  let trail_l_active =
    in_long && ratchet_l > Position.entry_price && ratchet_l < close
  in
  let trail_s_active =
    in_short && ratchet_s < Position.entry_price && ratchet_s > close
  in
  exit_long
    "2NL"
    (Stop lx2n)
    (Position.is_long && Position.entry_price > se);
  exit_long "TRL" (Stop ratchet_l) trail_l_active;
  exit_short
    "2NS"
    (Stop sx2n)
    (Position.is_short && Position.entry_price < le);
  exit_short "TRS" (Stop ratchet_s) trail_s_active;
  exit_short "LE cover" (Stop le) bullish;
  enter_long "LE" tradecon (Stop le) bullish;
  exit_long "SE cover" (Stop se) bearish;
  enter_short "SE" tradecon (Stop se) bearish;
  observe atr1 "atr1";
  observe atr "atr";
  observe mov "mov";
  observe tradecon "tradecon";
  observe atr_at_entry "atr_at_entry";
  observe lx2n "lx2n";
  observe sx2n "sx2n";
  observe le "le";
  observe se "se";
  observe ratchet_l "ratchet_l";
  observe ratchet_s "ratchet_s"
;;

let () = Command.run strategy
