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

(** Move an open position from the expiring pair to the next one: square
    off at the exit legs and re-enter the same lots at the entry legs, both
    through the cost model. Working orders and the entry price the strategy
    sees move by the roll gap, so the rollover is invisible to it. *)
val roll
  :  Costs.t
  -> lot_size:float
  -> Ledger.t
  -> Orders.t
  -> Event.roll
  -> t
