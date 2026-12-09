open RheoTrading

(* The per-bar CSV report of a backtest. *)

type t = Bar_record.t

let num x = Printf.sprintf "%.10g" x

let cell = function
  | Some x -> num x
  | None -> ""
;;

(* timestamps arrive as unix seconds reading the IST wall clock; recover the
   source CSV's Date/Time by shifting to IST and taking the UTC breakdown *)
let date_time ts =
  let tm = Unix.gmtime (Int64.to_float ts +. 19800.) in
  let date =
    Printf.sprintf
      "%02d/%02d/%02d"
      (tm.tm_mon + 1)
      tm.tm_mday
      (tm.tm_year mod 100)
  in
  let h12 = tm.tm_hour mod 12 in
  let h12 = if h12 = 0 then 12 else h12 in
  let ampm = if tm.tm_hour < 12 then "AM" else "PM" in
  date, Printf.sprintf "%02d:%02d %s" h12 tm.tm_min ampm
;;

let describe_order (r : Order.request) =
  match r.kind with
  | Order.Market -> r.id ^ " placed @ mkt"
  | Order.Limit p | Order.Stop p ->
    Printf.sprintf "%s placed @ %s" r.id (num p)
;;

let events (r : t) =
  let filled =
    List.map (fun (f : Order.fill) -> f.id ^ " filled") r.fills
  in
  String.concat " | " (filled @ List.map describe_order r.new_orders)
;;

let action_name : Order.action -> string = function
  | Enter_long _ -> "enter_long"
  | Enter_short _ -> "enter_short"
  | Exit_long -> "exit_long"
  | Exit_short -> "exit_short"
;;

let kind_name : float Order.kind -> string = function
  | Market -> "market"
  | Limit _ -> "limit"
  | Stop _ -> "stop"
;;

(* the roll_gap column exists only for synthetic runs, so plain output is
   unchanged *)
let csv_header ?(rolls = false) observation_names =
  String.concat
    ","
    ([ "Date"; "Time"; "Open"; "High"; "Low"; "Close" ]
     @ observation_names
     @ (if rolls then [ "roll_gap" ] else [])
     @ [ "event"
       ; "fill_id"
       ; "fill_side"
       ; "fill_price"
       ; "fill_trigger_price"
       ; "fill_qty"
       ; "fill_fee"
       ; "order_id"
       ; "order_action"
       ; "order_kind"
       ; "order_price"
       ])
;;

(* Strategies and accounting use lots; CSV quantities are in underlying units. *)
let csv_row ?(rolls = false) ~lot_size (r : t) =
  let { Bar.timestamp; open_; high; low; close } = r.bar in
  let date, time = date_time timestamp in
  let pipe f xs = String.concat "|" (List.map f xs) in
  let fills f = pipe f r.fills
  and orders f = pipe f r.orders in
  String.concat
    ","
    ([ date; time; num open_; num high; num low; num close ]
     @ List.map (fun (_, v) -> cell v) r.observations
     @ (if rolls then [ cell r.roll_gap ] else [])
     @ [ events r
       ; fills (fun (f : Order.fill) -> f.id)
       ; fills (fun (f : Order.fill) ->
           Printf.sprintf "%+d" (Order.sign_of_side f.side))
       ; fills (fun (f : Order.fill) -> num f.price)
       ; fills (fun (f : Order.fill) -> num f.trigger_price)
       ; fills (fun (f : Order.fill) -> num (f.lots *. lot_size))
       ; fills (fun (f : Order.fill) -> num f.fees)
       ; orders (fun (o : Order.request) -> o.id)
       ; orders (fun (o : Order.request) -> action_name o.action)
       ; orders (fun (o : Order.request) -> kind_name o.kind)
       ; orders (fun (o : Order.request) ->
           match o.kind with
           | Market -> ""
           | Limit p | Stop p -> num p)
       ])
;;
