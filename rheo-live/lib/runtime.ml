(* The strategy process's state and its one transition: [step t input] gives
   the next state and the outputs to reply with (protocol/strategy.md). It
   steps the strategy, keeps the working orders and decides triggers, keeps
   the ledger, and back-adjusts at a rollover, with the backtest's code.
   Everything else about a live run is Python's.

   The state is a value except for the strategy's compiled graph (in the
   stepper), which bars and rollovers advance: step each state once. *)
open RheoTrading
open Protocol

type running =
  { stepper : Stepper.t
  ; lot_size : float
  ; ledger : Ledger.t
  ; orders : Orders.t
  ; fills : Order.fill list (** since the last bar, newest first *)
  ; outstanding : string option (** the intent awaiting [Executed] *)
  ; last_bar : int64
  }

type t =
  | Waiting of Strategy.t (** for [Hello] *)
  | Running of running

let create strategy = Waiting strategy

(* rules 1 and 4, shared with the shadow stream *)
let check_hello (h : hello) =
  if h.v <> version
  then violation "version %d, this process speaks %d" h.v version
;;

let check_bar ~last (bar : Bar.t) =
  if Int64.compare bar.timestamp last <= 0
  then
    violation
      "bar %Ld is not after the previous bar %Ld"
      bar.timestamp
      last
;;

let is_exit (r : Order.request) =
  match r.action with
  | Exit_long | Exit_short -> true
  | Enter_long _ | Enter_short _ -> false
;;

let apply_fill r (fill : Order.fill) =
  let ledger = Ledger.apply_fill r.ledger ~lot_size:r.lot_size fill in
  { r with
    ledger
  ; orders = Orders.resize r.orders ~ledger
  ; fills = fill :: r.fills
  }
;;

let on_bar r (bar : Bar.t) =
  check_bar ~last:r.last_bar bar;
  let orders, record =
    Stepper.step
      r.stepper
      r.ledger
      r.orders
      ~fills:(List.rev r.fills)
      bar
  in
  ( { r with orders; fills = []; last_bar = bar.timestamp }
  , [ Stepped record ] )
;;

let on_tick r { price; exits_only } =
  let only = if exits_only then is_exit else fun _ -> true in
  match
    Orders.next_trigger
      r.orders
      ~ledger:r.ledger
      ~only
      (Bar.point ~timestamp:r.last_bar price)
  with
  | None -> r, []
  | Some tr ->
    let id = tr.request.id in
    ( { r with
        orders = Orders.cancel r.orders id
      ; outstanding = Some id
      }
    , [ Intent
          { id
          ; side = tr.side
          ; lots = tr.lots
          ; trigger_price = Orders.trigger_price tr
          }
      ] )
;;

(* The gap moves the history (at the next bar) and the working orders; then
   the squareoff and re-entry go into the ledger. A re-entry keeps showing
   the entry the strategy saw, moved by the gap. *)
let on_roll r ({ exit_price; entry_price; fills } : roll) =
  let gap = entry_price -. exit_price in
  let shown = Ledger.entry_price r.ledger in
  Stepper.note_roll r.stepper gap;
  let r =
    List.fold_left
      apply_fill
      { r with orders = Orders.shift r.orders gap }
      fills
  in
  let reentered (f : Order.fill) =
    Float.of_int (Order.sign_of_side f.side) = Ledger.net_dir r.ledger
  in
  match shown, List.rev fills with
  | Some shown, last :: _ when reentered last ->
    { r with ledger = Ledger.carry_entry r.ledger ~shown ~gap }, []
  | _ -> r, []
;;

let on_input r input =
  match r.outstanding, input with
  | Some id, Executed e when String.equal e.id id ->
    ( { (List.fold_left apply_fill r e.fills) with outstanding = None }
    , [] )
  | Some id, _ ->
    violation "intent %S is outstanding: expected Executed" id
  | None, Executed e -> violation "Executed %S answers no intent" e.id
  | None, Hello _ -> violation "Hello twice"
  | None, Bar bar -> on_bar r bar
  | None, Tick tick -> on_tick r tick
  | None, Roll roll -> on_roll r roll
;;

let step t input =
  match t, input with
  | Waiting strategy, Hello h ->
    check_hello h;
    ( Running
        { stepper = Stepper.create ~lot_size:h.lot_size strategy
        ; lot_size = h.lot_size
        ; ledger = Ledger.create ~initial_balance:h.capital
        ; orders = Orders.empty
        ; fills = []
        ; outstanding = None
        ; last_bar = Int64.min_int
        }
    , [] )
  | Waiting _, _ -> violation "the first input must be Hello"
  | Running r, input ->
    let r, outputs = on_input r input in
    Running r, outputs
;;

(** The shadow backtest over a stream: the run's bars and rollovers through
    the strategy's backtest, with no costs, back-adjusted. *)
module Shadow = struct
  module P = Protocol.Shadow

  type t =
    | Waiting of Strategy.t
    | Running of
        { backtest : Backtest.t
        ; last_bar : int64
        }

  let create strategy = Waiting strategy
  let legs price : Bar.legs = { call = 0.; put = 0.; strike = price }

  let step t (input : P.input) =
    match t, input with
    | Waiting strategy, Hello h ->
      check_hello h;
      ( Running
          { backtest =
              Backtest.create
                { lot_size = h.lot_size
                ; initial_balance = h.capital
                ; costs = Costs.none
                ; back_adjust = true
                }
                strategy
          ; last_bar = Int64.min_int
          }
      , [] )
    | Waiting _, _ -> violation "the first input must be Hello"
    | Running _, Hello _ -> violation "Hello twice"
    | Running { backtest; last_bar }, (Warmup bar | Bar bar) ->
      check_bar ~last:last_bar bar;
      let outputs =
        match input with
        | Warmup _ ->
          Backtest.warmup backtest bar;
          []
        | _ -> [ P.Record (Backtest.bar backtest bar) ]
      in
      Running { backtest; last_bar = bar.timestamp }, outputs
    | Running { backtest; _ }, Roll { exit_price; entry_price } ->
      Backtest.roll
        backtest
        { timestamp = 0L
        ; exit = legs exit_price
        ; entry = legs entry_price
        };
      t, []
  ;;
end
