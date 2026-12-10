(** How a backtest fills working orders: along each bar's assumed path,
    through the cost model, and at rollovers. *)

type t =
  { ledger : Ledger.t
  ; orders : Orders.t
  ; fills : Order.fill list (** in order *)
  }

(** Execute the working orders on [bar]. [legs], when given, are the option
    pair behind the bar's synthetic price; the cost model prices fees and
    slippage from their premiums. *)
val execute
  :  Costs.t
  -> lot_size:float
  -> Ledger.t
  -> Orders.t
  -> ?legs:Bar.legs
  -> Bar.t
  -> t

(** A rollover's [fills], in order: each into the ledger, the working orders
    resized after it and moved by the roll [gap]. A position the last fill
    re-entered keeps showing the entry the strategy saw, moved by the gap, so
    the rollover is invisible to it. Shared by the backtest and a live run. *)
val rolled
  :  lot_size:float
  -> gap:float
  -> Ledger.t
  -> Orders.t
  -> Order.fill list
  -> Ledger.t * Orders.t

(** Move an open position from the expiring pair to the next one: square
    off at the exit legs and re-enter the same lots at the entry legs, both
    through the cost model, then [rolled]. *)
val roll
  :  Costs.t
  -> lot_size:float
  -> Ledger.t
  -> Orders.t
  -> Event.roll
  -> t
