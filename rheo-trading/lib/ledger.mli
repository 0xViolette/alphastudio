(** The ledger: positions, cash and realised P&L, built only from fills.

    A value: applying a fill gives a new ledger. Entry prices are shown
    in the current contract's terms, so a rollover can move them by its
    roll gap without the strategy seeing a new entry. *)

type t

val create : initial_balance:float -> t
val initial_balance : t -> float
val cash : t -> float
val realised_pnl : t -> float

(** Lots held, unsigned. *)
val net_lots : t -> float

(** 1 long, -1 short, 0 flat. *)
val net_dir : t -> float

val signed_net_lots : t -> float

(** The first open lot's entry price, if any. *)
val entry_price : t -> float option

val avg_entry_price : t -> float option

(** A fill at its price and fees. A change of direction drops any carried
    entry. *)
val apply_fill : t -> lot_size:float -> Order.fill -> t

(** After a rollover's re-entry: keep showing the entry price [shown] the
    strategy saw before it, moved by the roll [gap]. *)
val carry_entry : t -> shown:float -> gap:float -> t

(** The position for the event log: lots, cash, realised P&L, entry prices. *)
val yojson_of_t : t -> Yojson.Safe.t
