(* What a run consumes. A bar is one or more [Segment]s (price paths that
   working orders execute against) followed by a [Close] (the bar boundary,
   where the strategy is stepped). A [Roll] moves an open position from the
   expiring option pair to the next one, between two segments. *)

type roll = { timestamp : int64; exit : Bar.legs; entry : Bar.legs }

type t =
  | Segment of Bar.t * Bar.legs option
  | Roll of roll
  | Close of int64

(* next month's synthetic minus the expiring one, at the roll *)
let roll_gap r = Bar.synthetic r.entry -. Bar.synthetic r.exit

let timestamp = function
  | Segment (bar, _) -> bar.Bar.timestamp
  | Roll r -> r.timestamp
  | Close ts -> ts

(* a plain OHLC bar is a single segment closed at its own timestamp *)
let of_bar (bar : Bar.t) = List.to_seq [ Segment (bar, None); Close bar.timestamp ]
