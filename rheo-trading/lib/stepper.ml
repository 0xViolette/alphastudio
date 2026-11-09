type t = {
  strategy : Strategy.t;
  back_adjust : bool;
  lot_size : float;
  mutable instance : Instance.t;
  mutable history : Instance.inputs list; (* every stepped bar's inputs, newest first *)
  mutable previous : Order.request list;
  mutable gap : float; (* rolls since the last close *)
}

let inputs ~lot_size broker bar : Instance.inputs =
  let or_nan = Option.value ~default:nan in
  {
    bar;
    lot_size;
    direction = Broker.net_dir broker;
    open_lots = Broker.net_lots broker;
    entry_price = or_nan (Broker.entry_price broker);
    avg_entry_price = or_nan (Broker.avg_entry_price broker);
    initial_balance = Broker.initial_balance broker;
    cash = Broker.cash broker;
    realised_pnl = Broker.realised_pnl broker;
  }

let create ?(back_adjust = true) ~lot_size strategy =
  {
    strategy;
    back_adjust;
    lot_size;
    instance = Instance.create strategy;
    history = [];
    previous = [];
    gap = 0.;
  }

let note_roll t gap = t.gap <- t.gap +. gap

let close_bar t broker ~fills bar =
  let roll_gap = if t.gap <> 0. then Some t.gap else None in
  if t.back_adjust && t.gap <> 0. then (
    t.history <- List.map (Instance.shift t.gap) t.history;
    t.instance <- Instance.replay t.strategy t.history);
  let i = inputs ~lot_size:t.lot_size broker bar in
  t.history <- i :: t.history;
  let active = Broker.replace_orders broker (t.instance.step i) in
  let is_new (r : Order.request) =
    not (List.exists (fun (p : Order.request) -> String.equal p.id r.id) t.previous)
  in
  let report =
    {
      Bar_report.bar;
      fills;
      orders = active;
      new_orders = List.filter is_new active;
      observations = t.instance.observations ();
      roll_gap;
    }
  in
  t.previous <- active;
  t.gap <- 0.;
  report
