type t

val create :
  lot_size:float -> initial_balance:float -> ?costs:Costs.t -> unit -> t

val initial_balance : t -> float
val cash : t -> float
val realised_pnl : t -> float
val net_lots : t -> float
val net_dir : t -> float
val signed_net_lots : t -> float
(* in the current contract's terms; see [roll] *)
val entry_price : t -> float option

val avg_entry_price : t -> float option

(* Replace the working order set atomically. Zero-quantity exits are retained
   so they can activate after an entry fills on the same bar.
   @raise Invalid_argument
   for duplicate ids, negative or non-finite targets, non-positive or
   non-finite prices, and non-finite computed quantities. No broker state is
   changed when validation fails. *)
val replace_orders : t -> Order.request list -> Order.request list

(* Execute orders installed on the previous bar. After every fill, remaining
    quantities are reconciled against the new portfolio. Same-direction entries
    are blocked; opposite entries close or reverse the existing position. *)
(* The working order that executes next on [bar], at or beyond path distance
   [from] (default 0) along the bar's assumed path. Orders in the position's
   own direction are blocked. A live tick is a bar with O=H=L=C. *)
type trigger = {
  request : Order.request;
  side : Order.side;
  lots : float;
  price : float; (* the raw price it executes at, before costs *)
  path_dist : float;
}

val next_trigger :
  t -> ?from:float -> ?only:(Order.request -> bool) -> Bar.t -> trigger option
(** [only] restricts which working orders may trigger. *)

(* Remove a trigger's order from the working set. *)
val take : t -> trigger -> unit

(* Remove the working order with this id, if any. *)
val cancel : t -> string -> unit

(* Apply a fill to the portfolio and resize the remaining working orders. *)
val apply_fill : t -> Order.fill -> unit

val execute_bar : t -> ?legs:Bar.legs -> Bar.t -> Order.fill list
(** [legs], when given, are the option pair behind the bar's synthetic price;
    the cost model prices fees and slippage from their premiums. *)

(* Move every working order's price by a roll gap. *)
val shift_orders : t -> float -> unit

(* After a roll's re-entry has filled: keep showing the strategy the entry
   price [shown] it saw before the roll, moved by [gap]. *)
val carry_entry : t -> shown:float -> gap:float -> unit

val roll : t -> Event.roll -> Order.fill list
(** Move an open position from the expiring pair to the next one: square off at
    the exit legs and re-enter the same lots at the entry legs, both through the
    cost model. Working order prices and the entry prices the strategy sees move
    by the roll gap, so the roll is invisible to the strategy. *)
