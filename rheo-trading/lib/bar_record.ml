(* Everything one step of the stepper produced. *)
open Ppx_yojson_conv_lib.Yojson_conv.Primitives

type t =
  { bar : Bar.t
  ; fills : Order.fill list (* since the previous bar, in order *)
  ; orders : Order.request list (* working after this step *)
  ; new_orders : Order.request list
  ; observations : (string * float option) list
  ; roll_gap :
      float option (* synthetic only: the rollover in this bar *)
  ; ledger : Ledger.t (* after the step *)
  }
[@@deriving yojson_of]
