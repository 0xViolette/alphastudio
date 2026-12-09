open Order

type t =
  { ledger : Ledger.t
  ; orders : Orders.t
  ; fills : Order.fill list
  }

(* the trigger logic runs on the raw price; costs only move the executed
   price (slippage, against the order) and debit the fee *)
let fill
      (costs : Costs.t)
      ~lot_size
      ~id
      ~side
      ~kind
      ~lots
      ~trigger_price
      ?legs
      bar
      price
  =
  let res =
    costs.apply { Costs.side; kind; price; lots; lot_size; bar; legs }
  in
  let dir = Float.of_int (sign_of_side side) in
  { id
  ; side
  ; price = price +. (dir *. res.slippage)
  ; trigger_price
  ; lots
  ; fees = res.fee
  }
;;

let execute costs ~lot_size ledger orders ?legs bar =
  let rec go from t =
    match Orders.next_trigger t.orders ~ledger:t.ledger ~from bar with
    | None -> { t with fills = List.rev t.fills }
    | Some tr ->
      let f =
        fill
          costs
          ~lot_size
          ~id:tr.request.id
          ~side:tr.side
          ~kind:tr.request.kind
          ~lots:tr.lots
          ~trigger_price:(Orders.trigger_price tr)
          ?legs
          bar
          tr.price
      in
      let ledger = Ledger.apply_fill t.ledger ~lot_size f in
      let orders =
        Orders.resize (Orders.cancel t.orders tr.request.id) ~ledger
      in
      go tr.path_dist { ledger; orders; fills = f :: t.fills }
  in
  go 0. { ledger; orders; fills = [] }
;;

let roll costs ~lot_size ledger orders (r : Event.roll) =
  let gap = Event.roll_gap r in
  let orders = Orders.shift orders gap in
  let lots = Ledger.net_lots ledger in
  if lots = 0.
  then { ledger; orders; fills = [] }
  else (
    let held = if Ledger.net_dir ledger > 0. then Buy else Sell in
    let shown = Option.get (Ledger.entry_price ledger) in
    let at_legs ~id ~side legs ledger =
      let price = Bar.synthetic legs in
      let f =
        fill
          costs
          ~lot_size
          ~id
          ~side
          ~kind:Market
          ~lots
          ~trigger_price:price
          ~legs
          (Bar.point ~timestamp:r.timestamp price)
          price
      in
      f, Ledger.apply_fill ledger ~lot_size f
    in
    let close, ledger =
      at_legs
        ~id:"ROLLOVER_SQUAREOFF"
        ~side:(if held = Buy then Sell else Buy)
        r.exit
        ledger
    in
    let reopen, ledger =
      at_legs ~id:"ROLLOVER_REENTRY" ~side:held r.entry ledger
    in
    { ledger = Ledger.carry_entry ledger ~shown ~gap
    ; orders
    ; fills = [ close; reopen ]
    })
;;
