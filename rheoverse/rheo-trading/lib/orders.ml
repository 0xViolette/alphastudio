open Order

type working =
  { request : Order.request
  ; seq : int (* placement order, the last tie-break *)
  ; side : side
  ; lots : float
  }

type t =
  { working : working list
  ; next_seq : int
  }

let empty = { working = []; next_seq = 0 }

let side_of = function
  | Enter_long _ | Exit_short -> Buy
  | Enter_short _ | Exit_long -> Sell
;;

let is_exit = function
  | Exit_long | Exit_short -> true
  | Enter_long _ | Enter_short _ -> false
;;

let lots_for action ~net =
  match action with
  | Enter_long target -> if net > 0. then target else target -. net
  | Enter_short target -> if net < 0. then target else target +. net
  | Exit_long -> if net > 0. then net else 0.
  | Exit_short -> if net < 0. then -.net else 0.
;;

let cancel t id =
  { t with
    working =
      List.filter
        (fun o -> not (String.equal o.request.id id))
        t.working
  }
;;

(* only [replace] places, into an empty set of unique ids *)
let place t request lots =
  { working =
      t.working
      @ [ { request
          ; seq = t.next_seq
          ; side = side_of request.action
          ; lots
          }
        ]
  ; next_seq = t.next_seq + 1
  }
;;

let invalid request message =
  invalid_arg
    (Printf.sprintf "Orders.replace: order %S %s" request.id message)
;;

let validate requests =
  let ids = Hashtbl.create (List.length requests) in
  List.iter
    (fun request ->
       if Hashtbl.mem ids request.id
       then invalid request "has a duplicate id";
       Hashtbl.add ids request.id ();
       (match request.action with
        | Enter_long target | Enter_short target ->
          if (not (Float.is_finite target)) || target < 0.
          then
            invalid
              request
              (Printf.sprintf "has an invalid target %.10g" target)
        | Exit_long | Exit_short -> ());
       match request.kind with
       | Market -> ()
       | Limit price | Stop price ->
         if (not (Float.is_finite price)) || price <= 0.
         then
           invalid
             request
             (Printf.sprintf "has an invalid price %.10g" price))
    requests
;;

let replace t ~ledger requests =
  validate requests;
  let net = Ledger.signed_net_lots ledger in
  let active =
    List.filter_map
      (fun request ->
         let lots = lots_for request.action ~net in
         if not (Float.is_finite lots)
         then invalid request "has a non-finite computed quantity";
         if lots > 0. || is_exit request.action
         then Some (request, lots)
         else None)
      requests
  in
  ( List.fold_left
      (fun t (request, lots) -> place t request lots)
      { t with working = [] }
      active
  , List.map fst active )
;;

let resize t ~ledger =
  let net = Ledger.signed_net_lots ledger in
  let resized o =
    let lots = lots_for o.request.action ~net in
    if is_exit o.request.action || lots > 0.
    then Some { o with lots }
    else None
  in
  { t with working = List.filter_map resized t.working }
;;

let shift_kind gap = function
  | Market -> Market
  | Limit p -> Limit (p +. gap)
  | Stop p -> Stop (p +. gap)
;;

let shift t gap =
  { t with
    working =
      List.map
        (fun o ->
           { o with
             request =
               { o.request with kind = shift_kind gap o.request.kind }
           })
        t.working
  }
;;

type trigger =
  { request : Order.request
  ; side : side
  ; lots : float
  ; price : float
  ; path_dist : float
  }

let trigger_price tr =
  match tr.request.kind with
  | Market -> tr.price
  | Limit p | Stop p -> p
;;

(* A candidate execution on a bar. The assumed path is open, nearer
   extreme, other extreme, close; [path_dist] is how far along it the fill
   happens (a price distance, not a time). When the open gaps through
   several levels they all fill at the open, sequenced by [open_priority]:
   the level met first on the way in fills first, market orders after. *)
type execution =
  { price : float
  ; path_dist : float
  ; open_priority : float
  }

let execution_on (b : Bar.t) (o : working) =
  let up_first = b.high -. b.open_ <= b.open_ -. b.low in
  let dist p =
    if up_first
    then
      if p >= b.open_
      then p -. b.open_
      else b.high -. b.open_ +. (b.high -. p)
    else if p <= b.open_
    then b.open_ -. p
    else b.open_ -. b.low +. (p -. b.low)
  in
  let at_open open_priority =
    Some { price = b.open_; path_dist = 0.; open_priority }
  in
  let reached p =
    if b.low <= p && p <= b.high
    then Some { price = p; path_dist = dist p; open_priority = 0. }
    else None
  in
  match o.request.kind, o.side with
  | Market, _ -> at_open Float.infinity
  | Limit p, Buy | Stop p, Sell ->
    if b.open_ <= p then at_open (-.p) else reached p
  | Limit p, Sell | Stop p, Buy ->
    if b.open_ >= p then at_open p else reached p
;;

let next_trigger t ~ledger ?(from = 0.) ?(only = fun _ -> true) bar =
  let dir = Ledger.net_dir ledger in
  let blocked (o : working) =
    o.lots <= 0.
    || (not (only o.request))
    ||
    match o.side with
    | Buy -> dir > 0.
    | Sell -> dir < 0.
  in
  let candidates =
    List.filter_map
      (fun (o : working) ->
         if blocked o
         then None
         else (
           match execution_on bar o with
           | Some e when e.path_dist >= from -> Some (e, o)
           | _ -> None))
      t.working
  in
  let key ((e : execution), (o : working)) =
    e.path_dist, e.open_priority, o.seq
  in
  match List.sort (fun a b -> compare (key a) (key b)) candidates with
  | [] -> None
  | ((e : execution), (o : working)) :: _ ->
    Some
      { request = o.request
      ; side = o.side
      ; lots = o.lots
      ; price = e.price
      ; path_dist = e.path_dist
      }
;;
