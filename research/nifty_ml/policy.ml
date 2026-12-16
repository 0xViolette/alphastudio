(* Each row comes from a model using only information through this close.
   The native engine handles the following bar, costs and actual positions. *)
let strategy (module S : RheoTrading.Strategy.S) =
  let open S in
  let rows =
    In_channel.with_open_text
      (Sys.getenv "NIFTY_POLICY")
      In_channel.input_lines
    |> List.map (fun line ->
      String.split_on_char ' ' line
      |> List.map float_of_string
      |> Array.of_list)
    |> Array.of_list
  in
  let col j =
    gmap
      (function
        | None -> None
        | Some t -> Some rows.(int_of_float t).(j))
      tick
  in
  let open S.Ops in
  let side = col 0
  and level = col 1
  and atr = col 2
  and force = col 3 in
  let horizon = col 4
  and floor_l = col 5
  and ceil_s = col 6 in
  let eq = Account.initial_balance + Account.realised_pnl in
  let lots =
    max
      !1.
      (round
         (min
            (eq * !0.009 / (!2. * atr * lot_size))
            (eq * !3. / (close * lot_size))))
  in
  let flat = Position.is_flat && force < !0.5 in
  enter_long "Buy" lots (Stop level) (flat && side = !1.);
  enter_short "Sell" lots (Stop level) (flat && side = !(-1.));
  enter_long "BuyM" lots Market (flat && side = !2.);
  enter_short "SellM" lots Market (flat && side = !(-2.));
  let risk = !2. * value_when Position.entered_trade (delay 1 atr) in
  let ls = max floor_l (Position.entry_price - risk) in
  let ss = min ceil_s (Position.entry_price + risk) in
  let timed =
    Ta.bars_since Position.entered_trade >= horizon - !1.
    || force > !0.5
  in
  let xl = timed || ls >= close
  and xs = timed || ss <= close in
  exit_long "TimeL" Market (Position.is_long && xl);
  exit_short "TimeS" Market (Position.is_short && xs);
  exit_long
    "StopL"
    (Stop ls)
    (Position.is_long
     && ls < close
     && force < !0.5
     && Ta.bars_since Position.entered_trade < horizon - !1.);
  exit_short
    "StopS"
    (Stop ss)
    (Position.is_short
     && ss > close
     && force < !0.5
     && Ta.bars_since Position.entered_trade < horizon - !1.);
  observe side "side"
;;

let () = Command.run strategy
