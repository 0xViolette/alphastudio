(* What a run consumes. A bar is one or more [Segment]s followed by a
   [Close] (the bar boundary, where the strategy is stepped). A segment's
   [path] is the price path working orders execute against; its [signal] is
   what the stepped bar is built from, usually the same OHLC. A [Roll] moves an
   open position from the expiring option pair to the next one, between two
   segments. *)

type roll =
  { timestamp : int64
  ; exit : Bar.legs
  ; entry : Bar.legs
  }

type t =
  | Segment of
      { path : Bar.t
      ; signal : Bar.t
      ; legs : Bar.legs option
      }
  | Roll of roll
  | Close of int64

(* next month's synthetic minus the expiring one, at the roll *)
let roll_gap r = Bar.synthetic r.entry -. Bar.synthetic r.exit

let timestamp = function
  | Segment s -> s.path.Bar.timestamp
  | Roll r -> r.timestamp
  | Close ts -> ts
;;

(* a segment whose signal is its own path *)
let segment ?legs path = Segment { path; signal = path; legs }

(* a plain OHLC bar is a single segment closed at its own timestamp *)
let of_bar (bar : Bar.t) =
  List.to_seq [ segment bar; Close bar.timestamp ]
;;
