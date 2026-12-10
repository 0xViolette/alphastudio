(* Synthetic rolls: the broker squares off and re-enters at the legs' prices,
   working orders and the strategy's entry price move by the roll gap, and
   with back-adjustment the strategy's history is rebuilt in the new terms. *)
open RheoTrading

let failures = ref 0

let check label got want =
  if Float.abs (got -. want) > 1e-9
  then (
    incr failures;
    Printf.eprintf "%s: got %.10g, want %.10g\n" label got want)
;;

let check_list label got want =
  if got <> want
  then (
    incr failures;
    Printf.eprintf
      "%s: got [%s], want [%s]\n"
      label
      (String.concat "; " got)
      (String.concat "; " want))
;;

let config back_adjust : Backtest.config =
  { lot_size = 1.
  ; initial_balance = 1000.
  ; costs = Costs.none
  ; back_adjust
  }
;;

(* enter long once, never exit; observe what the strategy sees *)
let strategy (module S : Strategy.S) =
  let open S in
  let open S.Ops in
  enter_long "LE" !1. Market Position.is_flat;
  observe Position.entry_price "entry";
  observe (Ta.bars_since Position.entered_trade) "since_entry";
  observe (pre close) "prev_close"
;;

let legs price : Bar.legs = { call = price; put = 0.; strike = 0. }

let bar ts price : Bar.t =
  { timestamp = Int64.of_int ts
  ; open_ = price
  ; high = price
  ; low = price
  ; close = price
  }
;;

let segment ts price = Event.segment ~legs:(legs price) (bar ts price)

let events =
  List.to_seq
    [ segment 1 100.
    ; Close 1L
    ; segment 2 101.
    ; Close 2L
    ; (* LE fills at 101 on this bar *)
      segment 3 102.
    ; Roll { timestamp = 3L; exit = legs 102.; entry = legs 112. }
    ; segment 3 113.
    ; Close 3L
    ; segment 4 114.
    ; Close 4L
    ]
;;

let run back_adjust =
  let reports = ref [] in
  Backtest.run
    ~config:(config back_adjust)
    strategy
    events
    ~on_bar:(fun r -> reports := r :: !reports);
  List.rev !reports
;;

let observed name (r : Bar_record.t) =
  match List.assoc name r.observations with
  | Some v -> v
  | None -> nan
;;

let () =
  let reports = run true in
  let roll_bar = List.nth reports 2
  and after = List.nth reports 3 in
  check_list
    "roll fills"
    (List.map (fun (f : Order.fill) -> f.id) roll_bar.fills)
    [ "ROLLOVER_SQUAREOFF"; "ROLLOVER_REENTRY" ];
  check "square-off price" (List.nth roll_bar.fills 0).price 102.;
  check "re-entry price" (List.nth roll_bar.fills 1).price 112.;
  check "roll gap reported" (Option.get roll_bar.roll_gap) 10.;
  check
    "roll bar opens in the new contract's terms"
    roll_bar.bar.open_
    112.;
  check "entry shifted by the gap" (observed "entry" after) 111.;
  check
    "the roll is not a new entry"
    (observed "since_entry" after)
    2.;
  check
    "history rebuilt in new terms"
    (observed "prev_close" roll_bar)
    111.;
  let unadjusted = run false in
  check
    "without back-adjust history stays raw"
    (observed "prev_close" (List.nth unadjusted 2))
    101.;
  check
    "entry shift does not depend on back-adjust"
    (observed "entry" (List.nth unadjusted 3))
    111.;
  (* a split segment: orders fill on its path, the strategy sees its signal *)
  let breakout (module S : Strategy.S) =
    let open S in
    let open S.Ops in
    enter_long "LE" !1. (Stop !105.) Position.is_flat
  in
  let ohlc ts o h l c : Bar.t =
    { timestamp = Int64.of_int ts
    ; open_ = o
    ; high = h
    ; low = l
    ; close = c
    }
  in
  let split =
    List.to_seq
      [ segment 1 100.
      ; Close 1L
      ; Event.Segment
          { path = ohlc 2 100. 106. 99. 101.
          ; signal = ohlc 2 100. 102. 100. 101.
          ; legs = None
          }
      ; Close 2L
      ]
  in
  let reports = ref [] in
  Backtest.run ~config:(config true) breakout split ~on_bar:(fun r ->
    reports := r :: !reports);
  let last = List.hd !reports in
  check_list
    "split segment fills on its path"
    (List.map (fun (f : Order.fill) -> f.id) last.fills)
    [ "LE" ];
  check "fill at the stop" (List.hd last.fills).price 105.;
  check "stepped bar is the signal" last.bar.high 102.;
  if !failures = 0
  then print_endline "All roll checks passed."
  else (
    Printf.eprintf "%d roll check(s) failed.\n" !failures;
    exit 1)
;;
