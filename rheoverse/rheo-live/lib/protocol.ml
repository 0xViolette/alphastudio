(* The strategy protocol, version 1 (docs/protocol/strategy.md): what Python sends
   the strategy process, one JSON input per line, and the outputs it gets
   back, one list per input. The JSON is derived from these types. *)
open Ppx_yojson_conv_lib.Yojson_conv.Primitives
open RheoTrading

let version = 1

(** a broken rule or a line that isn't an input: the process exits 2 *)
exception Violation of string

let violation fmt = Printf.ksprintf (fun s -> raise (Violation s)) fmt

type hello =
  { v : int
  ; lot_size : float
  ; capital : float
  }
[@@deriving of_yojson]

type tick =
  { price : float
  ; exits_only : bool
  }
[@@deriving of_yojson]

type executed =
  { id : string
  ; fills : Order.fill list
  }
[@@deriving of_yojson]

type roll =
  { exit_price : float
  ; entry_price : float
  ; fills : Order.fill list
  }
[@@deriving of_yojson]

type input =
  | Hello of hello
  | Bar of Bar.t
  | Tick of tick
  | Executed of executed
  | Roll of roll
[@@deriving of_yojson]

type intent =
  { id : string
  ; side : Order.side
  ; lots : float
  ; trigger_price : float
  }
[@@deriving yojson_of]

type output =
  | Stepped of Bar_record.t
  | Intent of intent
[@@deriving yojson_of]

(** the [shadow] subcommand's stream *)
module Shadow = struct
  type gap =
    { exit_price : float
    ; entry_price : float
    }
  [@@deriving of_yojson]

  type input =
    | Hello of hello
    | Warmup of Bar.t
    | Bar of Bar.t
    | Roll of gap
  [@@deriving of_yojson]

  type output = Record of Bar_record.t [@@deriving yojson_of]
end

(** one input line, or a violation *)
let decode of_yojson line =
  match of_yojson (Yojson.Safe.from_string line) with
  | input -> input
  | exception Yojson.Json_error e ->
    violation "not JSON (%s): %s" e line
  | exception Ppx_yojson_conv_lib.Yojson_conv.Of_yojson_error (e, _)
    -> violation "not an input (%s): %s" (Printexc.to_string e) line
;;

(** one reply line *)
let encode yojson_of outputs =
  Yojson.Safe.to_string (`List (List.map yojson_of outputs))
;;
