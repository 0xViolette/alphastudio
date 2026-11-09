type t

val create : ?back_adjust:bool -> lot_size:float -> Strategy.t -> t
(** A fresh stepper with no history. [back_adjust] (default [true]) rebuilds the
    strategy in the new contract's terms after a roll. *)

val note_roll : t -> float -> unit
(** A roll with this gap happened since the last close. Gaps add up until the
    next [close_bar]. *)

val close_bar : t -> Broker.t -> fills:Order.fill list -> Bar.t -> Bar_report.t
(** Step the strategy with the closed bar and the broker's post-fill state, and
    make its requests the broker's working orders. [fills] are this bar's, in
    order. With back-adjustment, a pending roll gap first shifts the history and
    rebuilds the strategy from it. *)
