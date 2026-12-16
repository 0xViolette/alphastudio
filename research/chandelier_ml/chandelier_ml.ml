let strategy (module S : RheoTrading.Strategy.S) =
  let open S in
  (* Rows are computed at the bar close. Replaying history on a roll
     uses the same causal decisions at the original bar indices. *)
  let rows =
    In_channel.with_open_text
      (Sys.getenv "CHANDELIER_TRAIL")
      In_channel.input_lines
    |> List.map (fun line ->
      String.split_on_char ' ' line
      |> List.map float_of_string
      |> Array.of_list)
    |> Array.of_list
  in
  let at j =
    gmap
      (function
        | None -> None
        | Some t -> Some rows.(int_of_float t).(j))
      tick
  in
  let open S.Ops in
  let start_l = at 0
  and start_s = at 1 in
  let width_l = at 2
  and width_s = at 3 in
  let force = at 4 > !0.5 in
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
  let trail_n = 22 in
  let chand_l = Ta.highest trail_n high - (width_l * atr) in
  let chand_s = Ta.lowest trail_n low + (width_s * atr) in
  (* Used only in the continuous futures simulation, never on options. *)
  exit_long "Expiry L" Market (Position.is_long && force);
  exit_short "Expiry S" Market (Position.is_short && force);
  exit_long "2NL" (Stop lx2n) (Position.is_long && not force);
  exit_long
    "TRL"
    (Stop chand_l)
    (Position.is_long
     && (not force)
     && chand_l > Position.entry_price - (start_l * atr_at_entry)
     && chand_l < close);
  exit_short "2NS" (Stop sx2n) (Position.is_short && not force);
  exit_short
    "TRS"
    (Stop chand_s)
    (Position.is_short
     && (not force)
     && chand_s < Position.entry_price + (start_s * atr_at_entry)
     && chand_s > close);
  exit_short "LE cover" (Stop le) (bullish && not force);
  enter_long "LE" tradecon (Stop le) (bullish && not force);
  exit_long "SE cover" (Stop se) (bearish && not force);
  enter_short "SE" tradecon (Stop se) (bearish && not force);
  observe start_l "start_l";
  observe start_s "start_s";
  observe width_l "width_l";
  observe width_s "width_s";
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
