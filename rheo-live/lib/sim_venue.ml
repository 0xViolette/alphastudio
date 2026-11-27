(* A simulated execution venue. An order becomes live [latency] seconds after
   it is placed and then fills all-or-none, every leg at its touch, as soon as
   each leg's limit crosses: a buy at or above the ask, a sell at or below the
   bid. A cancel closes an unfilled order. *)

open Port

type order = { id : string; legs : leg list; live_at : float }

type t = {
  latency : float;
  margin_ok : bool;
  quotes : Quotes.t;
  mutable orders : order list;
  mutable now : float;
}

let create ?(latency = 0.) ?(margin_ok = true) () =
  {
    latency;
    margin_ok;
    quotes = Quotes.create ~expiry:"" ~strike_step:1.;
    orders = [];
    now = Float.neg_infinity;
  }

let fill_of t (l : leg) =
  match Quotes.executable t.quotes l.instrument l.side with
  | Some touch when (match l.side with Buy -> l.limit >= touch | Sell -> l.limit <= touch) ->
      Some { instrument = l.instrument; filled = l.qty; avg_price = touch }
  | _ -> None

let try_fills t =
  let filled, waiting =
    List.partition_map
      (fun o ->
        let fills = List.filter_map (fill_of t) o.legs in
        if t.now >= o.live_at && List.length fills = List.length o.legs then
          Left (Order_update { id = o.id; fills; closed = true })
        else Right o)
      t.orders
  in
  t.orders <- waiting;
  filled

(* the venue sees the same market data and clock as the engine *)
let observe t = function
  | Quote { time; instrument; bid; ask } ->
      t.now <- Float.max t.now time;
      Quotes.update t.quotes time instrument ~bid ~ask;
      try_fills t
  | Clock now ->
      t.now <- Float.max t.now now;
      try_fills t
  | Index _ | Order_update _ | Margin _ | Positions _ -> []

let command t = function
  | Place { id; legs } ->
      t.orders <- t.orders @ [ { id; legs; live_at = t.now +. t.latency } ];
      try_fills t
  | Cancel id ->
      if List.exists (fun o -> String.equal o.id id) t.orders then (
        t.orders <- List.filter (fun o -> not (String.equal o.id id)) t.orders;
        [ Order_update { id; fills = []; closed = true } ])
      else []
  | Check_margin { id; _ } -> [ Margin { id; ok = t.margin_ok } ]
  | Alert _ | Bar_closed _ | Request_positions | Log _ -> []

(* Feed [inputs] to the engine with this venue answering its commands; the
   venue's replies are delivered as soon as they occur. Returns every command
   the engine issued, in order. *)
let drive t engine inputs =
  let log = ref [] in
  let rec deliver input =
    let replies = observe t input in
    let commands = Engine.handle engine input in
    log := List.rev_append commands !log;
    List.iter (fun c -> List.iter deliver (command t c)) commands;
    List.iter deliver replies
  in
  List.iter deliver inputs;
  List.rev !log
