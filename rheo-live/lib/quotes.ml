(* The latest touch of every option leg and the index price. *)

open Port

type touch = { bid : float option; ask : float option; time : float }

type t = {
  expiry : string; (* the front monthly expiry the signal series follows *)
  strike_step : float;
  touches : (instrument, touch) Hashtbl.t;
  mutable index : float option;
}

let create ~expiry ~strike_step =
  { expiry; strike_step; touches = Hashtbl.create 64; index = None }

let update t time instrument ~bid ~ask =
  Hashtbl.replace t.touches instrument { bid; ask; time }

let set_index t price = t.index <- Some price
let touch t instrument = Hashtbl.find_opt t.touches instrument

(* the multiple of [strike_step] nearest the index; a half rounds up *)
let atm_strike t =
  Option.map
    (fun index -> Float.floor ((index /. t.strike_step) +. 0.5) *. t.strike_step)
    t.index

let leg expiry strike right = { expiry; strike; right }

let mid t instrument =
  match touch t instrument with
  | Some { bid = Some b; ask = Some a; _ } -> Some ((b +. a) /. 2.)
  | _ -> None

(* K + call mid − put mid at [strike]; none unless both legs have a bid and an
   ask *)
let synthetic t ~expiry ~strike =
  match (mid t (leg expiry strike Call), mid t (leg expiry strike Put)) with
  | Some c, Some p -> Some (strike +. c -. p)
  | _ -> None

(* the price a [side] order executes at right now: the ask to buy, the bid
   to sell *)
let executable t instrument (side : RheoTrading.Order.side) =
  match (touch t instrument, side) with
  | Some { ask = Some a; _ }, Buy -> Some a
  | Some { bid = Some b; _ }, Sell -> Some b
  | _ -> None
