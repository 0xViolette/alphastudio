type config =
  { lot_size : float
  ; initial_balance : float
  ; costs : Costs.t
  ; back_adjust : bool
  }

type t =
  { config : config
  ; stepper : Stepper.t
  ; mutable ledger : Ledger.t
  ; mutable orders : Orders.t
  ; mutable fills :
      Order.fill list (* since the last close, in order *)
  }

let create config strategy =
  { config
  ; stepper =
      Stepper.create
        ~back_adjust:config.back_adjust
        ~lot_size:config.lot_size
        strategy
  ; ledger = Ledger.create ~initial_balance:config.initial_balance
  ; orders = Orders.empty
  ; fills = []
  }
;;

let close t bar =
  let orders, record =
    Stepper.step t.stepper t.ledger t.orders ~fills:t.fills bar
  in
  t.orders <- orders;
  t.fills <- [];
  record
;;

let warmup t bar = ignore (close t bar)

let take t (r : Bar_execution.t) =
  t.ledger <- r.ledger;
  t.orders <- r.orders;
  t.fills <- t.fills @ r.fills
;;

let execute t ?legs path =
  take
    t
    (Bar_execution.execute
       t.config.costs
       ~lot_size:t.config.lot_size
       t.ledger
       t.orders
       ?legs
       path)
;;

let roll t r =
  take
    t
    (Bar_execution.roll
       t.config.costs
       ~lot_size:t.config.lot_size
       t.ledger
       t.orders
       r);
  Stepper.note_roll t.stepper (Event.roll_gap r)
;;

let bar t b =
  execute t b;
  close t b
;;

(* a bar built from segments: the first open, the extremes, the last close *)
let extend (bar : Bar.t option) (seg : Bar.t) =
  match bar with
  | None -> seg
  | Some b ->
    { b with
      timestamp = seg.timestamp
    ; high = Float.max b.high seg.high
    ; low = Float.min b.low seg.low
    ; close = seg.close
    }
;;

let run ~config ?(on_bar = ignore) ?(warmup = []) strategy events =
  let t = create config strategy in
  List.iter (fun b -> ignore (close t b)) warmup;
  let signal = ref None in
  Seq.iter
    (function
      | Event.Segment { path; signal = s; legs } ->
        execute t ?legs path;
        signal := Some (extend !signal s)
      | Roll r ->
        roll t r;
        signal := Option.map (Bar.shift (Event.roll_gap r)) !signal
      | Close timestamp ->
        Option.iter
          (fun (b : Bar.t) ->
             on_bar (close t { b with timestamp });
             signal := None)
          !signal)
    events
;;

let run_bars ~config ?on_bar ?warmup strategy bars =
  run
    ~config
    ?on_bar
    ?warmup
    strategy
    (Seq.flat_map Event.of_bar bars)
;;
