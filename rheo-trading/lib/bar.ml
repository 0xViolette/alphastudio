open Ppx_yojson_conv_lib.Yojson_conv.Primitives

type t =
  { timestamp : int64
  ; open_ : float
  ; high : float
  ; low : float
  ; close : float
  }
[@@deriving yojson]

(* the same-strike option pair behind a synthetic price *)
type legs =
  { call : float
  ; put : float
  ; strike : float
  }

let synthetic legs = legs.strike +. legs.call -. legs.put

(* the same bar seen from another contract: every price moves by [gap] *)
let shift gap b =
  { b with
    open_ = b.open_ +. gap
  ; high = b.high +. gap
  ; low = b.low +. gap
  ; close = b.close +. gap
  }
;;

(* the bar after a trade at [price] inside it *)
let extend b price =
  { b with
    high = Float.max b.high price
  ; low = Float.min b.low price
  ; close = price
  }
;;

(* a single price as a bar: a live tick, or a fill at one price *)
let point ~timestamp price =
  { timestamp
  ; open_ = price
  ; high = price
  ; low = price
  ; close = price
  }
;;
