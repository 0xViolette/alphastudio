(** Working orders: the strategy's requests installed at the last bar
    close, sized against the ledger, and the backtest's trigger rules.

    A value: every operation gives a new set. *)

type t

val empty : t

(** Replace the whole set with [requests], sized against [ledger].
    Zero-quantity exits are kept so they can act after an entry fills on
    the same bar. Returns the requests that are working.

    @raise Invalid_argument
      for duplicate ids, negative or non-finite targets, and non-positive
      or non-finite prices. *)
val replace
  :  t
  -> ledger:Ledger.t
  -> Order.request list
  -> t * Order.request list

(** Resize every order after a fill; entries with nothing left to do are
    dropped. *)
val resize : t -> ledger:Ledger.t -> t

val cancel : t -> string -> t

(** Move every order's price by a roll gap. *)
val shift : t -> float -> t

type trigger =
  { request : Order.request
  ; side : Order.side
  ; lots : float
  ; price : float (** the raw price it executes at, before costs *)
  ; path_dist : float (** how far along the bar path *)
  }

(** The working order that triggers next on [bar], at or beyond path
    distance [from] (default 0) along the bar's assumed path. Orders in
    the position's own direction are blocked, and [only] restricts which
    may trigger. A live tick is a bar with O=H=L=C. *)
val next_trigger
  :  t
  -> ledger:Ledger.t
  -> ?from:float
  -> ?only:(Order.request -> bool)
  -> Bar.t
  -> trigger option

(** The level an order triggered at: its limit or stop, or the price for a
    market order. *)
val trigger_price : trigger -> float
