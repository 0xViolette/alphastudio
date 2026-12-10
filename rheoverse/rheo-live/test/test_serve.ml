(* The strategy process (docs/protocol/strategy.md): its triggers, fills and
   rollovers, every rule it enforces, the golden transcript, and parity with
   the shadow backtest. *)
open RheoTrading
open RheoLive
open Protocol
open Fixtures

let failures = ref 0

let fail fmt =
  Printf.ksprintf
    (fun s ->
       incr failures;
       prerr_endline s)
    fmt
;;

let check label got want =
  if Float.abs (got -. want) > 1e-9
  then fail "%s: got %.10g, want %.10g" label got want
;;

let hello = Hello { v = 1; lot_size = 65.; capital = 1e6 }
let t0 = 1_800_001_800L

let bar ?(at = 0) price : Bar.t =
  Bar.point ~timestamp:(Int64.add t0 (Int64.of_int (at * 1800))) price
;;

let tick ?(exits_only = false) price = Tick { price; exits_only }

let fill ?(fees = 0.) id side ~price ~trigger lots : Order.fill =
  { id; side; price; trigger_price = trigger; lots; fees }
;;

(* the state and every reply after [inputs] *)
let run ?(strategy = golden) inputs =
  List.fold_left
    (fun (t, replies) input ->
       let t, outputs = Runtime.step t input in
       t, replies @ [ outputs ])
    (Runtime.create strategy, [])
    inputs
;;

let running = function
  | Runtime.Running r -> r
  | Waiting _ -> failwith "not running"
;;

let lots t = Ledger.signed_net_lots (running t).ledger

let entry t =
  Option.value ~default:nan (Ledger.entry_price (running t).ledger)
;;

let intents replies =
  List.concat_map
    (List.filter_map (function
       | Intent i -> Some (i.id, i.lots)
       | Stepped _ -> None))
    replies
;;

let check_intents label replies want =
  let got = intents replies in
  if got <> want
  then
    fail
      "%s: intents [%s], want [%s]"
      label
      (String.concat
         "; "
         (List.map (fun (i, l) -> Printf.sprintf "%s %g" i l) got))
      (String.concat
         "; "
         (List.map (fun (i, l) -> Printf.sprintf "%s %g" i l) want))
;;

(* flat with the stops installed, after one bar *)
let started = [ hello; Bar (bar 25000.) ]

let long_entered =
  started
  @ [ tick 25060.
    ; Executed
        { id = "long"
        ; fills = [ fill "long" Buy ~price:25061. ~trigger:25050. 2. ]
        }
    ]
;;

(* long, with the exit and the short entry installed by a bar *)
let long_held = long_entered @ [ Bar (bar ~at:1 25060.) ]

let test_blocked_in_own_direction () =
  let _, replies = run (long_held @ [ tick 25200. ]) in
  check_intents "long blocks long" replies [ "long", 2. ]
;;

