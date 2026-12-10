type t =
  { strategy : Strategy.t
  ; back_adjust : bool
  ; lot_size : float
  ; mutable instance : Instance.t
  ; mutable history :
      Instance.inputs list (* every step's inputs, newest first *)
  ; mutable previous : Order.request list
  ; mutable gap : float (* rollovers since the last step *)
  }

let create ?(back_adjust = true) ~lot_size strategy =
  { strategy
  ; back_adjust
  ; lot_size
  ; instance = Instance.create strategy
  ; history = []
  ; previous = []
  ; gap = 0.
  }
;;

let note_roll t gap = t.gap <- t.gap +. gap

let inputs t ledger bar : Instance.inputs =
  let or_nan = Option.value ~default:nan in
  { bar
  ; lot_size = t.lot_size
  ; direction = Ledger.net_dir ledger
  ; open_lots = Ledger.net_lots ledger
  ; entry_price = or_nan (Ledger.entry_price ledger)
  ; avg_entry_price = or_nan (Ledger.avg_entry_price ledger)
  ; initial_balance = Ledger.initial_balance ledger
  ; cash = Ledger.cash ledger
  ; realised_pnl = Ledger.realised_pnl ledger
  }
;;

let step t ledger orders ~fills bar =
  let roll_gap = if t.gap <> 0. then Some t.gap else None in
  if t.back_adjust && t.gap <> 0.
  then (
    t.history <- List.map (Instance.shift t.gap) t.history;
    t.instance <- Instance.replay t.strategy t.history);
  let i = inputs t ledger bar in
  t.history <- i :: t.history;
  let orders, active =
    Orders.replace orders ~ledger (t.instance.step i)
  in
  let is_new (r : Order.request) =
    not
      (List.exists
         (fun (p : Order.request) -> String.equal p.id r.id)
         t.previous)
  in
  let record =
    { Bar_record.bar
    ; fills
    ; orders = active
    ; new_orders = List.filter is_new active
    ; observations = t.instance.observations ()
    ; roll_gap
    ; ledger
    }
  in
  t.previous <- active;
  t.gap <- 0.;
  orders, record
;;
