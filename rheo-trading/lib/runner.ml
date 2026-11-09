type config = {
  lot_size : float;
  initial_balance : float;
  costs : Costs.t;
  back_adjust : bool; (* rebuild strategy state in the new contract's terms at each roll *)
}

let shift_bar gap (b : Bar.t) =
  { b with open_ = b.open_ +. gap; high = b.high +. gap; low = b.low +. gap; close = b.close +. gap }

let extend (bar : Bar.t option) (seg : Bar.t) =
  match bar with
  | None -> seg
  | Some b ->
      { b with timestamp = seg.timestamp; high = Float.max b.high seg.high;
        low = Float.min b.low seg.low; close = seg.close }

let run ~config ?(on_bar = fun (_ : Bar_report.t) -> ()) strategy
    events =
  let broker =
    Broker.create ~lot_size:config.lot_size
      ~initial_balance:config.initial_balance ~costs:config.costs ()
  in
  let stepper =
    Stepper.create ~back_adjust:config.back_adjust ~lot_size:config.lot_size strategy
  in
  let bar = ref None and fills = ref [] in
  let close timestamp (b : Bar.t) =
    on_bar (Stepper.close_bar stepper broker ~fills:!fills { b with timestamp });
    bar := None;
    fills := []
  in
  Seq.iter
    (function
      | Event.Segment (seg, legs) ->
          fills := !fills @ Broker.execute_bar broker ?legs seg;
          bar := Some (extend !bar seg)
      | Roll r ->
          let g = Event.roll_gap r in
          fills := !fills @ Broker.roll broker r;
          bar := Option.map (shift_bar g) !bar;
          Stepper.note_roll stepper g
      | Close ts -> Option.iter (close ts) !bar)
    events

let run_bars ~config ?on_bar strategy bars =
  run ~config ?on_bar strategy (Seq.flat_map Event.of_bar bars)
