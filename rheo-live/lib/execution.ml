(* Executing one step of a triggered order: buying or selling [lots] of one
   synthetic pair at the venue. A step opening a position is margin-checked
   first. Both legs go out as one multi-leg LIMIT order at the touch plus a
   few ticks; an unfilled order is cancelled after a timeout and repriced. If
   the legs end up filled unequally, single-leg orders bring the lagging leg
   level before the rest is repriced as a pair. Running out of reprices or
   completions fails the step. *)

open RheoTrading
open Port

type config = {
  lot_size : float; (* units per lot *)
  tick : float;
  limit_ticks : float; (* how far past the touch to place the limit *)
  timeout : float; (* seconds before an unfilled order is cancelled *)
  max_reprices : int;
  max_completions : int;
  costs : Costs.params; (* for the option fee schedule *)
}

type step = {
  order_id : string; (* the strategy order being executed *)
  trigger_price : float;
  pair : pair;
  side : Order.side; (* of the synthetic: buy = buy the call, sell the put *)
  lots : float;
  opens : bool;
}

type leg_state = {
  instrument : instrument;
  leg_side : Order.side;
  target : int;
  mutable filled : int;
  mutable value : float; (* sum of price x qty over fills *)
  mutable fees : float;
}

type working = {
  id : string;
  placed_at : float;
  mutable cancelling : bool;
  mutable reported : leg_fill list; (* the venue's cumulative fills so far *)
}

type phase = Awaiting_margin of string * float | Working of working | Between_orders

type t = {
  config : config;
  step : step;
  call : leg_state;
  put : leg_state;
  fresh_id : unit -> string;
  mutable phase : phase;
  mutable pair_orders : int;
  mutable completions : int;
}

type status = Running | Done of Order.fill | Failed of string * Order.fill option

let missing l = l.target - l.filled

let avg l = if l.filled = 0 then nan else l.value /. Float.of_int l.filled

(* the fill for the quantity both legs share *)
let matched_fill t =
  let qty = min t.call.filled t.put.filled in
  if qty = 0 then None
  else
    Some
      {
        Order.id = t.step.order_id;
        side = t.step.side;
        price = t.step.pair.strike +. avg t.call -. avg t.put;
        trigger_price = t.step.trigger_price;
        lots = Float.of_int qty /. t.config.lot_size;
        fees = t.call.fees +. t.put.fees;
      }

let limit_price t quotes l =
  let n = t.config.limit_ticks *. t.config.tick in
  Option.map
    (fun touch ->
      match l.leg_side with
      | Order.Buy -> touch +. n
      | Sell -> Float.max t.config.tick (touch -. n))
    (Quotes.executable quotes l.instrument l.leg_side)

let place t quotes now legs =
  let priced =
    List.map (fun (l, qty) -> (l, qty, limit_price t quotes l)) legs
  in
  match List.find_opt (fun (_, _, price) -> price = None) priced with
  | Some (l, _, _) ->
      let i = l.instrument in
      ( [],
        Failed
          ( Printf.sprintf "no touch for %s %g %s" i.expiry i.strike
              (match i.right with Call -> "CE" | Put -> "PE"),
            matched_fill t ) )
  | None ->
      let id = t.fresh_id () in
      t.phase <- Working { id; placed_at = now; cancelling = false; reported = [] };
      let legs =
        List.map
          (fun (l, qty, price) ->
            { instrument = l.instrument; side = l.leg_side; qty; limit = Option.get price })
          priced
      in
      ([ Place { id; legs } ], Running)

(* the next order the step needs, or its end *)
let advance t quotes now =
  let mc = missing t.call and mp = missing t.put in
  if mc = 0 && mp = 0 then ([], Done (Option.get (matched_fill t)))
  else if mc = mp then (
    t.pair_orders <- t.pair_orders + 1;
    if t.pair_orders > 1 + t.config.max_reprices then
      ([], Failed ("reprices exhausted", matched_fill t))
    else place t quotes now [ (t.call, mc); (t.put, mp) ])
  else (
    t.completions <- t.completions + 1;
    if t.completions > t.config.max_completions then
      ([], Failed ("leg completion exhausted", matched_fill t))
    else
      let lagging = if mc > mp then t.call else t.put in
      place t quotes now [ (lagging, abs (mc - mp)) ])

let start config quotes ~fresh_id ~now step =
  let leg right leg_side =
    {
      instrument = { expiry = step.pair.expiry; strike = step.pair.strike; right };
      leg_side;
      target = Float.to_int (Float.round (step.lots *. config.lot_size));
      filled = 0;
      value = 0.;
      fees = 0.;
    }
  in
  let t =
    {
      config;
      step;
      call = leg Call step.side;
      put = leg Put (opposite step.side);
      fresh_id;
      phase = Between_orders;
      pair_orders = 0;
      completions = 0;
    }
  in
  if step.opens then (
    let id = fresh_id () in
    t.phase <- Awaiting_margin (id, now);
    let leg l = { instrument = l.instrument; side = l.leg_side; qty = l.target; limit = 0. } in
    (t, [ Check_margin { id; legs = [ leg t.call; leg t.put ] } ], Running))
  else
    let commands, status = advance t quotes now in
    (t, commands, status)

let on_margin t quotes ~now ~id ~ok =
  match t.phase with
  | Awaiting_margin (m, _) when String.equal m id ->
      t.phase <- Between_orders;
      if ok then advance t quotes now else ([], Failed ("margin check failed", None))
  | _ -> ([], Running)

let leg_of t instrument = if instrument = t.call.instrument then Some t.call
  else if instrument = t.put.instrument then Some t.put else None

let on_update t quotes ~now ~id ~fills ~closed =
  match t.phase with
  | Working w when String.equal w.id id ->
      List.iter
        (fun (f : leg_fill) ->
          match leg_of t f.instrument with
          | None -> ()
          | Some l ->
              let before =
                List.find_opt (fun (r : leg_fill) -> r.instrument = f.instrument) w.reported
              in
              let q0, v0 =
                match before with
                | Some r -> (r.filled, Float.of_int r.filled *. r.avg_price)
                | None -> (0, 0.)
              in
              l.filled <- l.filled + f.filled - q0;
              l.value <- l.value +. (Float.of_int f.filled *. f.avg_price) -. v0;
              w.reported <-
                f :: List.filter (fun (r : leg_fill) -> r.instrument <> f.instrument) w.reported)
        fills;
      if not closed then ([], Running)
      else (
        (* fees are charged per executed order and leg *)
        List.iter
          (fun (r : leg_fill) ->
            match leg_of t r.instrument with
            | Some l when r.filled > 0 ->
                l.fees <-
                  l.fees
                  +. Costs.option_leg_fee t.config.costs ~side:l.leg_side ~price:r.avg_price
                       ~lots:(Float.of_int r.filled /. t.config.lot_size)
                       ~lot_size:t.config.lot_size
            | _ -> ())
          w.reported;
        t.phase <- Between_orders;
        advance t quotes now)
  | _ -> ([], Running)

let on_clock t now =
  match t.phase with
  | Awaiting_margin (_, asked_at) when now -. asked_at >= t.config.timeout ->
      ([], Failed ("margin check timed out", None))
  | Working w when (not w.cancelling) && now -. w.placed_at >= t.config.timeout ->
      w.cancelling <- true;
      ([ Cancel w.id ], Running)
  | _ -> ([], Running)
