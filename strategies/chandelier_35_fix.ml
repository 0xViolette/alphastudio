let strategy (module S : RheoTrading.Strategy.S) =
  let open S in
  let open S.Ops in
  let echannel = 10 in
  let risk = 0.0030 in
  let leverage = 3.0 in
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
  let con1 = round qty1 in
  let qty2 = netequity / (le * lot_size) in
  let con2 = round qty2 in
  let qty3 = netequity / (se * lot_size) in
  let con3 = round qty3 in
  let con4 = !1.0 in
  let finalcon = min con1 (min con2 con3) in
  let tradecon = max finalcon con4 in
  (* let tradecon = Indicator.min !1. (Indicator.min finalcon con4) in *)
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
  let trail_mult = 2.0 in
  let trail_n = 22 in
  let chand_l = Ta.highest trail_n high - (!trail_mult * atr) in
  let chand_s = Ta.lowest trail_n low + (!trail_mult * atr) in
  (* the trail takes over from [trail_start] entry ATRs before breakeven *)
  let trail_start = 1.25 in
  let trailing_l =
    chand_l > Position.entry_price - (!trail_start * atr_at_entry)
    && chand_l < close
  in
  let trailing_s =
    chand_s < Position.entry_price + (!trail_start * atr_at_entry)
    && chand_s > close
  in
  (* the first stop stays until the trail works, so one of them always does *)
  exit_long
    "2NL"
    (Stop lx2n)
    (Position.is_long && (Position.entry_price > se || not trailing_l));
  exit_long "TRL" (Stop chand_l) (Position.is_long && trailing_l);
  exit_short
    "2NS"
    (Stop sx2n)
    (Position.is_short && (Position.entry_price < le || not trailing_s)
    );
  exit_short "TRS" (Stop chand_s) (Position.is_short && trailing_s);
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
  observe chand_l "chand_l";
  observe chand_s "chand_s"
;;

let () = Command.run strategy
