open RheoTrading

(* what the input stream describes: plain OHLC bars, or synthetic option-pair
   events with legs and rolls (docs/protocol/synthetic.md) *)
type instrument =
  | Plain
  | Synthetic

(* the CSV report for people, or binary columns for programs (docs/protocol/results.md) *)
type output =
  | Csv
  | Binary

type t =
  { run : Backtest.config
  ; instrument : instrument
  ; output : output
  ; params : Costs.params
  ; from_ts : int64 option
  ; till_ts : int64 option
    (* exclusive: first midnight IST after the till date *)
  }

let default_lot_size = 65.
let default_initial_balance = 3_000_000.
