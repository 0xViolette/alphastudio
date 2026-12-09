(* Stepper on its own: order diffing and roll gap reporting. *)
open RheoTrading

let failures = ref 0

let check label ok =
  if not ok
  then (
    incr failures;
    Printf.eprintf "%s\n" label)
;;

let strategy (module S : Strategy.S) =
  let open S in
  let open S.Ops in
  enter_long "LE" !1. Market Position.is_flat
;;

let bar ts price : Bar.t =
  { timestamp = Int64.of_int ts
  ; open_ = price
  ; high = price
  ; low = price
  ; close = price
  }
;;

let ids orders = List.map (fun (r : Order.request) -> r.id) orders

let () =
  let ledger = Ledger.create ~initial_balance:1000. in
  let stepper = Stepper.create ~lot_size:1. strategy in
  let step price ts =
    snd
      (Stepper.step
         stepper
         ledger
         Orders.empty
         ~fills:[]
         (bar ts price))
  in
  let first = step 100. 1 in
  check "first bar: order is working" (ids first.orders = [ "LE" ]);
  check "first bar: order is new" (ids first.new_orders = [ "LE" ]);
  check "first bar: no roll" (first.roll_gap = None);
  let second = step 101. 2 in
  check
    "second bar: order still working"
    (ids second.orders = [ "LE" ]);
  check "second bar: order no longer new" (second.new_orders = []);
  Stepper.note_roll stepper 4.;
  Stepper.note_roll stepper 6.;
  let third = step 102. 3 in
  check "rolls since last close add up" (third.roll_gap = Some 10.);
  let fourth = step 103. 4 in
  check "roll gap resets after a close" (fourth.roll_gap = None);
  if !failures = 0
  then print_endline "All stepper checks passed."
  else exit 1
;;
