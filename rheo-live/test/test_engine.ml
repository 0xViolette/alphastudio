(* Scripted input streams through the live engine; Scenario describes how
   the market is quoted. *)
open RheoTrading
open RheoLive
open Port
open Scenario

let test_units () =
  let q = Quotes.create ~expiry ~strike_step:100. in
  Quotes.set_index q 24149.;
  check "atm below half" (Option.get (Quotes.atm_strike q)) 24100.;
  Quotes.set_index q 24150.;
  check "atm at half" (Option.get (Quotes.atm_strike q)) 24200.;
  check "boundary inside" (Bars.boundary ~seconds:1800. (t0 +. 1799.)) (t0 +. 1800.);
  check "boundary on edge" (Bars.boundary ~seconds:1800. (t0 +. 1800.)) (t0 +. 3600.)

(* a tick far through the stop: the trigger is the stop level, the execution
   the ATM pair's touch *)
let test_gap_through_stop () =
  let engine, commands =
    sim long_breakout (first_bar @ [ price t1 25000. 25090.; Clock (t0 +. 3602.) ])
  in
  match fills commands with
  | [ f ] ->
      check "gap fill price" f.price 25091.;
      check "gap trigger" f.trigger_price 25050.;
      check "gap lots" f.lots 1.;
      check "gap position" (Broker.signed_net_lots (Engine.broker engine)) 1.;
      check "held strike" (Option.get (Engine.held engine)).strike 25000.;
      if f.fees <= 0. then fail "gap: no fees charged"
  | fs -> fail "gap: %d fills, want 1" (List.length fs)

(* the ATM moves mid-bar: the series switches pair and the entry trades the
   new ATM pair *)
let test_atm_switch () =
  let engine, commands =
    sim long_breakout
      (first_bar
      @ [ price t1 25000. 25020. ]
      @ market (t1 +. 1.) ~index:25060. ~strike:25100. 25040.
      @ [ price (t1 +. 2.) 25100. 25070.; Clock (t0 +. 3602.) ])
  in
  (match bars commands with
  | [ _; b ] ->
      check "switch bar open" b.open_ 25020.;
      check "switch bar high" b.high 25070.;
      check "switch bar low" b.low 25020.
  | bs -> fail "switch: %d bars, want 2" (List.length bs));
  (match places commands with
  | [ legs ] -> List.iter (fun (l : leg) -> check "entry strike" l.instrument.strike 25100.) legs
  | ps -> fail "switch: %d orders, want 1" (List.length ps));
  check "switch held" (Option.get (Engine.held engine)).strike 25100.

(* short from the first trade; a long entry then closes the held pair and
   opens the current ATM pair *)
let test_reversal () =
  let strategy (module S : Strategy.S) =
    let open S in
    let open Ops in
    enter_short "short" !1. (Stop !24950.) Position.is_flat;
    enter_long "long" !1. (Stop !25150.) Position.is_short
  in
  let engine, commands =
    sim strategy
      (first_bar
      @ [ price t1 25000. 24940.; Clock (t0 +. 3602.) ]
      @ [
          (* the index moves first; the old pair reprices, then the new ATM
             pair is quoted and its tick triggers *)
          Index { time = t0 +. 3700.; price = 25160. };
          price (t0 +. 3700.) 25000. 25160.;
          quote (t0 +. 3700.) (put 25200.) 100.;
          price (t0 +. 3700.) 25200. 25160.;
          Clock (t0 +. 5402.);
        ])
  in
  let strikes =
    List.map (List.map (fun (l : leg) -> (l.instrument.strike, l.side))) (places commands)
  in
  if
    strikes
    <> [
         [ (25000., Order.Sell); (25000., Buy) ];
         [ (25000., Buy); (25000., Sell) ];
         [ (25200., Buy); (25200., Sell) ];
       ]
  then fail "reversal: unexpected orders";
  (match fills commands with
  | [ s; c; o ] ->
      check "short fill" s.price 24939.;
      check "close fill" c.price 25161.;
      check "open fill" o.price 25161.;
      check "close lots" c.lots 1.;
      check "open lots" o.lots 1.
  | fs -> fail "reversal: %d fills, want 3" (List.length fs));
  check "reversal position" (Broker.signed_net_lots (Engine.broker engine)) 1.;
  check "reversal held" (Option.get (Engine.held engine)).strike 25200.

(* two orders cross on one tick: they execute one after the other, in the
   backtest's order *)
let test_same_tick () =
  let strategy (module S : Strategy.S) =
    let open S in
    let open Ops in
    enter_short "short" !1. (Stop !24950.) Position.is_flat;
    exit_short "cover" (Stop !25050.) Position.is_short;
    enter_long "long" !1. (Stop !25050.) Position.is_short
  in
  let engine, commands =
    sim strategy
      (first_bar
      @ [ price t1 25000. 24940.; Clock (t0 +. 3602.); price (t0 +. 3700.) 25000. 25060.; Clock (t0 +. 5402.) ])
  in
  let ids = List.map (fun (f : Order.fill) -> (f.id, f.lots)) (fills commands) in
  if ids <> [ ("short", 1.); ("cover", 1.); ("long", 1.) ] then fail "same tick: unexpected fills";
  check "same tick position" (Broker.signed_net_lots (Engine.broker engine)) 1.

(* ticks stamped after the bar's end wait for its close *)
let test_grace () =
  let _, commands =
    manual long_breakout
      (market t0 ~index:25000. ~strike:25000. 25000.
      @ [ price (t0 +. 1799.) 25000. 25010.; price (t0 +. 1800.5) 25000. 25030.; Clock (t0 +. 1801.) ])
  in
  if bars commands <> [] then fail "grace: closed before the grace period";
  let _, commands =
    manual long_breakout
      (market t0 ~index:25000. ~strike:25000. 25000.
      @ [ price (t0 +. 1799.) 25000. 25010.; price (t0 +. 1800.5) 25000. 25030.; Clock (t0 +. 1802.) ])
  in
  match bars commands with
  | [ b ] -> check "grace close" b.close 25010.
  | bs -> fail "grace: %d bars, want 1" (List.length bs)


(* the call fills, the put does not; completion tries run out and the engine
   halts without booking an unmatched fill *)
let test_leg_completion () =
  let trigger = first_bar @ [ price t1 25000. 25060. ] in
  (* e1 is the margin check, e2 the pair order *)
  let inputs =
    trigger
    @ [
        Margin { id = "e1"; ok = true };
        update "e2" [ leg_fill (call 25000.) 65 161.; leg_fill (put 25000.) 0 0. ];
        update "e3" [];
        update "e4" [];
        update "e5" [];
      ]
  in
  let engine, commands = manual long_breakout inputs in
  (match places commands with
  | [ pair; c1; _; _ ] ->
      check "pair legs" (Float.of_int (List.length pair)) 2.;
      (match c1 with
      | [ l ] ->
          if l.instrument <> put 25000. || l.side <> Sell || l.qty <> 65 then
            fail "completion: wrong leg"
      | _ -> fail "completion: want one leg")
  | ps -> fail "completion: %d orders, want 4" (List.length ps));
  (match alerts commands with
  | [ a ] -> check_str "completion alert" a "halted: leg completion exhausted on long"
  | _ -> fail "completion: want one alert");
  check "completion position" (Broker.signed_net_lots (Engine.broker engine)) 0.;
  if Engine.halted engine = None then fail "completion: not halted";
  (* a halted engine ignores further triggers *)
  let more = List.concat_map (Engine.handle engine) [ price (t1 +. 10.) 25000. 25100. ] in
  if places more <> [] then fail "halted engine placed an order"

(* a completion that fills ends the step with one matched fill *)
let test_leg_completion_fills () =
  let inputs =
    first_bar
    @ [
        price t1 25000. 25060.;
        Margin { id = "e1"; ok = true };
        update "e2" [ leg_fill (call 25000.) 65 161.; leg_fill (put 25000.) 0 0. ];
        update "e3" [ leg_fill (put 25000.) 65 99. ];
        Clock (t0 +. 3602.);
      ]
  in
  let engine, commands = manual long_breakout inputs in
  (match fills commands with
  | [ f ] ->
      check "completed price" f.price (25000. +. 161. -. 99.);
      check "completed lots" f.lots 1.
  | fs -> fail "completion fills: %d fills, want 1" (List.length fs));
  check "completed position" (Broker.signed_net_lots (Engine.broker engine)) 1.

(* nothing fills: cancel after the timeout, reprice, and halt after three *)
let test_reprice_exhausted () =
  let rec rounds n now =
    if n > 4 then []
    else
      let id = Printf.sprintf "e%d" (n + 1) in
      Clock (now +. 5.) :: update id [] :: rounds (n + 1) (now +. 5.)
  in
  let inputs = first_bar @ [ price t1 25000. 25060.; Margin { id = "e1"; ok = true } ] @ rounds 1 t1 in
  let engine, commands = manual long_breakout inputs in
  let cancels = List.filter (function Cancel _ -> true | _ -> false) commands in
  check "reprice orders" (Float.of_int (List.length (places commands))) 4.;
  check "reprice cancels" (Float.of_int (List.length cancels)) 4.;
  (match alerts commands with
  | [ a ] -> check_str "reprice alert" a "halted: reprices exhausted on long"
  | _ -> fail "reprice: want one alert");
  check "reprice position" (Broker.signed_net_lots (Engine.broker engine)) 0.

let test_margin_rejected () =
  let engine, commands = sim ~margin_ok:false long_breakout (first_bar @ [ price t1 25000. 25060. ]) in
  if places commands <> [] then fail "margin: an order was placed";
  if Engine.halted engine = None then fail "margin: not halted"

let test_margin_timeout () =
  let engine, commands =
    manual long_breakout (first_bar @ [ price t1 25000. 25060.; Clock (t1 +. 5.) ])
  in
  if places commands <> [] then fail "margin timeout: an order was placed";
  match Engine.halted engine with
  | Some r -> check_str "margin timeout reason" r "margin check timed out on long"
  | None -> fail "margin timeout: not halted"

let () =
  test_units ();
  test_margin_timeout ();
  test_gap_through_stop ();
  test_atm_switch ();
  test_reversal ();
  test_same_tick ();
  test_grace ();
  test_leg_completion ();
  test_leg_completion_fills ();
  test_reprice_exhausted ();
  test_margin_rejected ();
  if !failures = 0 then print_endline "All live engine checks passed."
  else (
    Printf.eprintf "%d live engine check(s) failed.\n" !failures;
    exit 1)
