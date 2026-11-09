(* The trading environment a run exposes to the graph: bar inputs,
   account/position inputs, and derived signals. *)
module type S = sig
  type 'a signal

  val open_ : float signal
  val high : float signal
  val low : float signal
  val close : float signal
  val lot_size : float signal

  module Account : sig
    val cash : float signal
    (** True cash balance: changes only with realised PnL and fees. Equity also
        includes unrealised PnL. *)

    val realised_pnl : float signal
    val initial_balance : float signal
  end

  module Position : sig
    val open_lots : float signal
    val direction : float signal
    val is_long : bool signal
    val is_short : bool signal
    val is_flat : bool signal
    val entered_long : bool signal
    val entered_short : bool signal
    val entered_trade : bool signal
    val exited_trade : bool signal
    val entry_price : float signal
    val avg_entry_price : float signal
  end
end

module Make (D : Rheo.Dsl.S) : S with type 'a signal := 'a D.signal = struct
  let open_ : float D.signal = D.input ()
  let high : float D.signal = D.input ()
  let low : float D.signal = D.input ()
  let close : float D.signal = D.input ()
  let lot_size = D.input ()

  module Account = struct
    let cash : float D.signal = D.input ()
    let realised_pnl : float D.signal = D.input ()
    let initial_balance : float D.signal = D.input ()
  end

  module Position = struct
    open D
    open D.Ops

    let open_lots = input ()
    let direction = input ()
    let is_long = direction > !0.
    let is_short = direction < !0.
    let is_flat = direction = !0.
    let entered_long = is_long && pre direction <= !0.
    let entered_short = is_short && pre direction >= !0.
    let entered_trade = entered_long || entered_short
    let exited_trade = is_flat && pre direction <> !0.
    let entry_price = input ()
    let avg_entry_price = input ()
  end
end
