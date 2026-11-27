(* Shared scenario helpers for the live engine tests. Each ATM pair is quoted
   with the put's mid at 100 and a one-point spread on both legs, so the
   synthetic at strike K is K + call mid - 100, and buying the synthetic at
   the touch costs its mid + 1 (selling: mid - 1). *)
open RheoTrading
open RheoLive
open Port

let failures = ref 0

let fail fmt =
  Printf.ksprintf
    (fun s ->
      incr failures;
      prerr_endline s)
    fmt

let check label got want =
  if Float.abs (got -. want) > 1e-9 then fail "%s: got %.10g, want %.10g" label got want

let check_str label got want = if got <> want then fail "%s: got %S, want %S" label got want
let expiry = "26DEC"
let t0 = 1_800_000_000. (* a bar boundary *)
let call strike = { expiry; strike; right = Call }
let put strike = { expiry; strike; right = Put }
let quote time instrument mid = Quote { time; instrument; bid = Some (mid -. 0.5); ask = Some (mid +. 0.5) }

(* move the synthetic at [strike] to [price] *)
let price time strike price = quote time (call strike) (price -. strike +. 100.)

(* index at [index], both legs of its ATM pair quoted at synthetic [price] *)
let market time ~index ~strike p =
  [ quote time (put strike) 100.; price time strike p; Index { time; price = index } ]

let config =
  {
    Engine.expiry;
    strike_step = 100.;
    initial_balance = 1_000_000.;
    bar_seconds = 1800.;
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

let fills commands =
  List.concat_map (function Bar_closed r -> r.Bar_report.fills | _ -> []) commands

(* each placed order's legs *)
let places commands = List.filter_map (function Place { legs; _ } -> Some legs | _ -> None) commands
let alerts commands = List.filter_map (function Alert a -> Some a | _ -> None) commands
let bars commands = List.filter_map (function Bar_closed r -> Some r.bar | _ -> None) commands

(* drive with the simulated venue *)
let sim ?(config = config) ?margin_ok strategy inputs =
  let engine = Engine.create config strategy in
  let commands = Sim_venue.drive (Sim_venue.create ?margin_ok ()) engine inputs in
  (engine, commands)

(* drive with no venue: replies are scripted in [inputs] *)
let manual ?(config = config) strategy inputs =
  let engine = Engine.create config strategy in
  (engine, List.concat_map (Engine.handle engine) inputs)

(* the first bar installs the orders; trading starts in the second *)
let first_bar = market t0 ~index:25000. ~strike:25000. 25000. @ [ Clock (t0 +. 1802.) ]
let t1 = t0 +. 1803.

let long_breakout (module S : Strategy.S) =
  let open S in
  let open Ops in
  enter_long "long" !1. (Stop !25050.) Position.is_flat;
  exit_long "exit" (Stop !24950.) Position.is_long

let update id fills = Order_update { id; fills; closed = true }
let leg_fill instrument filled avg_price = { instrument; filled; avg_price }
