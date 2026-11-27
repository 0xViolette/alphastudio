(* Live and backtest take the same decisions. A seeded tick stream is driven
   through the engine with the simulated venue; the signal bars it builds are
   then run through the backtest. Every bar's triggers - order id, side,
   trigger price and lots - must agree.

   Within each bar the ticks walk the path the backtest assumes (open, the
   nearer extreme, the other extreme, close), so both see the same order of
   events. The index follows the price, so the ATM pair switches often. Legs
   are quoted with no spread. The strategies avoid entry prices and account
   values, which legitimately differ: live fills at the tick that crossed a
   level and pays option fees. *)
open RheoTrading
open RheoLive
open Port

let expiry = "26DEC"
let t0 = 1_800_000_000.
let bar_seconds = 1800.

let config =
  {
    Engine.expiry;
    strike_step = 100.;
    initial_balance = 1e9;
    bar_seconds;
    grace = 2.;
    stale_after = Float.infinity;
    rolls = [];
    execution =
      {
        lot_size = 65.;
        tick = 0.05;
        limit_ticks = 2.;
        timeout = 5.;
        max_reprices = 3;
        max_completions = 3;
        costs = Costs.default_params;
      };
  }

let round2 x = Float.round (x *. 20.) /. 20.

(* seeded bars: [n] of them, each (open, high, low, close) *)
let bars seed n =
  let rng = Random.State.make [| seed |] in
  let rec go i prev acc =
    if i = n then List.rev acc
    else
      let gap = if Random.State.int rng 10 = 0 then Random.State.float rng 80. -. 40. else 0. in
      let o = round2 (prev +. gap) in
      let c = round2 (o +. Random.State.float rng 120. -. 60.) in
      let h = round2 (Float.max o c +. Random.State.float rng 40.) in
      let l = round2 (Float.min o c -. Random.State.float rng 40.) in
      go (i + 1) c ((o, h, l, c) :: acc)
  in
  go 0 25000. []

(* prices from [a] to [b] in steps of about one point, [a] excluded *)
let walk a b =
  let n = max 1 (Float.to_int (Float.abs (b -. a))) in
  List.init n (fun i -> round2 (a +. ((b -. a) *. Float.of_int (i + 1) /. Float.of_int n)))

let path (o, h, l, c) =
  let first, second = if h -. o <= o -. l then (h, l) else (l, h) in
  (o :: walk o first) @ walk first second @ walk second c

let quote time instrument mid = Quote { time; instrument; bid = Some mid; ask = Some mid }

(* one synthetic tick at [price]. While the ATM pair stays, its call quote
   makes the tick; when the ATM moves, the new pair is quoted first and the
   index move makes the tick. *)
let tick =
  let atm = ref nan in
  fun time price ->
    let strike = Float.floor ((price /. 100.) +. 0.5) *. 100. in
    let call = quote time { expiry; strike; right = Call } (price -. strike +. 100.) in
    if strike = !atm then [ call; Index { time; price } ]
    else (
      atm := strike;
      [ quote time { expiry; strike; right = Put } 100.; call; Index { time; price } ])

let inputs bars =
  List.concat
    (List.mapi
       (fun i bar ->
         let start = t0 +. (Float.of_int i *. bar_seconds) in
         let prices = path bar in
         let dt = (bar_seconds -. 10.) /. Float.of_int (List.length prices) in
         List.concat (List.mapi (fun j p -> tick (start +. (Float.of_int j *. dt)) p) prices)
         @ [ Clock (start +. bar_seconds +. 2.) ])
       bars)

(* channel breakouts that reverse, with trailing exits *)
let breakout (module S : Strategy.S) =
  let open S in
  let open Ops in
  let up = Ta.highest 10 high and down = Ta.lowest 10 low in
  let trend = Ta.ema 20 close in
  let lots = floor (close / !10000.) in
  exit_short "cover" (Stop (Ta.highest 5 high)) Position.is_short;
  enter_long "long" lots (Stop up) (close > trend);
  exit_long "sell" (Stop (Ta.lowest 5 low)) Position.is_long;
  enter_short "short" !3. (Stop down) (close < trend)

(* limit entries, market exits after a few bars *)
let fader (module S : Strategy.S) =
  let open S in
  let open Ops in
  let held = Ta.bars_since Position.entered_trade in
  enter_long "buy dip" !1. (Limit (close - !25.)) (Position.is_flat && close < pre close);
  enter_short "sell rip" !2. (Limit (close + !25.)) (Position.is_flat && close > pre close);
  exit_long "time out long" Market (Position.is_long && held >= !3.);
  exit_short "time out short" Market (Position.is_short && held >= !3.)

let failures = ref 0

let parity name strategy seed =
  let generated = bars seed 1500 in
  let r = Parity.run config strategy (inputs generated) in
  if r.alerts <> [] then (
    incr failures;
    Printf.eprintf "%s: alerts: %s\n" name (String.concat "; " r.alerts));
  let built = List.map (fun (b : Bar.t) -> (b.open_, b.high, b.low, b.close)) r.bars in
  if built <> generated then (
    incr failures;
    Printf.eprintf "%s: live bars differ from the generated bars\n" name);
  if List.length r.live < 50 then (
    incr failures;
    Printf.eprintf "%s: only %d fills, too few to compare\n" name (List.length r.live));
  match Parity.first_difference (r.live, r.backtest) with
  | None -> Printf.printf "%s: %d fills agree\n" name (List.length r.live)
  | Some (l, b) ->
      incr failures;
      Printf.eprintf "%s: first difference\n  live:     %s\n  backtest: %s\n" name l b

let () =
  parity "breakout" breakout 1;
  parity "breakout" breakout 2;
  parity "fader" fader 3;
  if !failures > 0 then exit 1
