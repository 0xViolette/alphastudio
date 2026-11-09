type config = {
  lot_size : float;
  initial_balance : float;
  costs : Costs.t;
  back_adjust : bool;
      (** rebuild strategy state in the new contract's terms at each roll *)
}

val run :
  config:config ->
  ?on_bar:(Bar_report.t -> unit) ->
  Strategy.t ->
  Event.t Seq.t ->
  unit
(** [run ~config strategy events] plays a stream of segments, rolls and bar
    closes. Orders working from the previous bar execute on each segment; at
    each close the strategy is stepped with the bar and the post-fill portfolio,
    and its requests become the working orders for the next bar. Requests absent
    from a bar's new order set are cancelled implicitly. With
    [config.back_adjust], a roll rebuilds the strategy from its history shifted
    by the roll gap. *)

val run_bars :
  config:config -> ?on_bar:(Bar_report.t -> unit) -> Strategy.t -> Bar.t Seq.t -> unit
(** [run] over plain OHLC bars. *)