let test_stop_and_reverse () =
  let t, replies =
    run
      (long_held
       @ [ tick 24940.
         ; Executed
             { id = "exit long"
             ; fills =
                 [ fill
                     "exit long"
                     Sell
                     ~price:24939.
                     ~trigger:24950.
                     2.
                 ]
             }
         ; tick 24940.
         ])
  in
  check_intents
    "stop and reverse"
    replies
    [ "long", 2.; "exit long", 2.; "short", 2. ];
  (* an entry's size follows the ledger: short 2 from long 2 was 4 lots *)
  check "flat after the exit" (lots t) 0.
;;

let test_partial () =
  let t, replies =
    run
      (long_held
       @ [ tick 24940.
         ; Executed
             { id = "exit long"
             ; fills =
                 [ fill
                     "exit long"
                     Sell
                     ~price:24939.
                     ~trigger:24950.
                     1.
                 ]
             }
         ; tick 24940.
         ])
  in
  (* half the exit filled: still long 1, so the short entry is 2 + 1 lots *)
  check_intents
    "partial exit"
    replies
    [ "long", 2.; "exit long", 2.; "short", 3. ];
  check "long 1 left" (lots t) 1.
;;

let test_exits_only () =
  let short_held =
    started
    @ [ tick 24940.
      ; Executed
          { id = "short"
          ; fills =
              [ fill "short" Sell ~price:24939. ~trigger:24950. 2. ]
          }
      ; Bar (bar ~at:1 24940.)
      ]
  in
  let _, replies =
    run
      (short_held
       @ [ tick ~exits_only:true 25060.
         ; tick ~exits_only:true 25110.
         ])
  in
  check_intents "exits only" replies [ "short", 2.; "exit short", 2. ];
  let _, replies = run (short_held @ [ tick 25060. ]) in
  check_intents "entries allowed" replies [ "short", 2.; "long", 4. ]
;;

let roll ?(fills = []) exit_price entry_price =
  Roll { exit_price; entry_price; fills }
;;

let squareoff lots =
  fill "ROLLOVER_SQUAREOFF" Sell ~price:25169. ~trigger:25170. lots
;;

let reentry lots =
  fill "ROLLOVER_REENTRY" Buy ~price:25271. ~trigger:25270. lots
;;

let test_roll () =
  let t, _ =
    run
      (long_held
       @ [ roll 25170. 25270. ~fills:[ squareoff 2.; reentry 2. ] ])
  in
  check "carried entry" (entry t) 25161.;
  check "carried lots" (lots t) 2.;
  let t, _ =
    run
      (long_held
       @ [ roll 25170. 25270. ~fills:[ squareoff 2.; reentry 1. ] ])
  in
  check "partial re-entry carries" (entry t) 25161.;
  let t, _ =
    run (long_held @ [ roll 25170. 25270. ~fills:[ squareoff 2. ] ])
  in
  check "re-entry failed: flat" (lots t) 0.;
  let t, _ =
    run (long_held @ [ roll 25170. 25270. ~fills:[ squareoff 1. ] ])
  in
  check "squareoff failed: no carry" (entry t) 25061.;
  (* flat: the working orders move by the gap *)
  let _, replies =
    run (started @ [ roll 25000. 25100.; tick 25110.; tick 25160. ])
  in
  check_intents "orders shifted" replies [ "long", 2. ];
  (* the gap reaches the strategy's next bar *)
  let _, replies =
    run (started @ [ roll 25000. 25100.; Bar (bar ~at:1 25100.) ])
  in
  match List.rev replies with
  | [ Stepped r ] :: _ ->
    if r.roll_gap <> Some 100.
    then fail "roll gap not in the bar record"
  | _ -> fail "no record after a roll"
;;

let rule label inputs =
  match run inputs with
  | _ -> fail "%s: accepted" label
  | exception Violation _ -> ()
;;

let test_rules () =
  rule "1: Hello first" [ Bar (bar 25000.) ];
  rule "1: version" [ Hello { v = 2; lot_size = 65.; capital = 1e6 } ];
  rule "1: Hello twice" [ hello; hello ];
  rule
    "2: input while an intent is outstanding"
    (started @ [ tick 25060.; tick 25060. ]);
  rule
    "2: Executed for another id"
    (started @ [ tick 25060.; Executed { id = "short"; fills = [] } ]);
  rule
    "3: Executed without an intent"
    (started @ [ Executed { id = "long"; fills = [] } ]);
  rule "4: bar not after the last" (started @ [ Bar (bar 25000.) ]);
  (* an empty Executed is a failed execution: allowed *)
  let t, _ =
    run
      (started @ [ tick 25060.; Executed { id = "long"; fills = [] } ])
  in
  check "failed execution leaves the ledger" (lots t) 0.
;;

(* the golden transcript (docs/protocol/strategy.golden.ndjson): with
   GOLDEN_UPDATE set, its replies are rewritten from this process *)
let golden_file = "../../../docs/protocol/strategy.golden.ndjson"

let test_golden () =
  let lines =
    In_channel.with_open_text golden_file In_channel.input_lines
  in
  let _, updated =
    List.fold_left
      (fun (t, out) line ->
         let json = Yojson.Safe.from_string line in
         let input = Yojson.Safe.Util.member "input" json in
         let t, outputs = Runtime.step t (input_of_yojson input) in
         (* as the line reads back, so an int64 is an int *)
         let reply =
           Yojson.Safe.from_string
             (Protocol.encode yojson_of_output outputs)
         in
         if
           Sys.getenv_opt "GOLDEN_UPDATE" = None
           && not
                (Yojson.Safe.equal
                   reply
                   (Yojson.Safe.Util.member "reply" json))
         then
           fail
             "golden: %s\n  replied %s"
             (Yojson.Safe.to_string input)
             (Yojson.Safe.to_string reply);
         t, `Assoc [ "input", input; "reply", reply ] :: out)
      (Runtime.create golden, [])
      lines
  in
  match Sys.getenv_opt "GOLDEN_UPDATE" with
  | Some path ->
    Out_channel.with_open_text path (fun oc ->
      List.iter
        (fun j -> output_string oc (Yojson.Safe.to_string j ^ "\n"))
        (List.rev updated))
  | None -> ()
;;

(* Parity: seeded bars, ticks walking each bar's assumed path, and every
   intent filled at once at its trigger. Each bar's fills (id, side,
   trigger, lots) must equal the shadow backtest's. *)

module Sh = Protocol.Shadow

let round2 x = Float.round (x *. 20.) /. 20.

let seeded seed n : Bar.t list =
  let rng = Random.State.make [| seed |] in
  let rec go i prev acc =
    if i = n
    then List.rev acc
    else (
      let gap =
        if Random.State.int rng 10 = 0
        then Random.State.float rng 80. -. 40.
        else 0.
      in
      let o = round2 (prev +. gap) in
      let c = round2 (o +. Random.State.float rng 120. -. 60.) in
      let h = round2 (Float.max o c +. Random.State.float rng 40.) in
      let l = round2 (Float.min o c -. Random.State.float rng 40.) in
      let b : Bar.t =
        { timestamp = Int64.add t0 (Int64.of_int (i * 1800))
        ; open_ = o
        ; high = h
        ; low = l
        ; close = c
        }
      in
      go (i + 1) c (b :: acc))
  in
  go 0 25000. []
;;

(* prices from [a] to [b] in steps of about one point, [a] excluded *)
let walk a b =
  let n = max 1 (Float.to_int (Float.abs (b -. a))) in
  List.init n (fun i ->
    round2 (a +. ((b -. a) *. Float.of_int (i + 1) /. Float.of_int n)))
;;

let path (b : Bar.t) =
  let first, second =
    if b.high -. b.open_ <= b.open_ -. b.low
    then b.high, b.low
    else b.low, b.high
  in
  (b.open_ :: walk b.open_ first)
  @ walk first second
  @ walk second b.close
;;

(* a tick, and every intent it and its re-offers trigger, filled at once *)
let rec offer t price =
  match Runtime.step t (tick price) with
  | t, [ Intent i ] ->
    let at = i.trigger_price in
    let filled = fill i.id i.side ~price:at ~trigger:at i.lots in
    let t, _ =
      Runtime.step t (Executed { id = i.id; fills = [ filled ] })
    in
    offer t price
  | t, _ -> t
;;

let decisions (r : Bar_record.t) =
  List.map
    (fun (f : Order.fill) ->
       Printf.sprintf
         "%Ld %s %s %.2f %g"
         r.bar.timestamp
         f.id
         (match f.side with
          | Buy -> "B"
          | Sell -> "S")
         f.trigger_price
         f.lots)
    r.fills
;;

let rich = { v = 1; lot_size = 65.; capital = 1e9 }

let parity ?(warm = 0) name strategy seed =
  let bars = seeded seed 1500 in
  let warmup = List.filteri (fun i _ -> i < warm) bars
  and trading = List.filteri (fun i _ -> i >= warm) bars in
  let t =
    List.fold_left
      (fun t b -> fst (Runtime.step t (Bar b)))
      (fst (Runtime.step (Runtime.create strategy) (Hello rich)))
      warmup
  and sh =
    List.fold_left
      (fun sh b -> fst (Runtime.Shadow.step sh (Sh.Warmup b)))
      (fst
         (Runtime.Shadow.step
            (Runtime.Shadow.create strategy)
            (Sh.Hello rich)))
      warmup
  in
  let step_bar (t, sh, live, shadow) b =
    let t = List.fold_left offer t (path b) in
    match
      Runtime.step t (Bar b), Runtime.Shadow.step sh (Sh.Bar b)
    with
    | (t, [ Stepped l ]), (sh, [ Sh.Record s ]) ->
      ( t
      , sh
      , List.rev_append (decisions l) live
      , List.rev_append (decisions s) shadow )
    | _ -> failwith "a bar without a record"
  in
  let _, _, live, shadow =
    List.fold_left step_bar (t, sh, [], []) trading
  in
  let live = List.rev live
  and shadow = List.rev shadow in
  let rec first = function
    | a :: x, b :: y -> if a = b then first (x, y) else Some (a, b)
    | a :: _, [] -> Some (a, "<none>")
    | [], b :: _ -> Some ("<none>", b)
    | [], [] -> None
  in
  if List.length live < 50
  then
    fail
      "%s: only %d fills, too few to compare"
      name
      (List.length live);
  (* with a warmup the strategy's indicators are ready at once *)
  if
    warm > 0
    && not
         (List.exists
            (fun d ->
               Scanf.sscanf d "%Ld" (fun ts ->
                 Int64.sub ts (List.hd trading).timestamp <= 9000L))
            live)
  then
    fail
      "%s: no fills in the first bars; the warmup was not used"
      name;
  match first (live, shadow) with
  | None ->
    Printf.printf "%s: %d fills agree\n" name (List.length live)
  | Some (l, s) ->
    fail "%s: first difference\n  live:   %s\n  shadow: %s" name l s
;;

let () =
  test_blocked_in_own_direction ();
  test_stop_and_reverse ();
  test_partial ();
  test_exits_only ();
  test_roll ();
  test_rules ();
  test_golden ();
  parity ~warm:300 "breakout with warmup" breakout 4;
  parity "breakout" breakout 1;
  parity "breakout" breakout 2;
  parity "fader" fader 3;
  if !failures > 0 then exit 1
;;
