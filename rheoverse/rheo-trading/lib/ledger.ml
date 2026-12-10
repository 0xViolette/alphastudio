type side =
  | Long
  | Short

type lot =
  { price : float
  ; lots : float
  ; side : side
  }

type t =
  { initial_balance : float
  ; cash : float
  ; realised_pnl : float
  ; open_lots : lot list (* oldest first, all on one side *)
  ; entry_shift : float (* added to entry prices after a rollover *)
  }

let create ~initial_balance =
  { initial_balance
  ; cash = initial_balance
  ; realised_pnl = 0.
  ; open_lots = []
  ; entry_shift = 0.
  }
;;

let dir_of_side = function
  | Long -> 1.
  | Short -> -1.
;;

let initial_balance t = t.initial_balance
let cash t = t.cash
let realised_pnl t = t.realised_pnl

let net_lots t =
  List.fold_left (fun acc (l : lot) -> acc +. l.lots) 0. t.open_lots
;;

let net_dir t =
  match t.open_lots with
  | [] -> 0.
  | l :: _ -> dir_of_side l.side
;;

let signed_net_lots t = net_dir t *. net_lots t

let raw_entry_price t =
  match t.open_lots with
  | l :: _ -> Some l.price
  | [] -> None
;;

let entry_price t =
  Option.map (fun p -> p +. t.entry_shift) (raw_entry_price t)
;;

let avg_entry_price t =
  match t.open_lots with
  | [] -> None
  | lots ->
    let value =
      List.fold_left
        (fun acc (l : lot) -> acc +. (l.price *. l.lots))
        0.
        lots
    in
    Some ((value /. net_lots t) +. t.entry_shift)
;;

(* add [lot], closing open lots on the other side first (FIFO); returns
   the new open lots and the P&L realised *)
let add ~lot_size open_lots (lot : lot) =
  let rec consume open_lots (lot : lot) pnl =
    if lot.lots = 0.
    then open_lots, pnl
    else (
      match open_lots with
      | [] -> [ lot ], pnl
      | (o : lot) :: _ when o.side = lot.side ->
        open_lots @ [ lot ], pnl
      | o :: rest ->
        let matched = Float.min o.lots lot.lots in
        let pnl =
          pnl
          +. (dir_of_side o.side
              *. matched
              *. lot_size
              *. (lot.price -. o.price))
        in
        let o = { o with lots = o.lots -. matched } in
        let lot = { lot with lots = lot.lots -. matched } in
        consume (if o.lots = 0. then rest else o :: rest) lot pnl)
  in
  consume open_lots lot 0.
;;

let apply_fill t ~lot_size (fill : Order.fill) =
  let side =
    match fill.side with
    | Buy -> Long
    | Sell -> Short
  in
  let open_lots, pnl =
    add
      ~lot_size
      t.open_lots
      { price = fill.price; lots = fill.lots; side }
  in
  let delta = pnl -. fill.fees in
  let next =
    { t with
      cash = t.cash +. delta
    ; realised_pnl = t.realised_pnl +. delta
    ; open_lots
    }
  in
  if net_dir next <> net_dir t
  then { next with entry_shift = 0. }
  else next
;;

let carry_entry t ~shown ~gap =
  { t with
    entry_shift = shown +. gap -. Option.get (raw_entry_price t)
  }
;;

(* the position as the event log shows it; non-finite prices read as none *)
let yojson_of_t t =
  let price = function
    | Some p when Float.is_finite p -> `Float p
    | _ -> `Null
  in
  `Assoc
    [ "lots", `Float (signed_net_lots t)
    ; "cash", `Float (cash t)
    ; "realised", `Float (realised_pnl t)
    ; "entry", price (entry_price t)
    ; "avg_entry", price (avg_entry_price t)
    ]
;;
