(** A backtest: working orders execute along each bar's assumed path, and at
    each close the strategy is stepped with the bar and the post-fill ledger.
    Requests absent from a step's new order set are cancelled. With
    [config.back_adjust], a rollover rebuilds the strategy from its history
    shifted by the roll gap. *)

type config =
  { lot_size : float
  ; initial_balance : float
  ; costs : Costs.t
  ; back_adjust : bool
  }

(** One backtest, advanced bar by bar. Mutable, as its stepper is. *)
type t

val create : config -> Strategy.t -> t

(** Step the strategy with a historical bar, flat and with nothing executed,
    as a live run's warmup. *)
val warmup : t -> Bar.t -> unit

(** Execute the working orders on a stretch of a bar's price path. *)
val execute : t -> ?legs:Bar.legs -> Bar.t -> unit

val roll : t -> Event.roll -> unit

(** Close a bar: step the strategy with it and the fills since the last
    close. *)
val close : t -> Bar.t -> Bar_record.t

(** [execute] then [close] on one plain bar. *)
val bar : t -> Bar.t -> Bar_record.t

(** Play a stream of segments, rollovers and closes. [warmup] bars step the
    strategy first and are not reported. *)
val run
  :  config:config
  -> ?on_bar:(Bar_record.t -> unit)
  -> ?warmup:Bar.t list
  -> Strategy.t
  -> Event.t Seq.t
  -> unit

(** [run] over plain OHLC bars. *)
val run_bars
  :  config:config
  -> ?on_bar:(Bar_record.t -> unit)
  -> ?warmup:Bar.t list
  -> Strategy.t
  -> Bar.t Seq.t
  -> unit
