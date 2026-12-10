open Ppx_yojson_conv_lib.Yojson_conv.Primitives

type side =
  | Buy
  | Sell
[@@deriving yojson]

let sign_of_side = function
  | Buy -> 1
  | Sell -> -1
;;

type 'a kind =
  | Market
  | Limit of 'a
  | Stop of 'a
[@@deriving yojson_of]

type fill =
  { id : string
  ; side : side
  ; price : float
  ; trigger_price : float
  ; lots : float
  ; fees : float
  }
[@@deriving yojson]

type request =
  { id : string
  ; action : action
  ; kind : float kind
  }

and action =
  | Enter_long of float
    (* be long [target]; covers a short first; no pyramiding *)
  | Enter_short of float
  | Exit_long (* flatten a long; wait when flat *)
  | Exit_short (* flatten a short; wait when flat *)
[@@deriving yojson_of]
