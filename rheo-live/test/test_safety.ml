(* Persistence and safety: the event log, restarts, stale quotes,
   reconciliation, halts and rollover. *)
open RheoTrading
open RheoLive
open Port
open Scenario

let logged commands = List.filter_map (function Log e -> Some e | _ -> None) commands
let fill_ids commands = List.map (fun (f : Order.fill) -> f.id) (fills commands)
let position engine = Broker.signed_net_lots (Engine.broker engine)

(* enter long at t1 through the simulated venue, then close that bar *)
let entered = first_bar @ [ price t1 25000. 25060.; Clock (t0 +. 3602.) ]

let test_log_round_trip () =
  let entries =
    [
      Bar_stepped { timestamp = 1800001800L; open_ = 25000.5; high = 25010.; low = 24990.; close = 25001.25 };
      Filled
        {
          fill = { id = "long"; side = Buy; price = 25061.; trigger_price = 25050.; lots = 1.; fees = 123.456789 };
          pair = { expiry; strike = 25000. };
          opens = true;
        };
      Rolled { gap = 118.35; expiry = "27JAN" };
      Halted "reconciliation mismatch";
      Reset;
    ]
  in
  let path = Filename.temp_file "event_log" ".ndjson" in
  Sys.remove path;
  Event_log.append path ~strategy:"abc" (List.filteri (fun i _ -> i < 2) entries);
  Event_log.append path ~strategy:"abc" (List.filteri (fun i _ -> i >= 2) entries);
  let header, loaded = Event_log.load path in
  Sys.remove path;
  check_str "log strategy" header.strategy "abc";
  if loaded <> entries then fail "log: entries changed in the round trip"

(* a restored engine has the same ledger and takes the same decisions *)
let test_restart () =
  let engine, commands = sim long_breakout entered in
  let restored = Engine.restore config long_breakout (logged commands) in
  check "restart position" (position restored) (position engine);
  check "restart cash" (Broker.cash (Engine.broker restored)) (Broker.cash (Engine.broker engine));
  check "restart entry" (Option.get (Broker.entry_price (Engine.broker restored))) 25061.;
  if Engine.held restored <> Engine.held engine then fail "restart: held pair differs";
  let later = market (t0 +. 3700.) ~index:25000. ~strike:25000. 24940. @ [ Clock (t0 +. 5402.) ] in
  let run e = fill_ids (Sim_venue.drive (Sim_venue.create ()) e later) in
  let a = run engine and b = run restored in
  if a <> [ "exit" ] || b <> a then fail "restart: decisions differ after the restart"

let test_stale_quotes () =
  let config = { config with stale_after = 5. } in
  let engine = Engine.create config long_breakout in
  let venue = Sim_venue.create () in
  let drive inputs = Sim_venue.drive venue engine inputs in
  let setup = drive (first_bar @ [ Clock (t0 +. 1808.) ]) in
  if not (List.mem "paused: stale quotes" (alerts setup)) then fail "stale: no pause alert";
  (* the call is fresh but the put is not: no trade *)
  let stale = drive [ price t1 25000. 25060. ] in
  if places stale <> [] then fail "stale: traded on a stale put";
  (* the put refreshes: the tick it makes triggers *)
  let fresh = drive [ quote (t1 +. 1.) (put 25000.) 100.; Clock (t1 +. 2.) ] in
  if List.length (places fresh) <> 1 then fail "stale: no trade once fresh";
  if not (List.mem "resumed: quotes fresh" (alerts fresh)) then fail "stale: no resume alert"

(* a mismatch halts and blocks even exits; once positions agree again an exit
   is allowed but entries stay blocked *)
let test_reconciliation () =
  let engine = Engine.create config long_breakout in
  let venue = Sim_venue.create () in
  let drive inputs = Sim_venue.drive venue engine inputs in
  ignore (drive entered);
  let mismatch = drive [ Positions [] ] in
  (match alerts mismatch with
  | [ a ] -> check_str "mismatch alert" a "halted: reconciliation mismatch"
  | _ -> fail "reconciliation: want one alert");
  let blocked = drive [ price (t0 +. 3700.) 25000. 24940. ] in
  if places blocked <> [] then fail "reconciliation: exited while positions disagree";
  let agreed = drive [ Positions [ (call 25000., 65); (put 25000., -65) ] ] in
  if alerts agreed <> [] then fail "reconciliation: alert on agreement";
  let exit = drive [ price (t0 +. 3701.) 25000. 24930. ] in
  if List.length (places exit) <> 1 then fail "reconciliation: no exit once positions agree";
  check "reconciled exit position" (position engine) 0.;
  let entry = drive [ price (t0 +. 3702.) 25000. 25100.; Clock (t0 +. 5402.) ] in
  if places entry <> [] then fail "reconciliation: entered while halted";
  if Engine.halted engine = None then fail "reconciliation: halt cleared by itself"

