(* Live and backtest take the same decisions on the same market data. The
   inputs are driven through the engine with the simulated venue; the signal
   bars it builds are then run through the backtest. Each fill is compared as
   bar, order id, side, trigger price and lots: execution prices differ by
   design (live fills at the touch and pays option fees).

   Strict equality needs strategies whose levels don't depend on their entry
   price or account: live enters at the touch, the backtest at the trigger
   level, so a stop set from the entry price legitimately moves.

   On recorded ticks a difference can also come from the market itself: the
   backtest assumes the path inside a bar (open, nearer extreme, other
   extreme, close), so a bar that took the other path can trigger in another
   order. *)

open RheoTrading
open Port

type result = {
  live : string list;
  backtest : string list;
  alerts : string list;
  bars : Bar.t list;
}

let decisions (reports : Bar_report.t list) =
  List.concat_map
    (fun (r : Bar_report.t) ->
      List.map
        (fun (f : Order.fill) ->
          Printf.sprintf "%Ld %s %s %.2f %g" r.bar.timestamp f.id
            (match f.side with Buy -> "B" | Sell -> "S")
            f.trigger_price f.lots)
        r.fills)
    reports

let run (config : Engine.config) strategy inputs =
  let engine = Engine.create config strategy in
  let commands = Sim_venue.drive (Sim_venue.create ()) engine inputs in
  let live = List.filter_map (function Bar_closed r -> Some r | _ -> None) commands in
  let bars = List.map (fun (r : Bar_report.t) -> r.bar) live in
  let backtest = ref [] in
  Runner.run_bars
    ~config:
      {
        lot_size = config.execution.lot_size;
        initial_balance = config.initial_balance;
        costs = Costs.none;
        back_adjust = true;
      }
    ~on_bar:(fun r -> backtest := r :: !backtest)
    strategy (List.to_seq bars);
  {
    live = decisions live;
    backtest = decisions (List.rev !backtest);
    alerts = List.filter_map (function Alert a -> Some a | _ -> None) commands;
    bars;
  }

let rec first_difference = function
  | a :: x, b :: y -> if a = b then first_difference (x, y) else Some (a, b)
  | a :: _, [] -> Some (a, "<none>")
  | [], b :: _ -> Some ("<none>", b)
  | [], [] -> None
