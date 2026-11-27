(* Signal bars from synthetic ticks: clock-aligned, labelled by their end. A
   tick exactly on a boundary opens the next bar. *)

open RheoTrading

let boundary ~seconds time = (Float.floor (time /. seconds) +. 1.) *. seconds

let tick ~ends price : Bar.t =
  { timestamp = Int64.of_float ends; open_ = price; high = price; low = price; close = price }

let add (bar : Bar.t option) ~ends price : Bar.t =
  match bar with
  | None -> tick ~ends price
  | Some b -> { b with high = Float.max b.high price; low = Float.min b.low price; close = price }
