(* Small strategies the tests run, in OCaml and (through strategies.exe) in
   Python. *)
open RheoTrading

(* the golden transcript's: stops on both sides, with exits *)
let golden (module S : Strategy.S) =
  let open S in
  let open Ops in
  let always = !1. > !0. in
  observe close "close";
  exit_long "exit long" (Stop !24950.) Position.is_long;
  enter_short "short" !2. (Stop !24950.) always;
  exit_short "exit short" (Stop !25100.) Position.is_short;
  enter_long "long" !2. (Stop !25050.) always
;;

(* one lot long above 25050, out below 24950 *)
let long_breakout (module S : Strategy.S) =
  let open S in
  let open Ops in
  enter_long "long" !1. (Stop !25050.) Position.is_flat;
  exit_long "exit" (Stop !24950.) Position.is_long
;;

(* short below 24950, then reverse long above 25150 *)
let reversal (module S : Strategy.S) =
  let open S in
  let open Ops in
  enter_short "short" !1. (Stop !24950.) Position.is_flat;
  enter_long "long" !1. (Stop !25150.) Position.is_short
;;

(* short below 24950; then a cover and a long entry at the same level *)
let same_tick (module S : Strategy.S) =
  let open S in
  let open Ops in
  enter_short "short" !1. (Stop !24950.) Position.is_flat;
  exit_short "cover" (Stop !25050.) Position.is_short;
  enter_long "long" !1. (Stop !25050.) Position.is_short
;;

(* channel breakouts that reverse, with trailing exits *)
let breakout (module S : Strategy.S) =
  let open S in
  let open Ops in
  let up = Ta.highest 10 high
  and down = Ta.lowest 10 low in
  let trend = Ta.ema 20 close in
  let lots = floor (close / !10000.) in
  exit_short "cover" (Stop (Ta.highest 5 high)) Position.is_short;
  enter_long "long" lots (Stop up) (close > trend);
  exit_long "sell" (Stop (Ta.lowest 5 low)) Position.is_long;
  enter_short "short" !3. (Stop down) (close < trend)
;;

(* limit entries, market exits after a few bars *)
let fader (module S : Strategy.S) =
  let open S in
  let open Ops in
  let held = Ta.bars_since Position.entered_trade in
  enter_long
    "buy dip"
    !1.
    (Limit (close - !25.))
    (Position.is_flat && close < pre close);
  enter_short
    "sell rip"
    !2.
    (Limit (close + !25.))
    (Position.is_flat && close > pre close);
  exit_long "time out long" Market (Position.is_long && held >= !3.);
  exit_short "time out short" Market (Position.is_short && held >= !3.)
;;

(* trades nothing: the indicators and sizing that `analytics check-signals`
   works out again in Python (analytics/diagnostics.py), with numbers of their
   own, so a traded strategy's can change freely *)
let indicators (module S : Strategy.S) =
  let open S in
  let open Ops in
  let le = Ta.highest 10 high + !0.05
  and se = Ta.lowest 10 low - !0.05 in
  let atr1 = Ta.sma 20 Ta.tr in
  let atr = Ta.ema 20 atr1 in
  let equity =
    (Account.initial_balance + Account.realised_pnl) * !2.
  in
  let by_risk = floor (equity * !0.01 / (!2. * atr * lot_size))
  and by_value price = floor (equity / (price * lot_size)) in
  observe atr1 "atr1";
  observe atr "atr";
  observe (Ta.ema 65 close) "mov";
  observe
    (max (min by_risk (min (by_value le) (by_value se))) !1.)
    "tradecon";
  observe le "le";
  observe se "se";
  observe (Ta.highest 22 high - (!2. * atr)) "chand_l";
  observe (Ta.lowest 22 low + (!2. * atr)) "chand_s"
;;

let all =
  [ "golden", golden
  ; "long_breakout", long_breakout
  ; "reversal", reversal
  ; "same_tick", same_tick
  ; "breakout", breakout
  ; "fader", fader
  ; "indicators", indicators
  ]
;;
