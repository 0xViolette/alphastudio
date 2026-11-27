(* What crosses the engine's boundary. Inputs come from the market data feed,
   the execution venue and the driver's clock; commands go to the venue and
   to the operator. Times are unix seconds; quote and index times are the
   exchange's. *)

open RheoTrading

type right = Call | Put
type instrument = { expiry : string; strike : float; right : right }
type pair = { expiry : string; strike : float }

(* one leg of an order: [qty] in units, not lots; [limit] is the leg's price *)
type leg = { instrument : instrument; side : Order.side; qty : int; limit : float }

(* a leg's cumulative fill within one venue order *)
type leg_fill = { instrument : instrument; filled : int; avg_price : float }

type input =
  | Quote of { time : float; instrument : instrument; bid : float option; ask : float option }
  | Index of { time : float; price : float }
  | Order_update of { id : string; fills : leg_fill list; closed : bool }
      (** [closed]: the order is done (filled, cancelled or rejected) and no
          more fills will follow *)
  | Margin of { id : string; ok : bool }
  | Positions of (instrument * int) list  (** the venue's net quantity per leg *)
  | Clock of float

(* What the event log records; replaying it rebuilds the engine. *)
type log_entry =
  | Bar_stepped of Bar.t
  | Filled of { fill : Order.fill; pair : pair; opens : bool }
  | Rolled of { gap : float; expiry : string }
  | Halted of string
  | Reset

type command =
  | Place of { id : string; legs : leg list }
  | Cancel of string
  | Check_margin of { id : string; legs : leg list }
  | Alert of string
  | Request_positions
  | Log of log_entry
  | Bar_closed of Bar_report.t

let opposite = function Order.Buy -> Order.Sell | Sell -> Buy
