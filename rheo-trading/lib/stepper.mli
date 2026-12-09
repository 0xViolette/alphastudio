(** The stepper: steps a strategy with each closed signal bar and turns its
    decisions into the working orders for the next bar. Backtests and the
    live engine both use it.

    It owns the strategy's compiled graph, which is mutable: step a stepper
    once per bar and never reuse an older copy. *)

type t

(** A fresh stepper with no history. [back_adjust] (default [true]) rebuilds
    the strategy in the new contract's terms after a rollover. *)
val create : ?back_adjust:bool -> lot_size:float -> Strategy.t -> t

(** A rollover with this gap happened since the last step. Gaps add up until
    the next [step]. *)
val note_roll : t -> float -> unit

(** Step the strategy with the closed [bar] and the post-fill [ledger], and
    return the new working orders with what the step produced. [fills] are
    the bar's, in order. A pending roll gap first shifts the history and
    rebuilds the strategy from it. *)
val step
  :  t
  -> Ledger.t
  -> Orders.t
  -> fills:Order.fill list
  -> Bar.t
  -> Orders.t * Bar_record.t