let jan strike right = { expiry = "27JAN"; strike; right }
(* the roll falls in the third bar, once the exit is working *)
let roll_at = t0 +. 4800.
let roll_config = { config with rolls = [ { at = roll_at; expiry = "27JAN" } ] }

(* the next month's pair, quoted 120 above the current one *)
let jan_quotes time =
  [ quote time (jan 25000. Put) 100.; quote time (jan 25000. Call) (25180. -. 25000. +. 100.) ]

let test_rollover () =
  let engine = Engine.create roll_config long_breakout in
  let venue = Sim_venue.create () in
  let drive inputs = Sim_venue.drive venue engine inputs in
  let before = drive entered in
  let rolled = drive (jan_quotes (roll_at -. 10.) @ [ Clock roll_at ]) in
  (match List.filter_map (function Log (Rolled r) -> Some r.gap | Log (Filled f) -> Some f.fill.lots | _ -> None) rolled with
  | [ gap; 1.; 1. ] -> check "roll gap" gap 120.
  | _ -> fail "rollover: want a roll entry then two fills");
  check_str "rolled expiry" (Engine.expiry engine) "27JAN";
  (match Engine.held engine with
  | Some p -> check_str "rolled pair" p.expiry "27JAN"
  | None -> fail "rollover: no held pair");
  check "rolled position" (position engine) 1.;
  (* the strategy's entry moves by the gap: 25061 bought, + 120 *)
  check "rolled entry" (Option.get (Broker.entry_price (Engine.broker engine))) 25181.;
  (* until the bar closes, the exit stop is the shifted 24950 + 120 = 25070 *)
  let held = drive [ quote (roll_at +. 100.) (jan 25000. Call) (25075. -. 25000. +. 100.) ] in
  if places held <> [] then fail "rollover: exit fired above its shifted stop";
  let exit = drive [ quote (roll_at +. 101.) (jan 25000. Call) (25065. -. 25000. +. 100.); Clock (t0 +. 5402.) ] in
  if List.length (places exit) <> 1 then fail "rollover: shifted exit did not fire";
  if fill_ids (before @ exit) <> [ "long"; "ROLLOVER_SQUAREOFF"; "ROLLOVER_REENTRY"; "exit" ] then
    fail "rollover: unexpected fills";
  (match List.filter_map (function Bar_closed r -> Some r | _ -> None) exit with
  | [ r ] -> check "report gap" (Option.value r.roll_gap ~default:nan) 120.
  | _ -> fail "rollover: want one bar");
  (* a restart after the roll rebuilds the same state *)
  let restored = Engine.restore roll_config long_breakout (logged (before @ rolled @ held @ exit)) in
  check_str "restored expiry" (Engine.expiry restored) "27JAN";
  check "restored position" (position restored) (position engine)

(* the close fills but the re-entry is refused: halt flat, and stay halted
   across a restart until reset *)
let test_failed_reentry () =
  let inputs =
    first_bar
    @ [
        price t1 25000. 25060.;
        Margin { id = "e1"; ok = true };
        update "e2" [ leg_fill (call 25000.) 65 161.5; leg_fill (put 25000.) 65 99.5 ];
      ]
    @ jan_quotes (roll_at -. 10.)
    @ [
        Clock roll_at;
        update "e3" [ leg_fill (call 25000.) 65 160.5; leg_fill (put 25000.) 65 100.5 ];
        Margin { id = "e4"; ok = false };
      ]
  in
  let engine, commands = manual ~config:roll_config long_breakout inputs in
  (match Engine.halted engine with
  | Some r -> check_str "reentry halt" r "margin check failed on ROLLOVER_REENTRY"
  | None -> fail "reentry: not halted");
  check "reentry position" (position engine) 0.;
  if Engine.held engine <> None then fail "reentry: still holds a pair";
  let entries = logged commands in
  let restored = Engine.restore roll_config long_breakout entries in
  if Engine.halted restored = None then fail "reentry: halt lost on restart";
  let reset = Engine.reset restored in
  if Engine.halted restored <> None then fail "reentry: reset did not clear the halt";
  (match reset with Log Reset -> () | _ -> fail "reentry: reset not logged");
  let again = Engine.restore roll_config long_breakout (entries @ [ Reset ]) in
  if Engine.halted again <> None then fail "reentry: reset lost on restart"

let () =
  test_log_round_trip ();
  test_restart ();
  test_stale_quotes ();
  test_reconciliation ();
  test_rollover ();
  test_failed_reentry ();
  if !failures = 0 then print_endline "All live safety checks passed."
  else (
    Printf.eprintf "%d live safety check(s) failed.\n" !failures;
    exit 1)
