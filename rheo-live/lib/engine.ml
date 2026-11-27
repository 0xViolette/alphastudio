(* The live engine: a state machine driven by timestamped inputs. It does no
   I/O and never reads a clock, so a run is a deterministic function of its
   inputs.

   Every quote on the current ATM pair, and every ATM switch, gives a
   synthetic tick. A tick extends the signal bar and is checked against the
   working orders with the backtest's trigger rules. A trigger becomes up to
   two execution steps: closing the held pair, then opening the ATM pair. A
   bar closes once the clock passes its end plus a grace period and no
   execution is in flight; the strategy is then stepped and its orders
   become the working set. Ticks stamped at or after the open bar's end wait
   for that close.

   Stepped bars, fills, rolls, halts and resets are emitted as log entries;
   [restore] replays them through the same transitions to rebuild the
   strategy graph and the ledger after a restart.

   Entries need fresh quotes and no halt. A halted engine still takes a
   risk-reducing exit while quotes are fresh and positions reconcile. *)

open RheoTrading
open Port

type roll = { at : float; expiry : string } (* move to [expiry] at [at] *)

type config = {
  expiry : string; (* front monthly at startup *)
  strike_step : float;
  initial_balance : float;
  bar_seconds : float;
  grace : float;
  stale_after : float; (* seconds before a leg's quote is stale *)
  rolls : roll list; (* in time order *)
  execution : Execution.config;
}

type tick = { time : float; price : float; strike : float }

let reentry_id = "ROLLOVER_REENTRY"
let squareoff_id = "ROLLOVER_SQUAREOFF"

type t = {
  config : config;
  broker : Broker.t;
  quotes : Quotes.t;
  stepper : Stepper.t;
  mutable expiry : string;
  mutable rolls : roll list;
  mutable rolling : (float * float) option; (* entry shown before the roll, gap *)
  mutable bar : Bar.t option;
  mutable ends : float; (* the end of the open bar, or of the last closed one *)
  mutable held_back : tick list; (* newest first *)
  mutable last : tick option;
  mutable pending : Execution.step list;
  mutable exec : Execution.t option;
  mutable held : pair option;
  mutable halted : string option;
  mutable stale_since : float option; (* when quotes last went stale *)
  mutable pause_alerted : bool;
  mutable reconciled : bool;
  mutable fills : Order.fill list; (* this bar's, newest first *)
  mutable next_id : int;
  mutable now : float; (* the latest time any input carried *)
}

let create config strategy =
  {
    config;
    broker =
      Broker.create ~lot_size:config.execution.lot_size ~initial_balance:config.initial_balance ();
    quotes = Quotes.create ~expiry:config.expiry ~strike_step:config.strike_step;
    stepper = Stepper.create ~lot_size:config.execution.lot_size strategy;
    expiry = config.expiry;
    rolls = config.rolls;
    rolling = None;
    bar = None;
    ends = Float.neg_infinity;
    held_back = [];
    last = None;
    pending = [];
    exec = None;
    held = None;
    halted = None;
    stale_since = None;
    pause_alerted = false;
    reconciled = true;
    fills = [];
    next_id = 0;
    now = Float.neg_infinity;
  }

let broker t = t.broker
let held t = t.held
let halted t = t.halted
let expiry t = t.expiry

let fresh_id t () =
  t.next_id <- t.next_id + 1;
  Printf.sprintf "e%d" t.next_id

let shift_bar gap (b : Bar.t) =
  { b with open_ = b.open_ +. gap; high = b.high +. gap; low = b.low +. gap; close = b.close +. gap }

(* State transitions shared by the live path and [restore]. *)

let step_bar t (bar : Bar.t) =
  let report = Stepper.close_bar t.stepper t.broker ~fills:(List.rev t.fills) bar in
  t.fills <- [];
  t.ends <- Int64.to_float bar.timestamp;
  report

let record_fill t ~pair ~opens (fill : Order.fill) =
  Broker.cancel t.broker fill.id;
  Broker.apply_fill t.broker fill;
  t.fills <- fill :: t.fills;
  t.held <-
    (if Broker.net_lots t.broker = 0. then None else if opens then Some pair else t.held);
  match t.rolling with
  | Some (shown, gap) when String.equal fill.id reentry_id ->
      Broker.carry_entry t.broker ~shown ~gap;
      t.rolling <- None
  | _ -> ()

let begin_roll t ~gap ~expiry =
  t.rolling <- Option.map (fun shown -> (shown, gap)) (Broker.entry_price t.broker);
  Broker.shift_orders t.broker gap;
  t.bar <- Option.map (shift_bar gap) t.bar;
  t.held_back <- List.map (fun k -> { k with price = k.price +. gap }) t.held_back;
  t.last <- Option.map (fun k -> { k with price = k.price +. gap }) t.last;
  Stepper.note_roll t.stepper gap;
  t.expiry <- expiry;
  t.rolls <- List.filter (fun (r : roll) -> r.expiry <> expiry) t.rolls

let apply t = function
  | Bar_stepped bar -> ignore (step_bar t bar)
  | Filled { fill; pair; opens } -> record_fill t ~pair ~opens fill
  | Rolled { gap; expiry } -> begin_roll t ~gap ~expiry
  | Halted reason -> t.halted <- Some reason
  | Reset -> t.halted <- None

(* rebuild an engine from its event log *)
let restore config strategy entries =
  let t = create config strategy in
  List.iter (apply t) entries;
  t

(* the live path: apply and log *)
let log t entry =
  apply t entry;
  Log entry

let halt t reason =
  t.pending <- [];
  t.exec <- None;
  [ log t (Halted reason); Alert ("halted: " ^ reason) ]

let reset t = log t Reset

(* Step the strategy through historical bars before trading starts, only so
   its indicators have values; nothing executes. *)
let warmup t bars = List.map (fun bar -> log t (Bar_stepped bar)) bars

(* Freshness covers the ATM pair the series follows and the held pair. *)
let is_fresh t =
  let pair_fresh expiry strike =
    List.for_all
      (fun right ->
        match Quotes.touch t.quotes { expiry; strike; right } with
        | Some q -> t.now -. q.time <= t.config.stale_after
        | None -> false)
      [ Call; Put ]
  in
  (match Quotes.atm_strike t.quotes with
  | Some strike -> pair_fresh t.expiry strike
  | None -> false)
  && match t.held with Some p -> pair_fresh p.expiry p.strike | None -> true

let is_exit (r : Order.request) = match r.action with Exit_long | Exit_short -> true | _ -> false

(* run the execution's outcome, starting the next step or trigger when done *)
let rec settle t (commands, status) =
  let step = Option.map (fun (e : Execution.t) -> e.step) t.exec in
  let record fill =
    let s = Option.get step in
    log t (Filled { fill; pair = s.pair; opens = s.opens })
  in
  match (status : Execution.status) with
  | Running -> commands
  | Done fill ->
      let entry = record fill in
      t.exec <- None;
      commands @ (entry :: Request_positions :: next_step t)
  | Failed (reason, partial) ->
      let entries = Option.to_list (Option.map record partial) in
      commands @ entries
      @ halt t (Printf.sprintf "%s on %s" reason (Option.get step).order_id)

and next_step t =
  match t.pending with
  | [] -> try_trigger t
  | step :: rest ->
      t.pending <- rest;
      let exec, commands, status =
        Execution.start t.config.execution t.quotes ~fresh_id:(fresh_id t) ~now:t.now step
      in
      t.exec <- Some exec;
      settle t (commands, status)

(* a trigger at the last tick, if nothing is executing and trading is allowed *)
and try_trigger t =
  let only =
    if not (is_fresh t) then None
    else if t.halted = None then Some (fun _ -> true)
    else if t.reconciled then Some is_exit
    else None
  in
  match (t.last, t.exec, t.pending, only) with
  | Some tick, None, [], Some only -> (
      match Broker.next_trigger t.broker ~only (Bars.tick ~ends:t.ends tick.price) with
      | None -> []
      | Some tr -> (
          Broker.take t.broker tr;
          let trigger_price =
            match tr.request.kind with Market -> tr.price | Limit p | Stop p -> p
          in
          let step pair lots opens =
            { Execution.order_id = tr.request.id; trigger_price; pair; side = tr.side; lots; opens }
          in
          let net = Broker.signed_net_lots t.broker in
          let dir = Float.of_int (Order.sign_of_side tr.side) in
          let closing = if net *. dir < 0. then Float.min (Float.abs net) tr.lots else 0. in
          let opening = tr.lots -. closing in
          match t.held with
          | None when closing > 0. -> halt t "position without a held pair"
          | held ->
              let close = match held with Some p when closing > 0. -> [ step p closing false ] | _ -> [] in
              let atm = { expiry = t.expiry; strike = tick.strike } in
              t.pending <- close @ if opening > 0. then [ step atm opening true ] else [];
              next_step t))
  | _ -> []

let rec on_tick t tick =
  if t.bar <> None && tick.time >= t.ends then (
    t.held_back <- tick :: t.held_back;
    [])
  else if t.bar = None && tick.time < t.ends then [] (* too late for a closed bar *)
  else (
    if t.bar = None then t.ends <- Bars.boundary ~seconds:t.config.bar_seconds tick.time;
    t.bar <- Some (Bars.add t.bar ~ends:t.ends tick.price);
    t.last <- Some tick;
    try_trigger t)

(* Roll to the next expiry: the strategy sees the gap between the two months'
   ATM synthetics as a continuation; an open position is closed in its pair
   and reopened in the next month's ATM pair. *)
let start_roll t (r : roll) =
  let synthetic expiry =
    Option.bind (Quotes.atm_strike t.quotes) (fun strike ->
        Option.map (fun p -> (strike, p)) (Quotes.synthetic t.quotes ~expiry ~strike))
  in
  match (synthetic t.expiry, synthetic r.expiry, t.halted) with
  | _, _, Some _ ->
      t.rolls <- List.tl t.rolls;
      [ Alert (Printf.sprintf "roll to %s skipped: halted" r.expiry) ]
  | Some (_, exit_price), Some (strike, entry_price), None ->
      let lots = Broker.net_lots t.broker in
      let held_side = if Broker.net_dir t.broker > 0. then Order.Buy else Sell in
      let held = t.held in
      let entry = log t (Rolled { gap = entry_price -. exit_price; expiry = r.expiry }) in
      (match held with
      | Some pair when lots > 0. ->
          let step order_id trigger_price pair side opens =
            { Execution.order_id; trigger_price; pair; side; lots; opens }
          in
          t.pending <-
            [
              step squareoff_id exit_price pair (opposite held_side) false;
              step reentry_id entry_price { expiry = r.expiry; strike } held_side true;
            ]
      | _ -> ());
      entry :: next_step t
  | _ ->
      t.rolls <- List.tl t.rolls;
      halt t (Printf.sprintf "roll to %s: no quotes for both months" r.expiry)

let rec on_clock t =
  let now = t.now in
  let commands = match t.exec with Some e -> settle t (Execution.on_clock e now) | None -> [] in
  (* trading stops as soon as quotes are stale; the operator hears of it
     only once they have stayed stale for [stale_after] *)
  let commands =
    match (is_fresh t, t.stale_since) with
    | true, None -> commands
    | true, Some _ ->
        t.stale_since <- None;
        if t.pause_alerted then (
          t.pause_alerted <- false;
          commands @ [ Alert "resumed: quotes fresh" ])
        else commands
    | false, None ->
        t.stale_since <- Some now;
        commands
    | false, Some since ->
        if (not t.pause_alerted) && now -. since >= t.config.stale_after then (
          t.pause_alerted <- true;
          commands @ [ Alert "paused: stale quotes" ])
        else commands
  in
  let idle = t.exec = None && t.pending = [] in
  match t.rolls with
  | r :: _ when idle && now >= r.at ->
      let rolled = start_roll t r in
      commands @ rolled @ on_clock t
  | _ ->
      if t.bar <> None && now >= t.ends +. t.config.grace && idle then (
        let report = step_bar t (Option.get t.bar) in
        let entry = Log (Bar_stepped (Option.get t.bar)) in
        t.bar <- None;
        let waiting = List.rev t.held_back in
        t.held_back <- [];
        let replayed = List.concat_map (on_tick t) waiting in
        (* a burst of input can leave more than one bar due *)
        let more = on_clock t in
        commands @ (entry :: Bar_closed report :: replayed) @ more)
      else commands

(* the venue's positions must equal the held pair's legs *)
let reconcile t legs =
  if t.exec <> None || t.pending <> [] then []
  else
    let expected =
      match t.held with
      | None -> []
      | Some p ->
          let qty =
            Float.to_int
              (Float.round (Broker.signed_net_lots t.broker *. t.config.execution.lot_size))
          in
          [ ({ expiry = p.expiry; strike = p.strike; right = Call }, qty);
            ({ expiry = p.expiry; strike = p.strike; right = Put }, -qty) ]
    in
    let held = List.sort compare (List.filter (fun (_, q) -> q <> 0) legs) in
    if held = List.sort compare expected then (
      t.reconciled <- true;
      [])
    else (
      t.reconciled <- false;
      if t.halted = None then halt t "reconciliation mismatch" else [])

(* the synthetic tick at [strike], if both legs are quoted *)
let synthetic_tick t time strike =
  match Quotes.synthetic t.quotes ~expiry:t.expiry ~strike with
  | Some price -> on_tick t { time; price; strike }
  | None -> []

let handle t input =
  (match input with
  | Quote { time; _ } | Index { time; _ } | Clock time -> t.now <- Float.max t.now time
  | Order_update _ | Margin _ | Positions _ -> ());
  match input with
  | Quote { time; instrument; bid; ask } -> (
      Quotes.update t.quotes time instrument ~bid ~ask;
      match Quotes.atm_strike t.quotes with
      | Some strike when instrument.expiry = t.expiry && instrument.strike = strike ->
          synthetic_tick t time strike
      | _ -> [])
  | Index { time; price } -> (
      let before = Quotes.atm_strike t.quotes in
      Quotes.set_index t.quotes price;
      match Quotes.atm_strike t.quotes with
      | Some strike when Some strike <> before -> synthetic_tick t time strike
      | _ -> [])
  | Order_update { id; fills; closed } -> (
      match t.exec with
      | Some e -> settle t (Execution.on_update e t.quotes ~now:t.now ~id ~fills ~closed)
      | None -> [])
  | Margin { id; ok } -> (
      match t.exec with
      | Some e -> settle t (Execution.on_margin e t.quotes ~now:t.now ~id ~ok)
      | None -> [])
  | Positions legs -> reconcile t legs
  | Clock _ -> on_clock t
