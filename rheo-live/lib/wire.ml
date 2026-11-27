(* The NDJSON messages between a broker adapter and the engine, as described
   in protocol/live.md. *)

open RheoTrading
open Port

let version = 1

(* what the adapter announces first: the contracts the engine trades *)
type session = { front : string; next : string; lot_size : float; tick : float }

type message = Session of session | Input of input

let right_json = function Call -> `String "CE" | Put -> `String "PE"
let side_json = function Order.Buy -> `String "buy" | Sell -> `String "sell"

let instrument_fields (i : instrument) =
  [ ("expiry", `String i.expiry); ("strike", `Float i.strike); ("right", right_json i.right) ]

let leg_json (l : leg) =
  `Assoc (instrument_fields l.instrument @ [ ("side", side_json l.side); ("qty", `Int l.qty); ("limit", `Float l.limit) ])

(* the commands an adapter acts on; the rest stay with the driver *)
let command_json = function
  | Place { id; legs } -> Some (`Assoc [ ("type", `String "place"); ("id", `String id); ("legs", `List (List.map leg_json legs)) ])
  | Cancel id -> Some (`Assoc [ ("type", `String "cancel"); ("id", `String id) ])
  | Check_margin { id; legs } ->
      Some (`Assoc [ ("type", `String "check_margin"); ("id", `String id); ("legs", `List (List.map leg_json legs)) ])
  | Request_positions -> Some (`Assoc [ ("type", `String "request_positions") ])
  | Alert _ | Log _ | Bar_closed _ -> None

let encode_command c = Option.map (fun j -> Yojson.Safe.to_string j ^ "\n") (command_json c)

open Yojson.Safe.Util

let number j = to_number j
let price j = match j with `Null -> None | j -> Some (number j)

let instrument j =
  {
    expiry = to_string (member "expiry" j);
    strike = number (member "strike" j);
    right =
      (match to_string (member "right" j) with
      | "CE" -> Call
      | "PE" -> Put
      | r -> failwith ("wire: unknown right " ^ r));
  }

let decode line =
  let j = Yojson.Safe.from_string line in
  match to_string (member "type" j) with
  | "session" ->
      let v = to_int (member "v" j) in
      if v <> version then failwith (Printf.sprintf "wire: protocol version %d, expected %d" v version);
      Session
        {
          front = to_string (member "front" j);
          next = to_string (member "next" j);
          lot_size = number (member "lot_size" j);
          tick = number (member "tick" j);
        }
  | "index" -> Input (Index { time = number (member "time" j); price = number (member "price" j) })
  | "quote" ->
      Input
        (Quote
           { time = number (member "time" j); instrument = instrument j; bid = price (member "bid" j); ask = price (member "ask" j) })
  | "order_update" ->
      Input
        (Order_update
           {
             id = to_string (member "id" j);
             closed = to_bool (member "closed" j);
             fills =
               List.map
                 (fun f ->
                   { instrument = instrument f; filled = to_int (member "filled" f); avg_price = number (member "avg_price" f) })
                 (to_list (member "fills" j));
           })
  | "margin" -> Input (Margin { id = to_string (member "id" j); ok = to_bool (member "ok" j) })
  | "positions" ->
      Input (Positions (List.map (fun l -> (instrument l, to_int (member "qty" l))) (to_list (member "legs" j))))
  | t -> failwith ("wire: unknown message type " ^ t)
