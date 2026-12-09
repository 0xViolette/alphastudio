(* Everything a strategy body can see. Backtest and live runs both provide
   it, so a strategy is written once and run by either. *)
module type S = sig
  include Rheo.Dsl.S
  include Env.S with type 'a signal := 'a signal
  module Ta : RheoTa.S with type 'a signal := 'a signal

  val observe : float signal -> string -> unit

  val enter_long
    :  string
    -> float signal
    -> float signal Order.kind
    -> bool signal
    -> unit

  val enter_short
    :  string
    -> float signal
    -> float signal Order.kind
    -> bool signal
    -> unit

  val exit_long
    :  string
    -> float signal Order.kind
    -> bool signal
    -> unit

  val exit_short
    :  string
    -> float signal Order.kind
    -> bool signal
    -> unit
end

(* A strategy registers its signals, orders and observations on whichever
   runtime it is handed. *)
type t = (module S) -> unit
